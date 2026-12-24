import asyncio
import logging
import uuid
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ContentType, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from bot.config import config
from bot.database import db
from bot.middlewares.auth import get_cached_role, invalidate_user_cache, is_admin
from bot.services.image_service import ImageService, ImageServiceError
from bot.utils.broadcast import send_telegram_broadcast
from bot.utils.orders import clean_order_id

logger = logging.getLogger(__name__)
router = Router()


def _parse_cb_order_id(raw: str) -> str:
    """Normalizes order IDs from both legacy ('ORD261126-001') and clean ('261126-001') callbacks."""
    return clean_order_id(raw, strip_ord_prefix=True)


class FakeCall:
    def __init__(self, original_call, new_data):
        self.data = new_data
        self.message = original_call.message
        self.from_user = original_call.from_user
        self.id = original_call.id
        self.bot = original_call.bot

    async def answer(self, *args, **kwargs):
        pass


# --- STATES FOR FSM ---
class CouponAddStates(StatesGroup):
    code = State()
    type = State()
    value = State()
    max_uses = State()


class ImageUploadStates(StatesGroup):
    waiting_photo = State()


class BroadcastStates(StatesGroup):
    message = State()
    confirm = State()


def _admin_main_keyboard() -> InlineKeyboardMarkup:
    web_btn = (
        InlineKeyboardButton(text="⚙️ Admin Panel (Web)", web_app=WebAppInfo(url=config.ADMIN_PANEL_URL))
        if config.ADMIN_PANEL_URL.startswith("https://")
        else InlineKeyboardButton(text="⚙️ Admin Panel (Web)", url=config.ADMIN_PANEL_URL)
    )
    rows = [
        [
            InlineKeyboardButton(text="📊 Statistika", callback_data="adm_stats"),
            InlineKeyboardButton(text="📦 Buyurtmalar", callback_data="adm_orders_new"),
        ],
        [
            InlineKeyboardButton(text="🍽 Menyu", callback_data="adm_menu"),
            InlineKeyboardButton(text="👥 Foydalanuvchilar", callback_data="adm_users"),
        ],
        [
            InlineKeyboardButton(text="🎟 Kuponlar", callback_data="adm_coupons"),
            InlineKeyboardButton(text="📢 Xabar yuborish", callback_data="adm_broadcast"),
        ],
    ]
    if config.ADMIN_PANEL_URL:
        rows.append([web_btn])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- /admin COMMAND ---
@router.message(Command("admin"))
async def admin_cmd(message: Message, **kwargs):
    if not await is_admin(message.from_user.id):
        return
    await message.answer(
        "🍔 <b>GUSTO — Admin Panel</b>\n\nBoshqarish uchun bo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=_admin_main_keyboard(),
    )


# --- STATISTICS ---
@router.callback_query(F.data == "adm_stats")
async def adm_stats(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()

    stats_data, total_orders_res, top_items = await asyncio.gather(
        db.get_admin_stats(),
        db._query("SELECT COUNT(*) AS count FROM orders"),
        db._query(
            "SELECT name_uz, total_ordered FROM menu_items WHERE is_deleted = FALSE ORDER BY total_ordered DESC LIMIT 3"
        ),
    )

    today = stats_data.get("today") or {}
    top_text = (
        "\n".join(
            f"{i + 1}. {escape(str(item['name_uz']))} — {item.get('total_ordered') or 0} marta"
            for i, item in enumerate(top_items)
        )
        if top_items
        else "Ma'lumot yo'q"
    )

    text = (
        f"📊 <b>Statistika</b>\n\n"
        f"📅 <b>Bugun:</b>\n"
        f"• Buyurtmalar: {today.get('orders', 0)} ta (faol: {today.get('active_orders', 0)})\n"
        f"• Tasdiqlangan tushum: {today.get('revenue', 0):,} so'm\n\n"
        f"📈 <b>Jami:</b>\n"
        f"• Foydalanuvchilar: {stats_data.get('total_users', 0)} ta\n"
        f"• Barcha buyurtmalar: {total_orders_res[0]['count'] if total_orders_res else 0} ta\n\n"
        f"🏆 <b>Top mahsulotlar:</b>\n{top_text}"
    )

    await call.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_main")]]),
    )


# --- ORDERS LIST ---
@router.callback_query(F.data.startswith("adm_orders_"))
async def adm_orders(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()

    status = call.data.replace("adm_orders_", "")
    status_labels = {
        "new": "🆕 Yangi",
        "confirmed": "✅ Tasdiqlangan",
        "cooking": "👨‍🍳 Tayyorlanmoqda",
        "delivering": "🛵 Yo'lda",
        "delivered": "✅ Yetkazildi",
        "cancelled": "❌ Bekor qilingan",
    }

    orders = await db._query(
        """
        SELECT o.*, jsonb_build_object('full_name', u.full_name, 'username', u.username) AS users
        FROM orders AS o
        LEFT JOIN users AS u ON u.id = o.user_id
        WHERE o.status = %s
        ORDER BY o.created_at DESC LIMIT 10
        """,
        (status,),
    )

    filter_buttons = [
        [
            InlineKeyboardButton(text="🆕 Yangi", callback_data="adm_orders_new"),
            InlineKeyboardButton(text="👨‍🍳 Jarayonda", callback_data="adm_orders_cooking"),
            InlineKeyboardButton(text="🛵 Yo'lda", callback_data="adm_orders_delivering"),
        ],
        [
            InlineKeyboardButton(text="✅ Bajarilgan", callback_data="adm_orders_delivered"),
            InlineKeyboardButton(text="❌ Bekor", callback_data="adm_orders_cancelled"),
        ],
    ]

    order_buttons = []
    for order in orders:
        name = (order.get("users") or {}).get("full_name", "Noma'lum")
        clean_id = _parse_cb_order_id(order["id"])
        order_buttons.append([
            InlineKeyboardButton(
                text=f"#{clean_id} — {order['total']:,} so'm — {name}"[:60],
                callback_data=f"adm_order_{clean_id}",
            )
        ])

    msg_text = (
        f"📦 <b>{escape(status_labels.get(status, status))} buyurtmalar</b>\n\n"
        + ("Buyurtma tanlang:" if order_buttons else "Hozircha buyurtma yo'q.")
    )

    await call.message.edit_text(
        msg_text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=order_buttons + filter_buttons + [[InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_main")]]
        ),
    )


# --- ORDER DETAIL ---
@router.callback_query(F.data.startswith("adm_order_"))
async def adm_order_detail(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()

    order_id = _parse_cb_order_id(call.data.replace("adm_order_", "", 1))
    order = await db.get_order_by_id(order_id)
    if not order:
        await call.answer("Buyurtma topilmadi!", show_alert=True)
        return

    user = await db.get_user(order["user_id"]) if order.get("user_id") else {}
    user = user or {}
    items = order.get("items", []) or []
    items_text = (
        "\n".join(
            f"• {escape(str(item.get('emoji', '🍽')))} "
            f"{escape(str(item.get('name_uz') or item.get('name_ru') or item.get('name', 'Taom')))} "
            f"x{int(item.get('qty', 1))} — "
            f"{(int(float(item.get('price', 0))) * int(item.get('qty', 1))):,} so'm"
            for item in items
        )
        if items
        else "Ma'lumot yo'q"
    )
    status_map = {
        "new": "🆕 Yangi",
        "confirmed": "✅ Tasdiqlangan",
        "cooking": "👨‍🍳 Tayyorlanmoqda",
        "delivering": "🛵 Yo'lda",
        "delivered": "✅ Yetkazildi",
        "cancelled": "❌ Bekor qilingan",
    }

    u_name = escape(str(order.get("customer_name") or user.get("full_name") or "Noma'lum"))
    u_user = escape(str(user.get("username") or "Yo'q"))
    u_phone = escape(str(order.get("customer_phone") or user.get("phone") or "Yo'q"))
    o_address = escape(str(order.get("delivery_address") or "Yo'q"))
    o_note = escape(str(order.get("note") or "Yo'q"))
    clean_id = _parse_cb_order_id(order["id"])
    p_method = str(order.get("payment_method") or "cash").upper()
    p_status = str(order.get("payment_status") or "pending")
    discount = int(order.get("discount") or 0)
    points_used = int(order.get("loyalty_points_used") or 0)
    extra_lines = ""
    if discount > 0:
        extra_lines += f"🎟 Chegirma: -{discount:,} so'm\n"
    if points_used > 0:
        extra_lines += f"⭐ Ballar: -{points_used:,}\n"

    text = (
        f"🔖 <b>Buyurtma #{escape(clean_id)}</b>\n\n"
        f"👤 <b>Mijoz:</b> {u_name} (@{u_user})\n"
        f"📞 <b>Telefon:</b> {u_phone}\n"
        f"🆔 <b>ID:</b> <code>{user.get('id', '')}</code>\n\n"
        f"📦 <b>Tarkib:</b>\n{items_text}\n\n"
        f"🚚 Yetkazib berish: {order.get('delivery_fee', 0):,} so'm\n"
        f"{extra_lines}"
        f"💰 <b>Jami: {order.get('total', 0):,} so'm</b>\n"
        f"💳 <b>To'lov:</b> {escape(p_method)} ({escape(p_status)})\n\n"
        f"📍 <b>Manzil:</b> {o_address}\n"
        f"📝 <b>Izoh:</b> {o_note}\n\n"
        f"📊 <b>Status:</b> {escape(status_map.get(order['status'], order['status']))}"
    )

    actions = []
    s = order["status"]
    if s == "new":
        actions.append([
            InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"adm_status_{clean_id}_confirmed"),
            InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"adm_status_{clean_id}_cancelled"),
        ])
    elif s == "confirmed":
        actions.append([
            InlineKeyboardButton(text="👨‍🍳 Tayyorlanmoqda", callback_data=f"adm_status_{clean_id}_cooking")
        ])
    elif s == "cooking":
        actions.append([
            InlineKeyboardButton(text="🛵 Yo'lda", callback_data=f"adm_status_{clean_id}_delivering")
        ])
    elif s == "delivering":
        actions.append([
            InlineKeyboardButton(text="✅ Yetkazildi", callback_data=f"adm_status_{clean_id}_delivered")
        ])

    actions.append([InlineKeyboardButton(text="🔙 Orqaga", callback_data=f"adm_orders_{s}")])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=actions))


# --- STATUS UPDATE ---
@router.callback_query(F.data.startswith("adm_status_"))
async def adm_update_status(call: CallbackQuery, bot: Bot, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return

    body = call.data.replace("adm_status_", "", 1)
    if "_" not in body:
        await call.answer("Noto'g'ri format", show_alert=True)
        return
    raw_id, new_status = body.rsplit("_", 1)
    order_id = _parse_cb_order_id(raw_id)

    order = await db.get_order_by_id(order_id)
    if not order:
        await call.answer("Buyurtma topilmadi!", show_alert=True)
        return

    ok = await db.update_order_status(order["id"], new_status)
    if not ok:
        await call.answer("Holatni o'zgartirib bo'lmadi", show_alert=True)
        return

    from bot.api.router import _notify_customer_order_status
    asyncio.create_task(_notify_customer_order_status(bot, order["id"], new_status))

    await call.answer("Status yangilandi!")
    fake_call = FakeCall(call, f"adm_order_{_parse_cb_order_id(order['id'])}")
    await adm_order_detail(fake_call)


@router.callback_query(F.data.startswith("rate_"))
async def handle_rating(call: CallbackQuery, bot: Bot, **kwargs):
    body = call.data.replace("rate_", "", 1)
    if "_" not in body:
        await call.answer("Noto'g'ri baho", show_alert=True)
        return
    raw_id, rating_str = body.rsplit("_", 1)
    try:
        rating = int(rating_str)
    except ValueError:
        await call.answer("Noto'g'ri baho", show_alert=True)
        return

    if rating < 1 or rating > 5:
        await call.answer("Baho 1-5 orasida bo'lishi kerak", show_alert=True)
        return

    order_id = _parse_cb_order_id(raw_id)
    ok, reason = await db.update_order_rating_detailed(order_id, call.from_user.id, rating)
    if not ok:
        if reason == "already_rated":
            await call.answer("Bu buyurtma allaqachon baholangan!", show_alert=True)
        elif reason == "not_delivered":
            await call.answer("Faqat yetkazilgan buyurtmani baholash mumkin!", show_alert=True)
        else:
            await call.answer("Buyurtma topilmadi yoki sizga tegishli emas!", show_alert=True)
        return

    await call.answer("Rahmat!")
    await call.message.edit_text(
        f"✅ Buyurtma yetkazildi!\n\n🔖 <code>#{escape(order_id)}</code>\n\n⭐ Bahoyingiz: {rating}/5. Rahmat!",
        parse_mode="HTML",
    )

    if rating <= 2:
        await call.message.answer("Uzr! Muammoni hal qilamiz")
        admin_text = (
            f"⚠️ <b>Past baho!</b>\n\n"
            f"🔖 Buyurtma: <code>#{escape(order_id)}</code>\n"
            f"⭐ Baho: {rating}\n"
            f"👤 Mijoz ID: <code>{call.from_user.id}</code>"
        )
        if config.ADMIN_CHAT_ID:
            try:
                await bot.send_message(config.ADMIN_CHAT_ID, admin_text, parse_mode="HTML")
            except Exception as e:
                logger.error(f"low-rating alert to ADMIN_CHAT_ID failed: {e}")


# --- MENU MANAGEMENT ---
@router.callback_query(F.data == "adm_menu")
async def adm_menu(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Yangi taom", callback_data="adm_menu_add")],
        [InlineKeyboardButton(text="📋 Ro'yxat", callback_data="adm_menu_list_0")],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_main")],
    ])
    await call.message.edit_text("🍽 <b>Menyu boshqaruvi</b>", parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm_menu_list_"))
async def adm_menu_list(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    try:
        page = max(0, int(call.data.replace("adm_menu_list_", "")))
    except ValueError:
        page = 0
    items = await db._query(
        """
        SELECT * FROM menu_items WHERE is_deleted = FALSE
        ORDER BY sort_order LIMIT 8 OFFSET %s
        """,
        (page * 8,),
    )

    buttons = []
    for i in items:
        buttons.append([
            InlineKeyboardButton(
                text=f"{i.get('emoji', '🍽')} {i['name_uz']} — {i['price']:,} so'm"[:60],
                callback_data=f"adm_item_{i['id'][:8]}",
            )
        ])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"adm_menu_list_{page - 1}"))
    if len(items) == 8:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"adm_menu_list_{page + 1}"))
    if nav:
        buttons.append(nav)

    buttons.append([InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_menu")])
    await call.message.edit_text(
        "📋 <b>Taomlar:</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.callback_query(F.data.startswith("adm_imgup_"))
async def adm_image_upload_start(call: CallbackQuery, state: FSMContext, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    short_id = call.data.replace("adm_imgup_", "")
    item = await db.get_menu_item_by_short_id(short_id)
    if not item or not item.get("product_code"):
        await call.answer("Mahsulot yoki product_code topilmadi", show_alert=True)
        return
    await state.set_state(ImageUploadStates.waiting_photo)
    await state.update_data(
        menu_item_id=item["id"],
        product_code=item["product_code"],
        admin_user_id=call.from_user.id,
    )
    await call.answer()
    await call.message.edit_text(
        "📷 Iltimos, rasmini yuboring (photo).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Bekor qilish", callback_data="adm_main")]]),
    )


@router.message(F.content_type == ContentType.PHOTO, ImageUploadStates.waiting_photo)
async def adm_image_received(message: Message, state: FSMContext, bot: Bot, **kwargs):
    if not await is_admin(message.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    if message.from_user.id != data.get("admin_user_id"):
        await message.answer("Bu tasvir sizga emas.")
        return

    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    file_content = await bot.download_file(file.file_path)
    raw_bytes = file_content.read() if hasattr(file_content, "read") else bytes(file_content)

    try:
        result = await ImageService.upload_product_image(
            product_code=data["product_code"],
            raw_bytes=raw_bytes,
            uploaded_by=data["admin_user_id"],
        )
    except ImageServiceError as e:
        await message.answer(f"❌ Xatolik: {escape(str(e))}", parse_mode="HTML")
        await state.clear()
        return

    await state.clear()
    if result.was_duplicate:
        await message.answer("⚠️ Tasvir takroriy, yangilanish qilinmadi.")
    else:
        await message.answer(
            f"✅ Tasvir yuklandi!\nMain: {escape(result.main_url)}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="📋 Taom sahifasiga", callback_data=f"adm_item_{data['menu_item_id'][:8]}")]]
            ),
        )


@router.callback_query(F.data.startswith("adm_item_"))
async def adm_item_detail(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    short_id = call.data.replace("adm_item_", "")
    i = await db.get_menu_item_by_short_id(short_id)
    if not i:
        await call.answer("Taom topilmadi", show_alert=True)
        return

    status_text = "✅ Faol" if i.get("is_available") else "❌ O'chirilgan"
    text = f"{escape(str(i.get('emoji', '🍽')))} <b>{escape(str(i['name_uz']))}</b>\n\nNarx: {i['price']:,} so'm\nStatus: {status_text}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Statusni almashtirish", callback_data=f"adm_toggle_{i['id'][:8]}")],
        [InlineKeyboardButton(text="🗑 O'chirish", callback_data=f"adm_delete_{i['id'][:8]}")],
        [InlineKeyboardButton(text="📷 Rasm yuklash", callback_data=f"adm_imgup_{i['id'][:8]}")],
        [InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_menu_list_0")],
    ])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm_toggle_"))
async def adm_toggle_item(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    short_id = call.data.replace("adm_toggle_", "")
    item = await db.get_menu_item_by_short_id(short_id)
    if item:
        await db.update_menu_item(item["id"], {"is_available": not item.get("is_available", True)})
    await call.answer("O'zgartirildi!")
    fake_call = FakeCall(call, f"adm_item_{short_id}")
    await adm_item_detail(fake_call)


@router.callback_query(F.data.startswith("adm_delete_"))
async def adm_delete_item(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    short_id = call.data.replace("adm_delete_", "")
    item = await db.get_menu_item_by_short_id(short_id)
    if not item:
        await call.answer("Taom topilmadi", show_alert=True)
        return
    await call.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Ha", callback_data=f"adm_delconf_{short_id}"),
        InlineKeyboardButton(text="Yo'q", callback_data=f"adm_item_{short_id}"),
    ]])
    await call.message.edit_text(f"🗑 {escape(str(item['name_uz']))}ni o'chirasizmi?", parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm_delconf_"))
async def adm_delconf(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    role = await get_cached_role(call.from_user.id)
    if role != "superadmin":
        await call.answer("Faqat superadmin taomni o'chirishi mumkin", show_alert=True)
        return
    short_id = call.data.replace("adm_delconf_", "")
    item = await db.get_menu_item_by_short_id(short_id)
    if item:
        await db.delete_menu_item(item["id"])
    await call.answer("O'chirildi!")
    fake_call = FakeCall(call, "adm_menu_list_0")
    await adm_menu_list(fake_call)


# --- MENU ADD ---
@router.callback_query(F.data == "adm_menu_add")
async def adm_add_start(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    await call.message.answer(
        "➕ Yangi taom qo'shish uchun /menu_add buyrug'ini yuboring.\n"
        "U sizdan UZ/RU/EN nomlar, tavsif, narx, emoji, badge va rasmni ketma-ket so'raydi."
    )


# --- USERS & BLOCKS ---
@router.callback_query(F.data == "adm_users")
async def adm_users(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    users, total = await asyncio.gather(
        db.get_all_users(limit=10),
        db._query("SELECT COUNT(*) AS count FROM users"),
    )
    btns = []
    for u in users:
        status_icon = "🚫" if u.get("is_blocked") else "✅"
        u_name = u.get("full_name") or "Noma'lum"
        btns.append([InlineKeyboardButton(text=f"{status_icon} {u_name}"[:60], callback_data=f"adm_u_{u['id']}")])

    btns.append([InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_main")])
    await call.message.edit_text(
        f"👥 Foydalanuvchilar (jami: {total[0]['count'] if total else 0})",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=btns),
    )


@router.callback_query(F.data.startswith("adm_u_"))
async def adm_user_det(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    try:
        u_id = int(call.data.replace("adm_u_", ""))
    except ValueError:
        return
    u = await db.get_user(u_id)
    if not u:
        return
    u_name = escape(str(u.get("full_name") or "Noma'lum"))
    status_text = "🚫 Bloklangan" if u.get("is_blocked") else "✅ Faol"
    text = f"👤 {u_name}\nID: <code>{u['id']}</code>\nStatus: {status_text}"
    kb = [[
        InlineKeyboardButton(text="Bloklash/Ochish", callback_data=f"adm_ublock_{u['id']}"),
        InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_users"),
    ]]
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.callback_query(F.data.startswith("adm_ublock_"))
async def adm_ublock(call: CallbackQuery, **kwargs):
    if await get_cached_role(call.from_user.id) != "superadmin":
        await call.answer("Bu amal faqat superadmin uchun!", show_alert=True)
        return
    try:
        u_id = int(call.data.replace("adm_ublock_", ""))
    except ValueError:
        return
    u = await db.get_user(u_id)
    if u:
        new_v = not bool(u.get("is_blocked"))
        await db.update_user_block(u_id, new_v)
        invalidate_user_cache(u_id)
    await call.answer("O'zgartirildi")
    fake_call = FakeCall(call, f"adm_u_{u_id}")
    await adm_user_det(fake_call)


# --- BROADCAST ---
@router.callback_query(F.data == "adm_broadcast")
async def adm_br_start(call: CallbackQuery, state: FSMContext, **kwargs):
    if await get_cached_role(call.from_user.id) != "superadmin":
        await call.answer("Broadcast faqat superadmin uchun!", show_alert=True)
        return
    await call.answer()
    await state.set_state(BroadcastStates.message)
    await call.message.edit_text("📢 Xabarni yozing:")


@router.message(BroadcastStates.message)
async def adm_br_msg(message: Message, state: FSMContext, **kwargs):
    if not await is_admin(message.from_user.id):
        await state.clear()
        return
    if not message.text:
        await message.answer("Iltimos, matn yuboring.")
        return
    if len(message.text) > 4000:
        await message.answer("Xabar juda uzun (maksimum 4000 belgi).")
        return
    from bot.utils.broadcast import sanitize_telegram_html
    await state.update_data(m=message.text)
    await state.set_state(BroadcastStates.confirm)
    await message.answer(
        f"Yuborishni tasdiqlaysizmi?\n\n{sanitize_telegram_html(message.text)}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Ha", callback_data="adm_br_send"),
            InlineKeyboardButton(text="❌ Yo'q", callback_data="adm_main"),
        ]]),
    )


@router.callback_query(F.data == "adm_br_send", BroadcastStates.confirm)
async def adm_br_send(call: CallbackQuery, state: FSMContext, bot: Bot, **kwargs):
    if await get_cached_role(call.from_user.id) != "superadmin":
        await state.clear()
        await call.answer("Broadcast faqat superadmin uchun!", show_alert=True)
        return
    d = await state.get_data()
    msg = d.get("m", "")
    await state.clear()
    await call.answer("Yuborish boshlandi ✅")
    await call.message.answer("📤 Xabar orqa fonda barcha foydalanuvchilarga yuborilmoqda...")
    asyncio.create_task(_run_telegram_broadcast(bot, msg, call.message, created_by=call.from_user.id))


async def _run_telegram_broadcast(bot: Bot, msg: str, notify_message, created_by: int = 0) -> None:
    sent, total = await send_telegram_broadcast(bot, msg, created_by=created_by)
    logger.info(f"telegram_broadcast.finished sent={sent} total={total}")
    try:
        await notify_message.answer(f"✅ Yakunlandi: {sent} ta foydalanuvchiga yuborildi.")
    except Exception:
        pass


# --- COUPONS ---
@router.callback_query(F.data == "adm_coupons")
async def adm_coupons(call: CallbackQuery, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    c = await db._query("SELECT * FROM coupons WHERE is_active = TRUE")
    coupon_lines = []
    for x in c:
        unit = "%" if x["discount_type"] == "percent" else " sum"
        coupon_lines.append(f"• {escape(str(x['code']))} ({x['discount_value']}{unit})")

    coupons_text = "\n".join(coupon_lines) if coupon_lines else "Yo'q"
    text = f"🎟 <b>Kuponlar:</b>\n\n{coupons_text}"
    kb = [[
        InlineKeyboardButton(text="➕ Yangi", callback_data="adm_c_add"),
        InlineKeyboardButton(text="🔙 Orqaga", callback_data="adm_main"),
    ]]
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.callback_query(F.data == "adm_c_add")
async def adm_c_add(call: CallbackQuery, state: FSMContext, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    await state.set_state(CouponAddStates.code)
    await call.message.edit_text("🎟 Kod (masalan: HOT20):")


@router.message(CouponAddStates.code)
async def adm_c_code(message: Message, state: FSMContext, **kwargs):
    if not await is_admin(message.from_user.id):
        await state.clear()
        return
    code = (message.text or "").strip().upper()
    if not code or len(code) > 32:
        await message.answer("Kupon kodi 1-32 belgi bo'lishi kerak:")
        return
    await state.update_data(code=code)
    await state.set_state(CouponAddStates.type)
    await message.answer(
        "Turi:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="%", callback_data="ctype_percent"),
            InlineKeyboardButton(text="Sum", callback_data="ctype_fixed"),
        ]]),
    )


@router.callback_query(F.data.startswith("ctype_"), CouponAddStates.type)
async def adm_c_type(call: CallbackQuery, state: FSMContext, **kwargs):
    if not await is_admin(call.from_user.id):
        await state.clear()
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await call.answer()
    await state.update_data(t=call.data.replace("ctype_", ""))
    await state.set_state(CouponAddStates.value)
    await call.message.edit_text("Qiymat (raqam):")


@router.message(CouponAddStates.value)
async def adm_c_val(message: Message, state: FSMContext, **kwargs):
    if not await is_admin(message.from_user.id):
        await state.clear()
        return
    try:
        v = int((message.text or "").strip())
    except ValueError:
        await message.answer("Faqat musbat butun son kiriting:")
        return
    d = await state.get_data()
    if v <= 0 or (d.get("t") == "percent" and v > 100):
        await message.answer("Qiymat noto'g'ri (foiz 1-100, summa > 0):")
        return

    coupon = {
        "id": str(uuid.uuid4()),
        "code": d["code"],
        "discount_type": d["t"],
        "discount_value": v,
        "max_uses": 100,
        "used_count": 0,
        "is_active": True,
    }
    created = await db.create_coupon(coupon)
    await state.clear()
    if not created:
        await message.answer("❌ Kupon saqlanmadi (ehtimol bu kod allaqachon mavjud).")
        return

    await message.answer(
        f"✅ Kupon saqlandi: <b>{escape(d['code'])}</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🎟 Kuponlar ro'yxati", callback_data="adm_coupons")]]
        ),
    )


# --- BACK TO MAIN ---
@router.callback_query(F.data == "adm_main")
async def adm_main(call: CallbackQuery, state: FSMContext, **kwargs):
    if not await is_admin(call.from_user.id):
        await call.answer("Ruxsat yo'q", show_alert=True)
        return
    await state.clear()
    await call.message.edit_text(
        "🍔 <b>GUSTO — Admin Panel</b>\n\nBoshqarish uchun bo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=_admin_main_keyboard(),
    )
    await call.answer()

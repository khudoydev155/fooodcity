import asyncio
import logging
from datetime import datetime
from html import escape
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import config
from bot.database import TASHKENT_TZ, db
from bot.middlewares.auth import get_cached_role, is_admin

logger = logging.getLogger(__name__)

router = Router()


async def _authorize_courier_action(user_id: int, order: dict) -> tuple[bool, bool]:
    """
    Returns (is_allowed, is_admin_override).
    Prevents arbitrary Telegram users from hijacking unassigned or another courier's orders.
    """
    if await is_admin(user_id):
        return True, True
    role = await get_cached_role(user_id)
    if role != "courier":
        return False, False
    assigned_courier_id = order.get("courier_id")
    if assigned_courier_id is None or int(assigned_courier_id) != int(user_id):
        return False, False
    return True, False


def build_nav_urls(location: dict | None) -> tuple[str, str]:
    """Yandex va Google xaritalari uchun navigatsiya havolalarini shakllantiradi."""
    if not isinstance(location, dict):
        return "", ""
    lat = location.get("lat") or location.get("latitude")
    lon = location.get("lon") or location.get("longitude")
    if lat is None or lon is None:
        return "", ""
    yandex_url = f"https://yandex.uz/maps/?rtext=~{lat},{lon}&rtt=auto"
    google_url = f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}"
    return yandex_url, google_url


def build_courier_message_text(order: dict, stage: str = "assigned") -> str:
    """Kuryer uchun bosqichga mos boy HTML matn shakllantiradi."""
    customer = order.get("users") or {}
    customer_name = escape(str(order.get("customer_name") or customer.get("full_name") or "Mijoz"))
    username = str(customer.get("username") or "").strip()
    phone = str(order.get("customer_phone") or order.get("phone") or customer.get("phone") or "").strip()

    phone_html = (
        f'<a href="tel:{quote(phone, safe="+")}">{escape(phone)}</a>'
        if phone
        else "<i>Ko'rsatilmagan</i>"
    )

    if username:
        customer_name += f" (@{escape(username.lstrip('@'))})"

    address = str(order.get("delivery_address") or "Olib ketish").strip()

    stage_headers = {
        "assigned": "🛵 <b>Sizga yangi buyurtma biriktirildi!</b>",
        "delivering": "🚚 <b>Buyurtma yo'lda (Yetkazilmoqda)</b>",
        "arrived": "📍 <b>Yetib kelindi (Mijoz eshigi oldida)</b>",
        "delivered": "✅ <b>BUYURTMA MUVAFFAQIYATLI YETKAZILDI!</b>",
        "rejected": "❌ <b>Siz ushbu buyurtmani rad etdingiz.</b>",
    }
    header = stage_headers.get(stage, "📦 <b>Buyurtma ma'lumotlari</b>")

    items_list = []
    for item in order.get("items") or []:
        name = escape(str(item.get("name_uz") or item.get("name") or "Taom"))
        qty = int(item.get("qty") or item.get("quantity") or 1)
        price = int(float(item.get("price") or 0))
        items_list.append(f"• {name} x{qty} — {price * qty:,} so'm")
    items_text = "\n".join(items_list) if items_list else "<i>(Taomlar ko'rsatilmagan)</i>"

    total = int(float(order.get("total") or 0))
    delivery_fee = int(float(order.get("delivery_fee") or 0))
    discount = int(float(order.get("discount") or 0))

    payment_method = str(order.get("payment_method") or "cash").lower()
    payment_status = str(order.get("payment_status") or "pending").lower()

    if payment_method in ("click", "payme") and payment_status == "paid":
        payment_badge = f"🟢 <b>TO'LANGAN ({payment_method.upper()})</b>\n⚠️ <i>Mijozdan naqd pul OLINMAYDI!</i>"
    elif payment_method in ("click", "payme"):
        payment_badge = f"🟡 <b>{payment_method.upper()} (To'lov kutilmoqda)</b>"
    else:
        payment_badge = f"💵 <b>NAQD TO'LOV</b>\n👉 <i>Mijozdan <b>{total:,} so'm</b> naqd pul oling!</i>"

    note = str(order.get("note") or "").strip()
    note_line = f"\n💬 <b>Izoh:</b> <i>{escape(note)}</i>" if note else ""

    text = (
        f"{header}\n\n"
        f"🔖 Buyurtma: <code>#{escape(str(order.get('id') or ''))}</code>\n"
        f"👤 Mijoz: <b>{customer_name}</b>\n"
        f"📞 Telefon: {phone_html}\n"
        f"📍 Manzil: <b>{escape(address)}</b>\n"
        f"{note_line}\n"
        f"📋 <b>Tarkibi:</b>\n{items_text}\n\n"
        f"🛵 Yetkazish: {delivery_fee:,} so'm\n"
    )
    if discount > 0:
        text += f"🎁 Chegirma: -{discount:,} so'm\n"
    text += f"💰 <b>Jami to'lov: {total:,} so'm</b>\n\n{payment_badge}"

    if stage == "delivered":
        now_time = datetime.now(TASHKENT_TZ).strftime("%H:%M")
        text += f"\n\n⏰ Yetkazilgan vaqt: <b>{now_time}</b>"

    return text


def build_courier_keyboard(order: dict, stage: str = "assigned") -> InlineKeyboardMarkup | None:
    if stage in ("delivered", "rejected"):
        return None

    order_id = str(order.get("id")).lstrip("#")
    customer = order.get("users") or {}
    username = str(customer.get("username") or "").strip()
    location = order.get("location")
    yandex_url, _ = build_nav_urls(location)

    keyboard = []

    if stage == "assigned":
        keyboard.append([
            InlineKeyboardButton(text="✅ Qabul qilish", callback_data=f"cr_acc_{order_id}"),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"cr_rej_{order_id}"),
        ])
        if yandex_url:
            keyboard.append([InlineKeyboardButton(text="🗺 Xaritada ko'rish", url=yandex_url)])

    elif stage == "delivering":
        if yandex_url:
            keyboard.append([InlineKeyboardButton(text="🗺 Yandex Navigator", url=yandex_url)])
        keyboard.append([InlineKeyboardButton(text="📍 Manzilga yetib bordim", callback_data=f"cr_arr_{order_id}")])
        if username:
            clean_user = username.lstrip("@")
            keyboard.append([InlineKeyboardButton(text="💬 Mijoz bilan Telegramda yozish", url=f"https://t.me/{clean_user}")])

    elif stage == "arrived":
        total = int(float(order.get("total") or 0))
        payment_method = str(order.get("payment_method") or "cash").lower()
        payment_status = str(order.get("payment_status") or "pending").lower()

        if payment_method in ("click", "payme") and payment_status == "paid":
            btn_text = "✅ Buyurtma topshirildi (To'langan)"
        else:
            btn_text = f"💵 {total:,} so'm olindi va topshirildi"

        keyboard.append([InlineKeyboardButton(text=btn_text, callback_data=f"cr_del_{order_id}")])
        if yandex_url:
            keyboard.append([InlineKeyboardButton(text="🗺 Xarita", url=yandex_url)])
        if username:
            clean_user = username.lstrip("@")
            keyboard.append([InlineKeyboardButton(text="💬 Mijoz bilan Telegramda yozish", url=f"https://t.me/{clean_user}")])

    return InlineKeyboardMarkup(inline_keyboard=keyboard) if keyboard else None


# ─── CALLBACK HANDLERS ────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("cr_acc_"))
async def handle_courier_accept(call: CallbackQuery, bot: Bot):
    order_id = call.data.replace("cr_acc_", "", 1).lstrip("#")
    user_id = call.from_user.id

    order = await db.get_order_for_courier_notification(order_id)
    if not order:
        await call.answer("❌ Buyurtma topilmadi!", show_alert=True)
        return

    allowed, is_adm = await _authorize_courier_action(user_id, order)
    if not allowed:
        await call.answer("⚠️ Bu buyurtma sizga biriktirilmagan!", show_alert=True)
        return

    if order.get("status") in ("delivered", "cancelled"):
        await call.answer("⚠️ Bu buyurtma allaqachon yakunlangan.", show_alert=True)
        return

    if is_adm and int(order.get("courier_id") or 0) != user_id:
        success = await db.update_order_status(order["id"], "delivering")
    else:
        success = await db.update_order_status_as_courier(order["id"], user_id, "delivering")

    if not success:
        await call.answer("❌ Statusni yangilab bo'lmadi!", show_alert=True)
        return

    order["status"] = "delivering"

    customer_id = order.get("user_id")
    if customer_id and int(customer_id) > 0:
        try:
            await bot.send_message(
                customer_id,
                f"🛵 <b>Kuryerimiz yo'lga chiqdi!</b>\n\n"
                f"🔖 Buyurtma: <code>#{escape(order_id)}</code>\n"
                f"Kuryer taomlarni olib sizning manzilingiz tomon harakatlanmoqda. "
                f"Iltimos, telefoningizga e'tiborli bo'ling.",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug("Failed to notify customer on courier accept: %s", e)

    new_text = build_courier_message_text(order, stage="delivering")
    new_kb = build_courier_keyboard(order, stage="delivering")
    try:
        await call.message.edit_text(new_text, reply_markup=new_kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        logger.warning("Edit message on cr_acc failed: %s", e)

    await call.answer("✅ Buyurtmani qabul qildingiz! Yo'lingiz bexatar bo'lsin.")


@router.callback_query(F.data.startswith("cr_rej_"))
async def handle_courier_reject(call: CallbackQuery, bot: Bot):
    order_id = call.data.replace("cr_rej_", "", 1).lstrip("#")
    user_id = call.from_user.id

    order = await db.get_order_for_courier_notification(order_id)
    if not order:
        await call.answer("❌ Buyurtma topilmadi!", show_alert=True)
        return

    allowed, _ = await _authorize_courier_action(user_id, order)
    if not allowed:
        await call.answer("⚠️ Bu buyurtma sizga biriktirilmagan!", show_alert=True)
        return

    await db.unassign_courier(order["id"], int(order.get("courier_id") or user_id))

    new_text = build_courier_message_text(order, stage="rejected")
    try:
        await call.message.edit_text(new_text, reply_markup=None, parse_mode="HTML")
    except Exception as e:
        logger.warning("Edit message on cr_rej failed: %s", e)

    if config.ADMIN_CHAT_ID:
        admin_alert = (
            f"⚠️ <b>Kuryer buyurtmani rad etdi!</b>\n\n"
            f"🔖 Buyurtma: <code>#{escape(order_id)}</code>\n"
            f"👤 Kuryer: <b>{escape(call.from_user.full_name)}</b>\n\n"
            f"👉 Iltimos, admin paneldan ushbu buyurtmaga boshqa kuryer biriktiring."
        )
        try:
            await bot.send_message(config.ADMIN_CHAT_ID, admin_alert, parse_mode="HTML")
        except Exception as e:
            logger.error("Admin alert on courier reject failed: %s", e)

    await call.answer("Buyurtma rad etildi.")


@router.callback_query(F.data.startswith("cr_arr_"))
async def handle_courier_arrived(call: CallbackQuery, bot: Bot):
    order_id = call.data.replace("cr_arr_", "", 1).lstrip("#")
    user_id = call.from_user.id

    order = await db.get_order_for_courier_notification(order_id)
    if not order:
        await call.answer("❌ Buyurtma topilmadi!", show_alert=True)
        return

    allowed, _ = await _authorize_courier_action(user_id, order)
    if not allowed:
        await call.answer("⚠️ Bu buyurtma sizga biriktirilmagan!", show_alert=True)
        return

    if order.get("status") in ("delivered", "cancelled"):
        await call.answer("⚠️ Bu buyurtma allaqachon yakunlangan.", show_alert=True)
        return

    customer_id = order.get("user_id")
    if customer_id and int(customer_id) > 0:
        try:
            await bot.send_message(
                customer_id,
                f"🔔 <b>Kuryer yetib keldi!</b>\n\n"
                f"🔖 Buyurtma: <code>#{escape(order_id)}</code>\n"
                f"Kuryerimiz siz ko'rsatgan manzilga yetib keldi. Iltimos, buyurtmangizni qabul qilib oling.",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug("Failed to notify customer on courier arrived: %s", e)

    new_text = build_courier_message_text(order, stage="arrived")
    new_kb = build_courier_keyboard(order, stage="arrived")
    try:
        await call.message.edit_text(new_text, reply_markup=new_kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        logger.warning("Edit message on cr_arr failed: %s", e)

    await call.answer("📍 Mijozga yetib kelganingiz xabar qilindi!")


@router.callback_query(F.data.startswith("cr_del_"))
async def handle_courier_delivered(call: CallbackQuery, bot: Bot):
    order_id = call.data.replace("cr_del_", "", 1).lstrip("#")
    user_id = call.from_user.id

    order = await db.get_order_for_courier_notification(order_id)
    if not order:
        await call.answer("❌ Buyurtma topilmadi!", show_alert=True)
        return

    allowed, is_adm = await _authorize_courier_action(user_id, order)
    if not allowed:
        await call.answer("⚠️ Bu buyurtma sizga biriktirilmagan!", show_alert=True)
        return

    if order.get("status") in ("delivered", "cancelled"):
        await call.answer("⚠️ Bu buyurtma allaqachon yakunlangan.", show_alert=True)
        return

    if is_adm and int(order.get("courier_id") or 0) != user_id:
        success = await db.update_order_status(order["id"], "delivered")
    else:
        success = await db.update_order_status_as_courier(order["id"], user_id, "delivered")

    if not success:
        await call.answer("❌ Buyurtmani yakunlab bo'lmadi!", show_alert=True)
        return

    order["status"] = "delivered"
    if str(order.get("payment_method") or "cash").lower() == "cash":
        order["payment_status"] = "paid"

    customer_id = order.get("user_id")
    if customer_id and int(customer_id) > 0:
        rating_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⭐⭐⭐⭐⭐ Ajoyib!", callback_data=f"rate_{order_id}_5")],
            [InlineKeyboardButton(text="👍 Yaxshi", callback_data=f"rate_{order_id}_4")],
            [InlineKeyboardButton(text="👎 Yomon", callback_data=f"rate_{order_id}_1")],
        ])
        try:
            await bot.send_message(
                customer_id,
                f"✅ <b>Buyurtmangiz yetkazildi!</b>\n\n"
                f"🔖 Buyurtma: <code>#{escape(order_id)}</code>\n"
                f"Yoqimli ishtaha! Bizning xizmatimizni baholang:",
                reply_markup=rating_kb,
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug("Failed to notify customer on delivered: %s", e)

    new_text = build_courier_message_text(order, stage="delivered")
    try:
        await call.message.edit_text(new_text, reply_markup=None, parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        logger.warning("Edit message on cr_del failed: %s", e)

    await call.answer("🎉 Buyurtma muvaffaqiyatli yakunlandi! Rahmat.")


# ─── COURIER STATS & COMMANDS ────────────────────────────────────────────────

@router.message(Command("kassa", "hisobot", "courier"))
async def cmd_courier_stats(message: Message):
    user_id = message.from_user.id
    role = await get_cached_role(user_id)
    if role not in ("courier", "admin", "superadmin"):
        await message.answer("Siz kuryerlar ro'yxatida emassiz.")
        return

    stats, active_orders = await asyncio.gather(
        db.get_courier_daily_stats(user_id),
        db.get_courier_orders(user_id),
    )

    text = (
        f"📊 <b>Kuryer hisoboti (Bugun)</b>\n\n"
        f"🛵 <b>Hozirgi faol buyurtmalar:</b> {len(active_orders)} ta\n"
        f"✅ <b>Yetkazilgan buyurtmalar:</b> {stats['delivered_count']} ta\n"
        f"💵 <b>Kassaga topshiriladigan naqd pul:</b> {stats['total_cash_to_deposit']:,} so'm\n"
    )
    if stats["total_delivery_fees"] > 0:
        text += f"📦 <b>Jami yetkazish to'lovlari:</b> {stats['total_delivery_fees']:,} so'm\n"

    await message.answer(text, parse_mode="HTML")

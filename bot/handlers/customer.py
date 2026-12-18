from html import escape
import logging
import aiohttp
from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    WebAppInfo,
)

from bot.config import config
from bot.database import db, is_user_cash_restricted
from bot.middlewares.i18n import set_cached_lang
from bot.services.otp_service import normalize_uz_phone

logger = logging.getLogger(__name__)
router = Router()

PHONE_SHARE_TEXT = "📱 Telefon raqamimni ulashish"


def phone_request_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=PHONE_SHARE_TEXT, request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def order_keyboard() -> InlineKeyboardMarkup | None:
    if not config.MINI_APP_URL:
        return None
    if config.MINI_APP_URL.startswith("https://"):
        btn = InlineKeyboardButton(text="🍽 Buyurtma berish", web_app=WebAppInfo(url=config.MINI_APP_URL))
    else:
        btn = InlineKeyboardButton(text="🍽 Buyurtma berish (Brauzerda)", url=config.MINI_APP_URL)
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])


def get_language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="lang_uz"),
            InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang_ru"),
            InlineKeyboardButton(text="🇬🇧 English", callback_data="lang_en"),
        ]
    ])


@router.message(CommandStart())
async def cmd_start(message: Message):
    user = await db.get_or_create_user(message.from_user)
    if not user:
        await message.answer("Ma'lumotlaringizni saqlab bo'lmadi. Iltimos, birozdan so'ng qayta urinib ko'ring.")
        return

    if config.MINI_APP_URL and config.MINI_APP_URL.startswith("https://"):
        try:
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=MenuButtonWebApp(
                    text="🍽 Menyu",
                    web_app=WebAppInfo(url=config.MINI_APP_URL),
                ),
            )
        except Exception:
            pass

    raw_text = (message.text or "").strip()
    start_parts = raw_text.split(maxsplit=1)
    start_payload = start_parts[1].strip() if len(start_parts) > 1 else ""

    if start_payload.startswith("web_") and message.chat.type == "private":
        nonce = start_payload[4:].strip()
        started = await db.mark_web_nonce_bot_started(nonce, message.from_user.id) if nonce else None
        if not started:
            await message.answer(
                "⏳ Tasdiqlash havolasi eskirgan yoki allaqachon ishlatilgan.\n"
                "Iltimos, saytga qaytib yangi tasdiqlash havolasini oching."
            )
            return
        nonce_lang = started.get("lang") or "uz"
        prompt_map = {
            "uz": (
                "🔐 <b>GUSTO veb-saytiga kirishni tasdiqlash</b>\n\n"
                "Buyurtmani davom ettirish uchun pastdagi tugma orqali o'z telefon raqamingizni ulashing."
            ),
            "ru": (
                "🔐 <b>Подтверждение входа на сайт GUSTO</b>\n\n"
                "Нажмите кнопку ниже, чтобы подтвердить ваш номер телефона и продолжить заказ."
            ),
            "en": (
                "🔐 <b>Confirm your GUSTO web sign-in</b>\n\n"
                "Tap the button below to share your own Telegram phone number and continue your order."
            ),
        }
        await message.answer(
            prompt_map.get(nonce_lang, prompt_map["uz"]),
            reply_markup=phone_request_keyboard(),
            parse_mode="HTML",
        )
        return

    if "share_phone" in raw_text:
        await message.answer(
            "Telefon raqamingizni tasdiqlash uchun quyidagi tugmani bosing:",
            reply_markup=phone_request_keyboard(),
        )
        return

    welcome_text = (
        f"👋 <b>Assalomu alaykum, {escape(message.from_user.full_name)}!</b>\n\n"
        "GUSTO fast-food kafesining rasmiy botiga xush kelibsiz.\n"
        "Pastdagi tugma orqali menyuni ochib, buyurtma berishingiz mumkin."
    )
    await message.answer(
        welcome_text,
        reply_markup=order_keyboard(),
        parse_mode="HTML",
    )


@router.message(Command("phone"))
async def cmd_request_phone(message: Message):
    if message.chat.type != "private":
        await message.answer("Telefon raqamingizni bot bilan shaxsiy chatda ulashing.")
        return
    await message.answer(
        "Telefon raqamingizni tasdiqlash uchun quyidagi tugmani bosing. "
        "Faqat o'zingizning Telegram akkauntingizga tegishli kontakt qabul qilinadi.",
        reply_markup=phone_request_keyboard(),
    )


@router.message(F.contact)
async def handle_contact(message: Message):
    contact = message.contact
    sender = message.from_user
    if not contact or not sender:
        return

    if message.chat.type != "private":
        await message.answer("Telefon raqamingizni bot bilan shaxsiy chatda ulashing.")
        return

    if contact.user_id != sender.id:
        if contact.user_id is None:
            error_message = (
                "Telegram bu kontakt sizga tegishli ekanini tasdiqlay olmadi. "
                "Kontaktni qo'lda tanlamasdan, pastdagi raqam ulashish tugmasini bosing."
            )
        else:
            error_message = (
                "Boshqa odamning raqami qabul qilinmaydi. "
                "Iltimos, pastdagi tugma orqali o'z raqamingizni ulashing."
            )
        await message.answer(error_message, reply_markup=phone_request_keyboard())
        return

    raw_phone = str(contact.phone_number or "").strip()
    digits = "".join(ch for ch in raw_phone if ch.isdigit())
    clean_phone = normalize_uz_phone(raw_phone) or (f"+{digits}" if digits else raw_phone)

    user = await db.get_or_create_user(sender)
    if not user or not await db.verify_user_phone(sender.id, clean_phone):
        await message.answer(
            "Telefon raqamingizni saqlashda xatolik yuz berdi. Iltimos, qayta urinib ko'ring.",
            reply_markup=phone_request_keyboard(),
        )
        return

    pending_nonce = await db.get_latest_started_web_nonce_for_user(sender.id)
    if pending_nonce:
        expected_phone = str(pending_nonce.get("expected_phone") or "").strip()
        nonce_lang = pending_nonce.get("lang") or "uz"
        if expected_phone and clean_phone != expected_phone:
            mismatch_msgs = {
                "uz": (
                    "⚠️ Saytda kiritilgan telefon raqami Telegram raqamingizga mos kelmadi.\n"
                    "Saytga qaytib, aynan shu Telegram raqamingizni kiriting."
                ),
                "ru": (
                    "⚠️ Номер телефона, указанный на сайте, не совпадает с вашим номером в Telegram.\n"
                    "Вернитесь на сайт и введите номер этого Telegram-аккаунта."
                ),
                "en": (
                    "⚠️ The phone number entered on the website does not match your Telegram phone number.\n"
                    "Please return to the website and enter your Telegram phone number."
                ),
            }
            await message.answer(
                mismatch_msgs.get(nonce_lang, mismatch_msgs["uz"]),
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        verified_row = await db.verify_web_auth_nonce(pending_nonce["nonce"], sender.id, clean_phone)
        if verified_row:
            ok_msgs = {
                "uz": "✅ Telefon raqamingiz tasdiqlandi! Endi saytga qaytib buyurtmani yakunlashingiz mumkin.",
                "ru": "✅ Номер телефона подтверждён! Теперь вы можете вернуться на сайт и оформить заказ.",
                "en": "✅ Phone number verified! You can now return to the website and complete your order.",
            }
            kb = None
            if config.WEB_APP_URL and config.WEB_APP_URL.startswith(("https://", "http://")):
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(
                        text="🌐 Saytga qaytish" if nonce_lang == "uz" else ("🌐 Вернуться на сайт" if nonce_lang == "ru" else "🌐 Return to website"),
                        url=config.WEB_APP_URL,
                    )
                ]])
            await message.answer(
                ok_msgs.get(nonce_lang, ok_msgs["uz"]),
                reply_markup=ReplyKeyboardRemove(),
            )
            if kb:
                await message.answer("👇", reply_markup=kb)
            return

    await message.answer(
        "✅ Telefon raqamingiz Telegram orqali tasdiqlandi.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(
        "Endi menyuni ochib buyurtma berishingiz mumkin.",
        reply_markup=order_keyboard(),
    )


@router.message(F.location)
async def handle_location(message: Message):
    user_id = message.from_user.id
    lat = message.location.latitude
    lon = message.location.longitude

    timeout = aiohttp.ClientTimeout(total=6)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}&format=json&accept-language=uz"
            headers = {"User-Agent": "FoodCityBot/1.0"}
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    address = str(data.get("display_name") or f"{lat:.5f}, {lon:.5f}")
                    await db.update_user_location(user_id, lat, lon, address)
                    await message.answer(
                        f"📍 Manzilingiz saqlandi:\n<code>{escape(address)}</code>",
                        parse_mode="HTML",
                    )
                    return
    except Exception as e:
        logger.warning("Nominatim reverse geocode failed: %s", e)

    await db.update_user_location(user_id, lat, lon, f"{lat:.5f}, {lon:.5f}")
    await message.answer("📍 Joylashuvingiz saqlandi!")


@router.message(Command("profile"))
async def cmd_profile(message: Message):
    u = await db.get_user(message.from_user.id)
    if not u:
        u = await db.get_or_create_user(message.from_user)
    if not u:
        await message.answer("Profil ma'lumotlarini yuklab bo'lmadi.")
        return
    cash_restricted, _, _, _ = is_user_cash_restricted(u)
    text = (
        f"👤 <b>{escape(str(u.get('full_name') or message.from_user.full_name))}</b>\n"
        f"📞 Telefon: {escape(str(u.get('phone') or 'Ulanmagan'))}\n"
        f"📦 Buyurtmalar: <b>{u.get('total_orders', 0)} ta</b>\n"
        f"💰 Jami xarajat: <b>{u.get('total_spent', 0):,} so'm</b>\n"
        f"💎 Sodiqlik ballari: <b>{u.get('loyalty_points', 0)} ball</b>"
    )
    if cash_restricted:
        text += "\n⚠️ Naqd to'lov: <b>Cheklangan</b> (avvalgi naqd buyurtma bekor qilingan, Click/Payme mavjud)"
    await message.answer(text, parse_mode="HTML", reply_markup=order_keyboard())


@router.message(Command("points"))
async def cmd_points(message: Message):
    u = await db.get_user(message.from_user.id)
    pts = u.get("loyalty_points", 0) if u else 0
    await message.answer(
        f"💎 Sizning balansingiz: <b>{pts} ball</b> ({pts * config.LOYALTY_POINTS_VALUE:,} so'm qiymatida).",
        parse_mode="HTML",
    )


@router.message(Command("orders"))
async def cmd_orders(message: Message):
    orders = await db.get_user_orders(message.from_user.id, limit=5)
    if not orders:
        await message.answer("Sizda hali buyurtmalar yo'q.", reply_markup=order_keyboard())
        return
    status_map = {
        "new": "🆕 Yangi",
        "confirmed": "✅ Tasdiqlandi",
        "cooking": "👨‍🍳 Tayyorlanmoqda",
        "delivering": "🛵 Yo'lda",
        "delivered": "✅ Yetkazildi",
        "cancelled": "❌ Bekor qilindi",
    }
    lines = []
    for o in orders:
        st = status_map.get(o.get("status", ""), o.get("status", ""))
        lines.append(f"• <code>#{escape(str(o['id']))}</code> — {o.get('total', 0):,} so'm ({escape(st)})")
    await message.answer(
        "📦 <b>Oxirgi buyurtmalaringiz:</b>\n\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=order_keyboard(),
    )


@router.message(Command("language"))
async def cmd_language(message: Message):
    await message.answer("Tilni tanlang / Выберите язык / Choose language:", reply_markup=get_language_keyboard())


@router.callback_query(F.data.startswith("lang_"))
async def handle_language_change(call: CallbackQuery):
    lang = call.data.replace("lang_", "", 1)
    if lang not in ("uz", "ru", "en"):
        await call.answer()
        return
    await db.update_user_language(call.from_user.id, lang)
    set_cached_lang(call.from_user.id, lang)
    confirm_msgs = {
        "uz": "✅ Til o'zbekchaga o'zgartirildi.",
        "ru": "✅ Язык изменён на русский.",
        "en": "✅ Language switched to English.",
    }
    await call.answer()
    await call.message.edit_text(confirm_msgs[lang])


@router.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"🆔 Sizning Telegram ID: <code>{message.from_user.id}</code>", parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "/start - Boshlash\n"
        "/profile - Profil\n"
        "/orders - Buyurtmalar\n"
        "/points - Ballar\n"
        "/language - Tilni o'zgartirish\n"
        "/phone - Telefon raqamini tasdiqlash\n"
        "/myid - Telegram ID ni ko'rish"
    )
    await message.answer(text)

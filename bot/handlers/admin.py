"""Admin panel (user stats, broadcast) and the user <-> operator support chat."""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import timedelta

import aiohttp
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    Chat,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.config import Config
from bot.db import Database
from bot.excel_export import build_users_excel
from bot.i18n import DEFAULT_LANG, normalize_lang, t
from bot.middlewares import forget_subscription
from bot.keyboards import (
    BTN_SUPPORT_END,
    MAIN_MENU_BUTTONS,
    admin_panel_keyboard,
    main_menu_keyboard,
    support_chat_keyboard,
)
from bot.states import AdminForm, SupportForm
from bot.transcription import _get_http_session
from bot.user_log import LOG_CHANNEL_KEY, format_user_list, get_log_channel
from bot.utils import local_now

logger = logging.getLogger(__name__)
router = Router()

# Messages that are part of a conversation (not menu buttons or commands)
_CONTENT = ~F.text.in_(MAIN_MENU_BUTTONS) & ~F.text.startswith("/")

# Keep running broadcast tasks referenced so they are not garbage-collected
_background: set[asyncio.Task] = set()


def _user_label(full_name: str, username: str, user_id: int) -> str:
    name = html.escape(full_name or "Ismsiz")
    uname = f" (@{html.escape(username)})" if username else ""
    return f"<b>{name}</b>{uname}\n🆔 <code>{user_id}</code>"


def _reply_button(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✍️ Javob yozish", callback_data=f"sup_reply:{user_id}")]]
    )


def _user_reply_button(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("btn_operator_reply", lang), callback_data="support:continue")]]
    )


# ===================== ADMIN PANEL =====================


async def _subscription_line(bot: Bot, config: Config) -> str:
    """Is the mandatory subscription really enforced on this server? Shown in /admin."""
    if not config.required_channel:
        return "🔒 Majburiy obuna: ❌ <b>o'chirilgan</b> (serverda REQUIRED_CHANNEL bo'sh yoki none)"
    channel = html.escape(config.required_channel)
    try:
        me = await bot.get_chat_member(chat_id=config.required_channel, user_id=bot.id)
        is_admin = me.status in ("administrator", "creator")
    except Exception as exc:
        logger.warning("Obuna kanalini tekshirib bo'lmadi: %s", exc)
        is_admin = False
    if not is_admin:
        return (
            f"🔒 Majburiy obuna: ⚠️ {channel} — bot kanalda <b>admin emas</b>, "
            "obunani tekshira olmaydi (hamma «obuna bo'lmagan» deb to'xtatiladi)"
        )
    return f"🔒 Majburiy obuna: ✅ yoqilgan — {channel} (hamma uchun, adminlar ham)"


async def _gemini_line(config: Config) -> str:
    """Ask Google whether the key really works (keys look like "AIza…" or the newer "AQ.…")."""
    if not config.gemini_api_key:
        return "🎙 Gemini (ovoz va rasm): ❌ kalit yo'q — ovozdagi summalar yo'qolishi mumkin, rasm o'qilmaydi"
    try:
        session = await _get_http_session()
        async with session.get(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
            headers={"x-goog-api-key": config.gemini_api_key},
            timeout=aiohttp.ClientTimeout(total=8),
        ) as resp:
            status = resp.status
    except Exception as exc:
        return f"🎙 Gemini (ovoz va rasm): ⚠️ tekshirib bo'lmadi ({html.escape(type(exc).__name__)})"
    if status == 200:
        return "🎙 Gemini (ovoz va rasm): ✅ kalit ishlayapti"
    return (
        f"🎙 Gemini (ovoz va rasm): ❌ kalit ishlamayapti (HTTP {status}) — "
        "aistudio.google.com/apikey dan yangi kalit olib, GEMINI_API_KEY ga qo'ying"
    )


async def _stats_text(db: Database, config: Config, bot: Bot | None = None) -> str:
    today = local_now(config.tz).date()
    s = await db.get_user_stats(today.isoformat(), (today - timedelta(days=6)).isoformat())
    registered = await db.count_registered_users()
    channel = await get_log_channel(db, config)
    channel_line = (
        f"📡 Userlar kanali: ✅ ulangan (<code>{channel}</code>)"
        if channel is not None
        else "📡 Userlar kanali: ❌ ulanmagan — botni kanalga admin qiling va kanalga /ulash deb yozing"
    )
    sub_line = await _subscription_line(bot, config) if bot is not None else ""
    gemini_line = await _gemini_line(config)
    sub_line = f"{sub_line}\n{gemini_line}" if sub_line else gemini_line
    return (
        "🛠 <b>Admin panel</b>\n\n"
        f"👥 Jami foydalanuvchilar: <b>{s['total']}</b>\n"
        f"📞 Ro'yxatdan o'tgan (ism + telefon): <b>{registered}</b>\n"
        f"🆕 Bugun qo'shilgan: <b>{s['new_today']}</b>\n"
        f"📅 Oxirgi 7 kunda qo'shilgan: <b>{s['new_week']}</b>\n"
        f"🔥 Oxirgi 7 kunda faol: <b>{s['active_week']}</b>\n\n"
        f"🧾 Jami kirim-chiqim yozuvlari: <b>{s['transactions']}</b>\n"
        f"📝 Jami rejalar: <b>{s['plans']}</b>\n\n"
        f"{channel_line}"
        + (f"\n{sub_line}" if sub_line else "")
    )


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, state: FSMContext, bot: Bot, db: Database, config: Config, lang: str
) -> None:
    if not config.is_admin(message.from_user.id):
        await message.answer(t("admin_only", lang))
        return
    await state.clear()
    await message.answer(await _stats_text(db, config, bot), reply_markup=admin_panel_keyboard())


@router.callback_query(F.data == "adm:stats")
async def cb_admin_stats(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    if callback.message:
        try:
            await callback.message.edit_text(await _stats_text(db, config, bot), reply_markup=admin_panel_keyboard())
        except TelegramBadRequest:
            pass  # "message is not modified"
    await callback.answer("Yangilandi")


async def _send_users_excel(bot: Bot, chat_id: int, db: Database, config: Config) -> None:
    now = local_now(config.tz)
    users = await db.get_users_for_export()
    data = await asyncio.to_thread(build_users_excel, users, now.strftime("%Y-%m-%d %H:%M"))
    registered = sum(1 for u in users if u.phone)
    await bot.send_document(
        chat_id,
        BufferedInputFile(data.getvalue(), filename=f"foydalanuvchilar_{now.strftime('%Y%m%d_%H%M')}.xlsx"),
        caption=f"📥 <b>Foydalanuvchilar ro'yxati</b>\nJami: <b>{len(users)}</b>, ro'yxatdan o'tgan: <b>{registered}</b>",
    )


@router.message(Command("users", "excel_users"))
async def cmd_users_excel(message: Message, bot: Bot, db: Database, config: Config, lang: str) -> None:
    if not config.is_admin(message.from_user.id):
        await message.answer(t("admin_only", lang))
        return
    await _send_users_excel(bot, message.chat.id, db, config)


@router.callback_query(F.data == "adm:users_xlsx")
async def cb_admin_users_excel(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    await callback.answer("Tayyorlanmoqda...")
    chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    await _send_users_excel(bot, chat_id, db, config)


@router.callback_query(F.data == "adm:bc")
async def cb_admin_broadcast(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    await state.set_state(AdminForm.waiting_broadcast)
    if callback.message:
        await callback.message.answer(
            "📢 <b>Hammaga yuboriladigan xabarni yuboring.</b>\n"
            "Matn, rasm, video, ovozli xabar — istalgan turdagi bo'lishi mumkin.\n\n"
            "Bekor qilish uchun /cancel"
        )
    await callback.answer()


@router.message(AdminForm.waiting_broadcast, _CONTENT)
async def receive_broadcast(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return
    total = await db.get_user_count()
    await state.set_state(AdminForm.confirm_broadcast)
    await state.update_data(bc_chat=message.chat.id, bc_msg=message.message_id)
    await message.answer(
        f"Yuqoridagi xabar <b>{total}</b> ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Ha, yuborish", callback_data="adm:bc_go")],
                [InlineKeyboardButton(text="🚀 «Boshlash» tugmasi bilan yuborish", callback_data="adm:bc_go_start")],
                [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="flow:cancel")],
            ]
        ),
    )


def start_button(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    """Under an update announcement: works like /start (channel check, registration, menu)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("btn_start_bot", lang), callback_data="start:go")]]
    )


async def _run_broadcast(
    bot: Bot, db: Database, admin_id: int, from_chat: int, msg_id: int, with_start: bool = False
) -> None:
    user_ids = await db.get_all_user_ids()
    sent = blocked = failed = 0
    for uid in user_ids:
        # The button speaks the user's own language
        markup = start_button(normalize_lang(await db.get_user_lang(uid))) if with_start else None
        for _attempt in range(2):
            try:
                await bot.copy_message(chat_id=uid, from_chat_id=from_chat, message_id=msg_id, reply_markup=markup)
                sent += 1
                break
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
                continue
            except TelegramForbiddenError:
                blocked += 1
                break
            except Exception as exc:
                logger.warning("Broadcast %s ga yuborilmadi: %s", uid, exc)
                failed += 1
                break
        else:  # flood limit hit on every attempt
            failed += 1
        await asyncio.sleep(0.05)  # ~20 messages per second, under Telegram's limit
    await bot.send_message(
        admin_id,
        "📢 <b>Xabar yuborish yakunlandi</b>\n\n"
        f"✅ Yetkazildi: <b>{sent}</b>\n"
        f"🚫 Botni bloklagan: <b>{blocked}</b>\n"
        f"⚠️ Xato: <b>{failed}</b>",
    )


@router.callback_query(AdminForm.confirm_broadcast, F.data.in_({"adm:bc_go", "adm:bc_go_start"}))
async def cb_broadcast_go(
    callback: CallbackQuery, state: FSMContext, bot: Bot, db: Database, config: Config
) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    data = await state.get_data()
    await state.clear()
    task = asyncio.create_task(
        _run_broadcast(
            bot, db, callback.from_user.id, data["bc_chat"], data["bc_msg"],
            with_start=callback.data == "adm:bc_go_start",
        )
    )
    _background.add(task)
    task.add_done_callback(_background.discard)
    if callback.message:
        await callback.message.edit_text("⏳ Xabar yuborilmoqda... Tugagach hisobot keladi.")
    await callback.answer()


# ===================== New-user log channel =====================


def _is_subscription_channel(chat: Chat, config: Config) -> bool:
    """The public channel users must join: the bot is admin there only to check subscriptions."""
    required = (config.required_channel or "").strip()
    if not required:
        return False
    if required.lstrip("-").isdigit():
        return str(chat.id) == required
    return (chat.username or "").lower() == required.lstrip("@").lower()


async def _tell_admins(bot: Bot, config: Config, text: str) -> None:
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass


_SUBSCRIPTION_CHANNEL_NOTE = (
    "✅ «{title}» — majburiy obuna kanali. Bot bu yerda faqat obunani tekshiradi, "
    "foydalanuvchi ma'lumotlari bu kanalga <b>yozilmaydi</b> (userlar kanali o'zgarmadi)."
)


@router.my_chat_member(F.chat.type == "channel")
async def bot_added_to_channel(event: ChatMemberUpdated, bot: Bot, db: Database, config: Config) -> None:
    """Admin adds the bot to a channel as administrator -> it becomes the user-log channel."""
    status = event.new_chat_member.status
    if status not in ("administrator", "creator"):
        return
    if not config.is_admin(event.from_user.id):
        logger.warning("Admin bo'lmagan %s botni %s kanaliga qo'shdi, e'tiborsiz", event.from_user.id, event.chat.id)
        return
    if _is_subscription_channel(event.chat, config):
        # Never post names and phone numbers to the public channel people subscribe to
        await _tell_admins(bot, config, _SUBSCRIPTION_CHANNEL_NOTE.format(title=html.escape(event.chat.title or "kanal")))
        return
    await db.set_setting(LOG_CHANNEL_KEY, str(event.chat.id))
    title = html.escape(event.chat.title or "kanal")
    try:
        await bot.send_message(
            event.chat.id,
            "✅ <b>Kanal ulandi!</b>\nBotga yangi kirgan har bir foydalanuvchi shu yerga ma'lumotlari bilan yoziladi.",
        )
    except Exception as exc:
        logger.warning("Kanalga yozib bo'lmadi: %s", exc)
    await bot.send_message(
        event.from_user.id,
        f"✅ «{title}» kanali ulandi (ID: <code>{event.chat.id}</code>).\n"
        "Yangi foydalanuvchilar endi shu kanalga yoziladi. Eski userlar ro'yxatini /admin → "
        "«📋 Ro'yxatni kanalga yuborish» orqali yuborishingiz mumkin.",
    )


@router.chat_member(F.chat.type == "channel")
async def subscription_channel_member_changed(event: ChatMemberUpdated, config: Config) -> None:
    """Someone left the mandatory channel: stop trusting the cached "subscribed" at once."""
    if _is_subscription_channel(event.chat, config) and event.new_chat_member.status in ("left", "kicked"):
        forget_subscription(event.new_chat_member.user.id)


async def _channel_has_our_admin(bot: Bot, chat_id: int, config: Config) -> bool:
    try:
        admins = await bot.get_chat_administrators(chat_id)
    except Exception as exc:
        logger.warning("Kanal adminlarini olib bo'lmadi: %s", exc)
        return False
    return any(config.is_admin(a.user.id) for a in admins)


@router.channel_post(F.text.regexp(r"^/ulash(@\w+)?\s*$"))
async def channel_connect_command(message: Message, bot: Bot, db: Database, config: Config) -> None:
    """Fallback: write /ulash in the channel. Works even if the bot was added while it was offline."""
    if not await _channel_has_our_admin(bot, message.chat.id, config):
        await message.answer("⛔️ Bu kanal adminlari orasida bot egasi yo'q, ulanmadi.")
        return
    if _is_subscription_channel(message.chat, config):
        try:
            await message.delete()
        except Exception:
            pass
        await _tell_admins(bot, config, _SUBSCRIPTION_CHANNEL_NOTE.format(title=html.escape(message.chat.title or "kanal")))
        return
    await db.set_setting(LOG_CHANNEL_KEY, str(message.chat.id))
    try:
        await message.delete()  # keep the channel clean
    except Exception:
        pass
    await message.answer(
        "✅ <b>Kanal ulandi!</b>\nBotga yangi kirgan har bir foydalanuvchi shu yerga ma'lumotlari bilan yoziladi."
    )
    for admin_id in config.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"✅ «{html.escape(message.chat.title or 'kanal')}» kanali ulandi "
                f"(ID: <code>{message.chat.id}</code>).\n"
                "Eski userlar uchun: /admin → «📋 Ro'yxatni kanalga yuborish».",
            )
        except Exception:
            pass


@router.callback_query(F.data == "adm:list")
async def cb_admin_user_list(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    channel_id = await get_log_channel(db, config)
    target = channel_id if channel_id is not None else callback.from_user.id
    try:
        for chunk in format_user_list(await db.get_all_users()):
            await bot.send_message(target, chunk)
    except Exception as exc:
        await callback.answer(f"Yuborib bo'lmadi: {exc}"[:190], show_alert=True)
        return
    if channel_id is None:
        await callback.answer("Kanal ulanmagan, ro'yxat sizga yuborildi", show_alert=True)
    else:
        await callback.answer("Ro'yxat kanalga yuborildi ✅", show_alert=True)


# ===================== SUPPORT (user -> operator) =====================


async def _notify_admins(bot: Bot, config: Config, text: str, user_id: int) -> int:
    admin_ids = list(config.admin_ids)
    markup = _reply_button(user_id)
    results = await asyncio.gather(
        *(bot.send_message(admin_id, text, reply_markup=markup) for admin_id in admin_ids),
        return_exceptions=True,
    )
    delivered = 0
    for admin_id, res in zip(admin_ids, results):
        if isinstance(res, Exception):
            logger.warning("Adminga (%s) xabar yetmadi: %s", admin_id, res)
        else:
            delivered += 1
    return delivered


@router.callback_query(F.data.in_({"support:start", "support:continue"}))
async def cb_support_start(
    callback: CallbackQuery, state: FSMContext, bot: Bot, config: Config, lang: str
) -> None:
    await callback.answer()
    if not callback.message:
        return
    if not config.admin_ids:
        await callback.message.answer(t("no_operator", lang))
        return
    await state.set_state(SupportForm.chatting)
    await callback.message.answer(
        t("support_intro", lang, end_btn=t("btn_support_end", lang)),
        reply_markup=support_chat_keyboard(lang),
    )
    if callback.data == "support:start":
        u = callback.from_user
        await _notify_admins(
            bot,
            config,
            "🔔 <b>Yangi murojaat!</b>\n" + _user_label(u.full_name, u.username or "", u.id)
            + "\n\nOperator bilan bog'lanmoqchi.",
            u.id,
        )


@router.message(SupportForm.chatting, _CONTENT)
async def support_user_message(message: Message, bot: Bot, config: Config, lang: str) -> None:
    u = message.from_user
    header = "💬 <b>Murojaat</b>\n" + _user_label(u.full_name, u.username or "", u.id)
    markup = _reply_button(u.id)

    async def _forward(admin_id: int) -> None:
        if message.text:
            await bot.send_message(
                admin_id,
                f"{header}\n\n{html.escape(message.text)}",
                reply_markup=markup,
            )
        else:
            await bot.send_message(admin_id, header)
            await bot.copy_message(
                chat_id=admin_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                reply_markup=markup,
            )

    admin_ids = list(config.admin_ids)
    results = await asyncio.gather(*(_forward(aid) for aid in admin_ids), return_exceptions=True)
    delivered = 0
    for admin_id, res in zip(admin_ids, results):
        if isinstance(res, Exception):
            logger.warning("Murojaat adminga (%s) yetmadi: %s", admin_id, res)
        else:
            delivered += 1
    if delivered:
        await message.answer(t("support_sent", lang))
    else:
        await message.answer(t("support_failed", lang))


@router.message(F.text.in_(BTN_SUPPORT_END))
async def support_end(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("support_ended", lang), reply_markup=main_menu_keyboard(lang))


# ===================== Operator reply (admin -> user) =====================


@router.callback_query(F.data.startswith("sup_reply:"))
async def cb_admin_reply(callback: CallbackQuery, state: FSMContext, db: Database, config: Config) -> None:
    if not config.is_admin(callback.from_user.id):
        await callback.answer("Faqat admin uchun", show_alert=True)
        return
    user_id = int(callback.data.split(":", 1)[1])
    await state.set_state(AdminForm.replying)
    await state.update_data(reply_to=user_id)
    brief = await db.get_user_brief(user_id)
    label = _user_label(brief[0], brief[1], user_id) if brief else f"🆔 <code>{user_id}</code>"
    if callback.message:
        await callback.message.answer(
            f"✍️ Javobingizni yozing, u foydalanuvchiga yuboriladi:\n{label}\n\nBekor qilish: /cancel"
        )
    await callback.answer()


def _replied_user_id(message: Message) -> int | None:
    """User id from the '✍️ Javob yozish' button of the message the admin replied to."""
    reply = message.reply_to_message
    markup = reply.reply_markup if reply else None
    if not markup:
        return None
    for row in markup.inline_keyboard:
        for btn in row:
            if btn.callback_data and btn.callback_data.startswith("sup_reply:"):
                return int(btn.callback_data.split(":", 1)[1])
    return None


async def _send_operator_answer(message: Message, bot: Bot, db: Database, user_id: int) -> None:
    # Header and button go to the user, so they use the user's language (not the admin's)
    try:
        user_lang = normalize_lang(await db.get_user_lang(user_id))
    except Exception:
        user_lang = DEFAULT_LANG
    try:
        await bot.send_message(user_id, t("operator_answer", user_lang))
        await bot.copy_message(
            chat_id=user_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
            reply_markup=_user_reply_button(user_lang),
        )
        await message.answer("✅ Javob foydalanuvchiga yuborildi.")
    except TelegramForbiddenError:
        await message.answer("🚫 Foydalanuvchi botni bloklagan, javob yetmadi.")
    except Exception as exc:
        await message.answer(f"⚠️ Yuborib bo'lmadi: {html.escape(str(exc))}")


@router.message(AdminForm.replying, _CONTENT)
async def admin_reply_message(
    message: Message, state: FSMContext, bot: Bot, db: Database, config: Config
) -> None:
    if not config.is_admin(message.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    await state.clear()
    await _send_operator_answer(message, bot, db, int(data["reply_to"]))


async def _is_admin_reply(message: Message, config: Config) -> bool | dict[str, int]:
    if not message.from_user or not config.is_admin(message.from_user.id):
        return False
    user_id = _replied_user_id(message)
    return {"reply_user_id": user_id} if user_id is not None else False


@router.message(F.reply_to_message, _CONTENT, _is_admin_reply)
async def admin_direct_reply(message: Message, bot: Bot, db: Database, reply_user_id: int) -> None:
    """Admin can also just use Telegram's 'Reply' on a user's message."""
    await _send_operator_answer(message, bot, db, reply_user_id)

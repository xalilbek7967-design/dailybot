"""Post every new bot user (name, @username, ID) to the owner's Telegram channel."""
from __future__ import annotations

import html
import logging

from aiogram import Bot
from aiogram.types import User

from bot.config import Config
from bot.db import Database

logger = logging.getLogger(__name__)

LOG_CHANNEL_KEY = "log_channel_id"


async def get_log_channel(db: Database, config: Config) -> int | None:
    if config.log_channel_id is not None:
        return config.log_channel_id
    value = await db.get_setting(LOG_CHANNEL_KEY)
    return int(value) if value and value.lstrip("-").isdigit() else None


def format_new_user(user: User, number: int, joined_at: str) -> str:
    uname = f"@{html.escape(user.username)}" if user.username else "—"
    premium = "ha" if user.is_premium else "yo'q"
    lines = [
        f"🆕 <b>Yangi foydalanuvchi #{number}</b>",
        "",
        f"👤 Ism: <b>{html.escape(user.full_name or 'Ismsiz')}</b>",
        f"🔗 Username: {uname}",
        f"🆔 ID: <code>{user.id}</code>",
        f"🌐 Til: {html.escape(user.language_code or '—')}",
        f"⭐️ Premium: {premium}",
        f"📅 Qo'shildi: {html.escape(joined_at)}",
        f'📩 <a href="tg://user?id={user.id}">Profilni ochish</a>',
    ]
    return "\n".join(lines)


async def announce_new_user(bot: Bot, db: Database, config: Config, user: User, joined_at: str) -> None:
    channel_id = await get_log_channel(db, config)
    if channel_id is None:
        return
    try:
        total = (await db.get_user_stats(joined_at[:10], joined_at[:10]))["total"]
        await bot.send_message(channel_id, format_new_user(user, total, joined_at))
    except Exception as exc:  # channel deleted / bot removed: never break the user's message
        logger.warning("Kanalga (%s) yangi user haqida yozib bo'lmadi: %s", channel_id, exc)


def format_registered_user(
    user: User, number: int, reg_name: str, phone: str, lang: str, registered_at: str
) -> str:
    uname = f"@{html.escape(user.username)}" if user.username else "—"
    lines = [
        f"✅ <b>Ro'yxatdan o'tdi #{number}</b>",
        "",
        f"👤 Ism familiya: <b>{html.escape(reg_name or 'Ismsiz')}</b>",
        f"📞 Telefon: <code>{html.escape(phone)}</code>",
        f"🆔 ID: <code>{user.id}</code>",
        f"🔗 Username: {uname}",
        f"🏷 Telegram ismi: {html.escape(user.full_name or '—')}",
        f"🌐 Bot tili: {html.escape(lang)}",
        f"📅 Sana: {html.escape(registered_at)}",
        f'📩 <a href="tg://user?id={user.id}">Profilni ochish</a>',
    ]
    return "\n".join(lines)


async def announce_registration(
    bot: Bot, db: Database, config: Config, user: User, reg_name: str, phone: str, lang: str, registered_at: str
) -> None:
    """Send the new registration to the users channel (or straight to the admins if none is set)."""
    try:
        number = await db.count_registered_users()
        text = format_registered_user(user, number, reg_name, phone, lang, registered_at)
        channel_id = await get_log_channel(db, config)
        targets = [channel_id] if channel_id is not None else sorted(config.admin_ids)
        for chat_id in targets:
            try:
                await bot.send_message(chat_id, text)
            except Exception as exc:  # channel deleted / admin blocked the bot
                logger.warning("Ro'yxatdan o'tgan user haqida (%s) yozib bo'lmadi: %s", chat_id, exc)
    except Exception as exc:  # never break the user's registration because of the log
        logger.warning("Ro'yxatdan o'tish xabarini tayyorlab bo'lmadi: %s", exc)


def format_user_list(users: list[tuple[int, str, str, str]]) -> list[str]:
    """Numbered list split into Telegram-sized messages (<4096 chars)."""
    chunks: list[str] = []
    current = f"📋 <b>Foydalanuvchilar ro'yxati</b> (jami {len(users)})\n"
    for n, (uid, name, username, created) in enumerate(users, 1):
        uname = f" @{html.escape(username)}" if username else ""
        line = f"\n{n}. {html.escape(name or 'Ismsiz')}{uname} — <code>{uid}</code> — {html.escape(created[:10])}"
        if len(current) + len(line) > 3900:
            chunks.append(current)
            current = ""
        current += line
    chunks.append(current)
    return chunks

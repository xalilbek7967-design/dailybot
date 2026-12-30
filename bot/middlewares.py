from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject, User

from bot.config import Config
from bot.db import Database
from bot.i18n import DEFAULT_LANG, normalize_lang, t
from bot.user_log import announce_new_user
from bot.utils import delayed_loading_message, local_now

logger = logging.getLogger(__name__)


def _describe_event(event: TelegramObject) -> str:
    if isinstance(event, Message):
        if event.voice:
            return "msg:voice"
        if event.audio:
            return "msg:audio"
        if event.text:
            first = event.text.split()[0][:20]
            return f"msg:cmd({first})" if first.startswith("/") else "msg:text"
        return f"msg:{event.content_type}"
    if isinstance(event, CallbackQuery):
        prefix = (event.data or "").split(":", 1)[0][:20]
        return f"cb:{prefix}"
    return type(event).__name__


class TimingMiddleware(BaseMiddleware):
    """Measure end-to-end handler latency; always logs slow updates, full logs when LOG_TIMING=1."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        config: Config | None = data.get("config")
        log_all = bool(config and config.log_timing)
        slow_ms = config.slow_log_ms if config else 500
        bot = data.get("bot")
        t0 = time.perf_counter()
        try:
            # Voice/audio handlers show their own specific loading indicator;
            # show a generic loading status for any other slow message (> 0.8s).
            if (
                bot is not None
                and isinstance(event, Message)
                and not event.voice
                and not event.audio
            ):
                lang = None
                db: Database | None = data.get("db")
                if db is not None and event.from_user is not None:
                    try:
                        lang = await db.get_user_lang(event.from_user.id)  # cached after first read
                    except Exception:
                        lang = None
                async with delayed_loading_message(
                    bot,
                    event.chat.id,
                    text=t("loading", normalize_lang(lang)),
                    delay_s=0.8,
                    action="typing",
                ):
                    return await handler(event, data)


async def check_user_subscribed(bot: Any, user_id: int, channel: str) -> bool:
    if not channel:
        return True
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in ("creator", "administrator", "member", "restricted")
    except Exception as exc:
        logger.warning("Kanal obunasi tekshirishda xatolik (%s, user %s): %s", channel, user_id, exc)
        return False


class SubscriptionMiddleware(BaseMiddleware):
    """Enforce mandatory channel subscription before allowing bot usage."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        config: Config | None = data.get("config")
        bot = data.get("bot")
        user: User | None = data.get("event_from_user")
        lang: str = data.get("lang", DEFAULT_LANG)

        if not config or not config.required_channel or not bot or not user or user.is_bot:
            return await handler(event, data)

        # Admins always bypass subscription check
        if config.is_admin(user.id):
            return await handler(event, data)

        # Allow sub:check callback to be processed by handler
        if isinstance(event, CallbackQuery) and event.data == "sub:check":
            return await handler(event, data)

        is_sub = await check_user_subscribed(bot, user.id, config.required_channel)
        if is_sub:
            return await handler(event, data)

        from bot.keyboards import sub_required_keyboard

        if isinstance(event, CallbackQuery):
            await event.answer(t("sub_not_yet_alert", lang), show_alert=True)
            if event.message:
                try:
                    await event.message.answer(
                        t("sub_required_prompt", lang),
                        reply_markup=sub_required_keyboard(config.required_channel_url, lang),
                    )
                except Exception:
                    pass
            return None

        if isinstance(event, Message):
            await event.answer(
                t("sub_required_prompt", lang),
                reply_markup=sub_required_keyboard(config.required_channel_url, lang),
            )
            return None

        return await handler(event, data)
            return await handler(event, data)


async def check_user_subscribed(bot: Any, user_id: int, channel: str) -> bool:
    if not channel:
        return True
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in ("creator", "administrator", "member", "restricted")
    except Exception as exc:
        logger.warning("Kanal obunasi tekshirishda xatolik (%s, user %s): %s", channel, user_id, exc)
        return False


class SubscriptionMiddleware(BaseMiddleware):
    """Enforce mandatory channel subscription before allowing bot usage."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        config: Config | None = data.get("config")
        bot = data.get("bot")
        user: User | None = data.get("event_from_user")
        lang: str = data.get("lang", DEFAULT_LANG)

        if not config or not config.required_channel or not bot or not user or user.is_bot:
            return await handler(event, data)

        # Admins always bypass subscription check
        if config.is_admin(user.id):
            return await handler(event, data)

        # Allow sub:check callback to be processed by handler
        if isinstance(event, CallbackQuery) and event.data == "sub:check":
            return await handler(event, data)

        is_sub = await check_user_subscribed(bot, user.id, config.required_channel)
        if is_sub:
            return await handler(event, data)

        from bot.keyboards import sub_required_keyboard

        if isinstance(event, CallbackQuery):
            await event.answer(t("sub_not_yet_alert", lang), show_alert=True)
            if event.message:
                try:
                    await event.message.answer(
                        t("sub_required_prompt", lang),
                        reply_markup=sub_required_keyboard(config.required_channel_url, lang),
                    )
                except Exception:
                    pass
            return None

        if isinstance(event, Message):
            await event.answer(
                t("sub_required_prompt", lang),
                reply_markup=sub_required_keyboard(config.required_channel_url, lang),
            )
            return None

        return await handler(event, data)
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if log_all or elapsed_ms >= slow_ms:
                user: User | None = data.get("event_from_user")
                uid = user.id if user else "-"
                desc = _describe_event(event)
                if elapsed_ms >= slow_ms:
                    logger.warning("SLOW %s user=%s took=%.0fms", desc, uid, elapsed_ms)
                else:
                    logger.info("TIMING %s user=%s took=%.0fms", desc, uid, elapsed_ms)


class LanguageMiddleware(BaseMiddleware):
    """Put the user's chosen language into handler data as `lang` (Uzbek Latin if not chosen yet)."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        db: Database | None = data.get("db")
        lang: str | None = None
        if user and db:
            try:
                lang = await db.get_user_lang(user.id)
            except Exception as exc:
                logger.warning("Foydalanuvchi tilini o'qib bo'lmadi: %s", exc)
        data["lang"] = normalize_lang(lang)
        return await handler(event, data)


async def check_user_subscribed(bot: Any, user_id: int, channel: str) -> bool:
    if not channel:
        return True
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in ("creator", "administrator", "member", "restricted")
    except Exception as exc:
        logger.warning("Kanal obunasi tekshirishda xatolik (%s, user %s): %s", channel, user_id, exc)
        return False


class SubscriptionMiddleware(BaseMiddleware):
    """Enforce mandatory channel subscription before allowing bot usage."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        config: Config | None = data.get("config")
        bot = data.get("bot")
        user: User | None = data.get("event_from_user")
        lang: str = data.get("lang", DEFAULT_LANG)

        if not config or not config.required_channel or not bot or not user or user.is_bot:
            return await handler(event, data)

        # Admins always bypass subscription check
        if config.is_admin(user.id):
            return await handler(event, data)

        # Allow sub:check callback to be processed by handler
        if isinstance(event, CallbackQuery) and event.data == "sub:check":
            return await handler(event, data)

        is_sub = await check_user_subscribed(bot, user.id, config.required_channel)
        if is_sub:
            return await handler(event, data)

        from bot.keyboards import sub_required_keyboard

        if isinstance(event, CallbackQuery):
            await event.answer(t("sub_not_yet_alert", lang), show_alert=True)
            if event.message:
                try:
                    await event.message.answer(
                        t("sub_required_prompt", lang),
                        reply_markup=sub_required_keyboard(config.required_channel_url, lang),
                    )
                except Exception:
                    pass
            return None

        if isinstance(event, Message):
            await event.answer(
                t("sub_required_prompt", lang),
                reply_markup=sub_required_keyboard(config.required_channel_url, lang),
            )
            return None

        return await handler(event, data)


class RegisterUserMiddleware(BaseMiddleware):
    """Save every user who writes to the bot, not only those who pressed /start.

    Without this the admin's user count and broadcasts would miss people.
    Each user is written once per process run. Channel notification runs in the
    background so a new user's first response is never delayed.
    """

    def __init__(self) -> None:
        self._seen: set[int] = set()
        self._bg_tasks: set[asyncio.Task] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        db: Database | None = data.get("db")
        config: Config | None = data.get("config")
        if user and not user.is_bot and db and config:
            if user.id in self._seen:
                data["user_ensured"] = True
            else:
                joined_at = local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S")
                try:
                    is_new = await db.ensure_user(
                        user_id=user.id,
                        full_name=user.full_name or "",
                        username=user.username or "",
                        created_at=joined_at,
                    )
                    self._seen.add(user.id)
                    data["user_ensured"] = True
                    bot = data.get("bot")
                    if is_new and bot is not None:
                        task = asyncio.create_task(
                            announce_new_user(bot, db, config, user, joined_at)
                        )
                        self._bg_tasks.add(task)
                        task.add_done_callback(self._bg_tasks.discard)
                except Exception as exc:  # never block the user's message because of this
                    logger.warning("Foydalanuvchini saqlab bo'lmadi: %s", exc)
        return await handler(event, data)


async def check_user_subscribed(bot: Any, user_id: int, channel: str) -> bool:
    if not channel:
        return True
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in ("creator", "administrator", "member", "restricted")
    except Exception as exc:
        logger.warning("Kanal obunasi tekshirishda xatolik (%s, user %s): %s", channel, user_id, exc)
        return False


class SubscriptionMiddleware(BaseMiddleware):
    """Enforce mandatory channel subscription before allowing bot usage."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        config: Config | None = data.get("config")
        bot = data.get("bot")
        user: User | None = data.get("event_from_user")
        lang: str = data.get("lang", DEFAULT_LANG)

        if not config or not config.required_channel or not bot or not user or user.is_bot:
            return await handler(event, data)

        # Admins always bypass subscription check
        if config.is_admin(user.id):
            return await handler(event, data)

        # Allow sub:check callback to be processed by handler
        if isinstance(event, CallbackQuery) and event.data == "sub:check":
            return await handler(event, data)

        is_sub = await check_user_subscribed(bot, user.id, config.required_channel)
        if is_sub:
            return await handler(event, data)

        from bot.keyboards import sub_required_keyboard

        if isinstance(event, CallbackQuery):
            await event.answer(t("sub_not_yet_alert", lang), show_alert=True)
            if event.message:
                try:
                    await event.message.answer(
                        t("sub_required_prompt", lang),
                        reply_markup=sub_required_keyboard(config.required_channel_url, lang),
                    )
                except Exception:
                    pass
            return None

        if isinstance(event, Message):
            await event.answer(
                t("sub_required_prompt", lang),
                reply_markup=sub_required_keyboard(config.required_channel_url, lang),
            )
            return None

        return await handler(event, data)

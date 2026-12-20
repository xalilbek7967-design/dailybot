from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

from bot.config import Config
from bot.db import Database
from bot.user_log import announce_new_user
from bot.utils import local_now

logger = logging.getLogger(__name__)


class RegisterUserMiddleware(BaseMiddleware):
    """Save every user who writes to the bot, not only those who pressed /start.

    Without this the admin's user count and broadcasts would miss people.
    Each user is written once per process run.
    """

    def __init__(self) -> None:
        self._seen: set[int] = set()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        db: Database | None = data.get("db")
        config: Config | None = data.get("config")
        if user and not user.is_bot and db and config and user.id not in self._seen:
            joined_at = local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S")
            try:
                is_new = await db.ensure_user(
                    user_id=user.id,
                    full_name=user.full_name or "",
                    username=user.username or "",
                    created_at=joined_at,
                )
                self._seen.add(user.id)
                bot = data.get("bot")
                if is_new and bot is not None:
                    await announce_new_user(bot, db, config, user, joined_at)
            except Exception as exc:  # never block the user's message because of this
                logger.warning("Foydalanuvchini saqlab bo'lmadi: %s", exc)
        return await handler(event, data)

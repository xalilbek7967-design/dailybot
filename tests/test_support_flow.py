"""Operator chat and admin panel driven through the real dispatcher with a fake bot."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from bot.config import Config, resolve_timezone
from bot.db import Database
from bot.handlers import setup_routers
from bot.middlewares import RegisterUserMiddleware

ADMIN = User(id=500, is_bot=False, first_name="Admin")
USER = User(id=900, is_bot=False, first_name="Jasur", username="jasur_uz")


def _fake_bot() -> MagicMock:
    bot = MagicMock()
    bot.id = 1
    bot.calls = []

    async def fake_call(method, **_):  # message.answer(), callback.answer(), edit_text() ...
        bot.calls.append((type(method).__name__, method.model_dump()))
        return True

    bot.side_effect = fake_call
    bot.send_message = AsyncMock(side_effect=lambda *a, **k: bot.calls.append(("send_message", (a, k))))
    bot.copy_message = AsyncMock(side_effect=lambda *a, **k: bot.calls.append(("copy_message", (a, k))))
    return bot


def _text(n: int, user: User, text: str, reply_to: Message | None = None) -> Update:
    chat = Chat(id=user.id, type="private")
    return Update(
        update_id=n,
        message=Message(message_id=n, date=datetime(2026, 12, 21, 10, 0), chat=chat, from_user=user,
                        text=text, reply_to_message=reply_to),
    )


def _cb(n: int, user: User, data: str) -> Update:
    chat = Chat(id=user.id, type="private")
    msg = Message(message_id=1000 + n, date=datetime(2026, 12, 21, 10, 0), chat=chat, text="x")
    return Update(update_id=n, callback_query=CallbackQuery(id=str(n), from_user=user, chat_instance="c",
                                                           message=msg, data=data))


@pytest.mark.asyncio
async def test_support_chat_and_admin_panel(tmp_path: Path) -> None:
    config = Config(bot_token="1:T", db_path=tmp_path / "s.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None, admin_ids=frozenset({ADMIN.id}))
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    mw = RegisterUserMiddleware()
    dp.message.outer_middleware(mw)
    dp.callback_query.outer_middleware(mw)
    dp.include_router(setup_routers())
    bot = _fake_bot()
    try:
        # A user who never pressed /start is still counted
        await dp.feed_update(bot, _text(1, USER, "salom"))
        assert await db.get_all_user_ids() == [USER.id]

        # User opens operator chat -> admin is notified with a reply button
        await dp.feed_update(bot, _cb(2, USER, "support:start"))
        sent = [c for c in bot.calls if c[0] == "send_message"]
        assert sent and sent[-1][1][0][0] == ADMIN.id and "Yangi murojaat" in sent[-1][1][0][1]

        # User's question goes to the admin, NOT into finance/plans
        await dp.feed_update(bot, _text(3, USER, "50 ming qayerga yozildi?"))
        sent = [c for c in bot.calls if c[0] == "send_message"]
        assert "50 ming qayerga yozildi?" in sent[-1][1][0][1]
        assert (await db.get_balance_summary(USER.id)).total_expense == 0

        # Admin answers via the button -> copied to the user
        await dp.feed_update(bot, _cb(4, ADMIN, f"sup_reply:{USER.id}"))
        await dp.feed_update(bot, _text(5, ADMIN, "Balans bo'limida ko'rasiz"))
        copies = [c for c in bot.calls if c[0] == "copy_message"]
        assert copies[-1][1][1]["chat_id"] == USER.id

        # Admin panel: allowed for admin, refused for a normal user
        await dp.feed_update(bot, _text(6, ADMIN, "/admin"))
        assert "Jami foydalanuvchilar: <b>2</b>" in bot.calls[-1][1]["text"]
        await dp.feed_update(bot, _text(7, USER, "/admin"))
        assert "faqat admin" in bot.calls[-1][1]["text"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_new_users_are_posted_to_channel(tmp_path: Path) -> None:
    from aiogram.types import ChatMemberAdministrator, ChatMemberLeft, ChatMemberUpdated

    config = Config(bot_token="1:T", db_path=tmp_path / "c.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None, admin_ids=frozenset({ADMIN.id}))
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    mw = RegisterUserMiddleware()
    dp.message.outer_middleware(mw)
    dp.include_router(setup_routers())
    bot = _fake_bot()
    channel = Chat(id=-1001234567890, type="channel", title="Bot userlari")
    me = User(id=1, is_bot=True, first_name="Bot")

    def added_by(who: User, n: int) -> Update:
        return Update(update_id=n, my_chat_member=ChatMemberUpdated(
            chat=channel, from_user=who, date=datetime(2026, 12, 21, 10, 0),
            old_chat_member=ChatMemberLeft(user=me),
            # Fill every required permission flag: the list changes between Bot API versions
            new_chat_member=ChatMemberAdministrator(
                user=me,
                **{name: name == "can_post_messages"
                   for name, f in ChatMemberAdministrator.model_fields.items()
                   if f.is_required() and name.startswith(("can_", "is_"))},
            ),
        ))

    try:
        # A stranger adding the bot to their channel must NOT redirect our user data
        await dp.feed_update(bot, added_by(USER, 1))
        assert await db.get_setting("log_channel_id") is None

        await dp.feed_update(bot, added_by(ADMIN, 2))
        assert await db.get_setting("log_channel_id") == str(channel.id)

        bot.calls.clear()
        await dp.feed_update(bot, _text(3, USER, "/start"))
        posts = [c for c in bot.calls if c[0] == "send_message" and c[1][0][0] == channel.id]
        assert len(posts) == 1
        text = posts[0][1][0][1]
        assert "Yangi foydalanuvchi #1" in text and "@jasur_uz" in text and "<code>900</code>" in text

        # Same user again -> no second post
        await dp.feed_update(bot, _text(4, USER, "salom"))
        assert len([c for c in bot.calls if c[0] == "send_message" and c[1][0][0] == channel.id]) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_channel_connect_with_ulash_command(tmp_path: Path) -> None:
    from types import SimpleNamespace

    config = Config(bot_token="1:T", db_path=tmp_path / "u.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None, admin_ids=frozenset({ADMIN.id}),
                    required_channel="@aqrablochin")
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = _fake_bot()
    mine = Chat(id=-100111, type="channel", title="Qaydnoma malumotlari")
    theirs = Chat(id=-100222, type="channel", title="Begona")

    def post(n: int, chat: Chat) -> Update:
        return Update(update_id=n, channel_post=Message(
            message_id=n, date=datetime(2026, 12, 21, 10, 0), chat=chat, sender_chat=chat, text="/ulash"))

    try:
        bot.get_chat_administrators = AsyncMock(return_value=[SimpleNamespace(user=SimpleNamespace(id=12345))])
        await dp.feed_update(bot, post(1, theirs))
        assert await db.get_setting("log_channel_id") is None

        bot.get_chat_administrators = AsyncMock(return_value=[SimpleNamespace(user=SimpleNamespace(id=ADMIN.id))])
        await dp.feed_update(bot, post(2, mine))
        assert await db.get_setting("log_channel_id") == str(mine.id)

        # The public channel users must join is only for the subscription check:
        # connecting it keeps the private users channel
        public = Chat(id=-100333, type="channel", title="aqrab lochin", username="AqrabLochin")
        await dp.feed_update(bot, post(3, public))
        assert await db.get_setting("log_channel_id") == str(mine.id)
        assert any(c[0] == "send_message" and "majburiy obuna kanali" in c[1][0][1] for c in bot.calls)
    finally:
        await db.close()

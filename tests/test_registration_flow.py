"""Registration (name + phone), the single Cancel button, debt reminders and the admin users Excel."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Chat, Contact, Message, Update, User
from openpyxl import load_workbook

from bot.config import Config, resolve_timezone
from bot.db import Database
from bot.handlers import setup_routers
from bot.middlewares import RegisterUserMiddleware
from bot.nlp import DEBT_PLAN_CATEGORY

ADMIN = User(id=500, is_bot=False, first_name="Admin")
USER = User(id=900, is_bot=False, first_name="Jasur", username="jasur_uz")
DATE = datetime(2026, 12, 21, 10, 0)


def _fake_bot() -> MagicMock:
    bot = MagicMock()
    bot.id = 1
    bot.calls = []

    async def fake_call(method, **_):
        bot.calls.append((type(method).__name__, method.model_dump()))
        return MagicMock(message_id=len(bot.calls))

    bot.side_effect = fake_call
    bot.send_message = AsyncMock(side_effect=lambda *a, **k: bot.calls.append(("send_message", (a, k))))
    bot.send_document = AsyncMock(side_effect=lambda *a, **k: bot.calls.append(("send_document", (a, k))))
    return bot


def _msg(n: int, user: User, text: str | None = None, contact: Contact | None = None) -> Update:
    chat = Chat(id=user.id, type="private")
    return Update(update_id=n, message=Message(message_id=n, date=DATE, chat=chat, from_user=user,
                                               text=text, contact=contact))


def _cb(n: int, user: User, data: str) -> Update:
    chat = Chat(id=user.id, type="private")
    msg = Message(message_id=1000 + n, date=DATE, chat=chat, text="x")
    return Update(update_id=n, callback_query=CallbackQuery(id=str(n), from_user=user, chat_instance="c",
                                                           message=msg, data=data))


def _answers(bot: MagicMock) -> list[dict]:
    return [c[1] for c in bot.calls if c[0] in ("SendMessage", "EditMessageText")]


@pytest.mark.asyncio
async def test_registration_undo_debt_reminder_and_users_excel(tmp_path: Path) -> None:
    config = Config(bot_token="1:T", db_path=tmp_path / "r.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None,
                    admin_ids=frozenset({ADMIN.id}), require_registration=True)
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
        # /start -> language -> name is asked (no welcome, no channel post yet)
        await dp.feed_update(bot, _msg(1, USER, "/start"))
        assert "Choose a language" in _answers(bot)[-1]["text"]
        await dp.feed_update(bot, _cb(2, USER, "lang:uz_latn"))
        assert "Ism va familiyangizni" in _answers(bot)[-1]["text"]
        assert not [c for c in bot.calls if c[0] == "send_message"]

        # Using the bot before registering only brings the question back
        await dp.feed_update(bot, _msg(3, USER, "50 ming taksi"))
        assert (await db.get_balance_summary(USER.id)).total_expense == 0

        # One word / a menu button is not a name and surname
        await dp.feed_update(bot, _msg(4, USER, "Jasur"))
        assert "ism va familiyangizni" in _answers(bot)[-1]["text"]
        await dp.feed_update(bot, _msg(5, USER, "jasur  aliyev"))
        phone_ask = _answers(bot)[-1]
        assert "Jasur Aliyev" in phone_ask["text"]
        assert phone_ask["reply_markup"]["keyboard"][0][0]["request_contact"] is True

        # Someone else's contact is refused, the user's own is accepted
        other = Contact(phone_number="998911111111", first_name="X", user_id=777)
        await dp.feed_update(bot, _msg(6, USER, contact=other))
        assert not await db.is_user_registered(USER.id)
        own = Contact(phone_number="998901234567", first_name="Jasur", user_id=USER.id)
        await dp.feed_update(bot, _msg(7, USER, contact=own))
        assert await db.is_user_registered(USER.id)
        assert "Röyxatdan ötdingiz" in _answers(bot)[-2]["text"]

        # No channel connected -> the registration goes to the admin, with the IDs
        posts = [c for c in bot.calls if c[0] == "send_message"]
        assert len(posts) == 1 and posts[0][1][0][0] == ADMIN.id
        post = posts[0][1][0][1]
        assert "Jasur Aliyev" in post and "+998901234567" in post and "<code>900</code>" in post

        # Several entries + a debt with a return day -> one Cancel button and a reminder
        await dp.feed_update(bot, _msg(8, USER, "oylik 5 mln tushdi, Sardorga 500 ming qarz berdim 15-yanvarda qaytaradi"))
        saved = _answers(bot)[-1]
        assert "5 000 000" in saved["text"] and "500 000" in saved["text"] and "eslataman" in saved["text"]
        buttons = saved["reply_markup"]["inline_keyboard"]
        assert len(buttons) == 1 and len(buttons[0]) == 1
        assert buttons[0][0]["callback_data"].startswith("txundo:")
        plans = await db.get_plans(USER.id)
        debt = [p for p in plans if p.category == DEBT_PLAN_CATEGORY]
        assert len(debt) == 1 and debt[0].remind_at.endswith("-01-15 10:00") and "Sardorga" in debt[0].text_content

        # Cancel removes both entries and the debt reminder
        await dp.feed_update(bot, _cb(9, USER, buttons[0][0]["callback_data"]))
        assert "Bekor qilindi" in _answers(bot)[-1]["text"]
        summary = await db.get_balance_summary(USER.id)
        assert summary.total_income == 0 and summary.total_expense == 0
        assert not [p for p in await db.get_plans(USER.id) if p.category == DEBT_PLAN_CATEGORY]

        # Admin downloads every user as Excel (admins skip registration)
        await dp.feed_update(bot, _msg(10, ADMIN, "/users"))
        docs = [c for c in bot.calls if c[0] == "send_document"]
        assert docs and docs[-1][1][0][0] == ADMIN.id
        sheet = load_workbook(BytesIO(docs[-1][1][0][1].data)).active
        rows = [[c.value for c in r] for r in sheet.iter_rows(min_row=2, max_row=3)]
        jasur = next(r for r in rows if r[1] == USER.id)
        assert jasur[2] == "Jasur Aliyev" and jasur[3] == "+998901234567" and jasur[4] == "@jasur_uz"

        # A normal user cannot get it
        await dp.feed_update(bot, _msg(11, USER, "/users"))
        assert len([c for c in bot.calls if c[0] == "send_document"]) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_subscription_is_the_first_step_even_for_members(tmp_path: Path) -> None:
    from types import SimpleNamespace

    config = Config(bot_token="1:T", db_path=tmp_path / "s.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None,
                    admin_ids=frozenset({ADMIN.id}), require_registration=True,
                    required_channel="@aqrablochin")
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = _fake_bot()
    member = User(id=901, is_bot=False, first_name="Aziz")
    status = {"value": "left"}
    bot.get_chat_member = AsyncMock(side_effect=lambda **_: SimpleNamespace(status=status["value"]))
    try:
        # Not in the channel: nothing works before subscribing
        await dp.feed_update(bot, _msg(1, member, "/start"))
        assert "obuna" in _answers(bot)[-1]["text"].lower()
        await dp.feed_update(bot, _msg(2, member, "50 ming taksi"))
        assert (await db.get_balance_summary(member.id)).total_expense == 0

        # Already a member: the first /start still shows the subscription step
        status["value"] = "member"
        await dp.feed_update(bot, _msg(3, member, "/start"))
        assert _answers(bot)[-1]["reply_markup"]["inline_keyboard"][-1][0]["callback_data"] == "sub:check"
        await dp.feed_update(bot, _cb(4, member, "sub:check"))
        assert "Choose a language" in _answers(bot)[-1]["text"]
        await dp.feed_update(bot, _cb(5, member, "lang:uz_latn"))
        assert "Ism va familiyangizni" in _answers(bot)[-1]["text"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_registered_user_who_left_the_channel_is_stopped_everywhere(tmp_path: Path) -> None:
    from types import SimpleNamespace

    config = Config(bot_token="1:T", db_path=tmp_path / "l.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None,
                    admin_ids=frozenset({ADMIN.id}), require_registration=True,
                    required_channel="@aqrablochin")
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = _fake_bot()
    gone = User(id=902, is_bot=False, first_name="Bek")
    await db.set_user_lang(gone.id, "uz_latn", "2027-01-02 10:00:00")
    await db.set_user_registration(gone.id, "Bek Aliyev", "+998901111111", "2027-01-02 10:00:00")
    status = {"value": "left"}
    bot.get_chat_member = AsyncMock(side_effect=lambda **_: SimpleNamespace(status=status["value"]))
    try:
        # /start, an entry, a button, even an admin: the channel comes first
        for n, update in enumerate([_msg(1, gone, "/start"), _msg(2, gone, "50 ming taksi"),
                                    _cb(3, gone, "bal:today"), _msg(4, ADMIN, "/admin")], start=1):
            await dp.feed_update(bot, update)
            markup = [c for c in bot.calls if c[0] == "SendMessage"][-1][1]["reply_markup"]
            assert markup["inline_keyboard"][-1][0]["callback_data"] == "sub:check", n
        assert (await db.get_balance_summary(gone.id)).total_expense == 0

        # Back in the channel: the same entry now goes through
        status["value"] = "member"
        await dp.feed_update(bot, _cb(5, gone, "sub:check"))
        await dp.feed_update(bot, _msg(6, gone, "50 ming taksi"))
        assert (await db.get_balance_summary(gone.id)).total_expense == 50_000
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_update_post_with_start_button(tmp_path: Path) -> None:
    from bot.handlers.admin import _run_broadcast

    config = Config(bot_token="1:T", db_path=tmp_path / "b.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None,
                    admin_ids=frozenset({ADMIN.id}), require_registration=True)
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = _fake_bot()
    bot.copy_message = AsyncMock(side_effect=lambda *a, **k: bot.calls.append(("copy_message", (a, k))))
    reader = User(id=903, is_bot=False, first_name="Vali")
    await db.ensure_user(reader.id, "Vali", "", "2027-01-02 10:00:00")
    await db.set_user_lang(reader.id, "ru", "2027-01-02 10:00:00")
    try:
        await _run_broadcast(bot, db, ADMIN.id, ADMIN.id, 77, with_start=True)
        (copy,) = [c for c in bot.calls if c[0] == "copy_message"]
        button = copy[1][1]["reply_markup"].inline_keyboard[0][0]
        assert (button.text, button.callback_data) == ("🚀 Начать", "start:go")

        # Pressing it continues like /start: this user still has to register
        await dp.feed_update(bot, _cb(1, reader, "start:go"))
        assert "Регистрация" in _answers(bot)[-1]["text"]
    finally:
        await db.close()

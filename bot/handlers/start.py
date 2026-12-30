from __future__ import annotations

import html
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, User

from bot.config import Config
from bot.db import Database
from bot.i18n import SUPPORTED_LANGUAGES, t
from bot.keyboards import (
    BTN_CANCEL,
    BTN_HELP,
    BTN_LANG,
    help_keyboard,
    language_keyboard,
    main_menu_keyboard,
    reset_options_keyboard,
)
from bot.middlewares import check_user_subscribed
from bot.utils import local_now

router = Router()


def _welcome_text(user: User | None, lang: str) -> str:
    name = html.escape(user.first_name) if user and user.first_name else "🙂"
    return t("welcome", lang, name=name)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
    user_ensured: bool = False,
) -> None:
    await state.clear()
    user = message.from_user
    if user and not user_ensured:
        await db.ensure_user(
            user_id=user.id,
            full_name=user.full_name or "",
            username=user.username or "",
            created_at=local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S"),
        )
    # First visit: ask for the language, the welcome comes after it is chosen
    if user is None or await db.get_user_lang(user.id) is None:
        await message.answer(t("choose_lang"), reply_markup=language_keyboard())
        return
    await message.answer(_welcome_text(user, lang), reply_markup=main_menu_keyboard(lang))


@router.callback_query(F.data == "sub:check")
async def cb_check_subscription(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    if not config.required_channel:
        await callback.answer()
        return
    is_sub = await check_user_subscribed(bot, callback.from_user.id, config.required_channel)
    if is_sub:
        await state.clear()
        await callback.answer(t("sub_success_toast", lang))
        if callback.message:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer(
                _welcome_text(callback.from_user, lang),
                reply_markup=main_menu_keyboard(lang),
            )
    else:
        await callback.answer(t("sub_not_yet_alert", lang), show_alert=True)


@router.message(Command("til", "lang", "language", "yazyk"))
@router.message(F.text.in_(BTN_LANG))
async def cmd_language(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t("choose_lang"), reply_markup=language_keyboard())


@router.callback_query(F.data.startswith("lang:"))
async def cb_set_language(callback: CallbackQuery, state: FSMContext, db: Database, config: Config) -> None:
    lang = callback.data.split(":", 1)[1]
    if lang not in SUPPORTED_LANGUAGES:
        await callback.answer()
        return
    await state.clear()
    await db.set_user_lang(
        callback.from_user.id, lang, local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S")
    )
    if callback.message:
        try:
            await callback.message.edit_text(t("lang_changed", lang))
        except TelegramBadRequest:
            pass
        await callback.message.answer(
            _welcome_text(callback.from_user, lang), reply_markup=main_menu_keyboard(lang)
        )
    await callback.answer()


@router.message(Command("help"))
@router.message(F.text.in_(BTN_HELP))
async def cmd_help(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("help_text", lang), reply_markup=help_keyboard(lang))


@router.message(Command("cancel"))
@router.message(F.text.in_(BTN_CANCEL))
async def cmd_cancel(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("cancelled", lang), reply_markup=main_menu_keyboard(lang))


@router.callback_query(F.data == "flow:cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    if callback.message:
        try:
            await callback.message.edit_text(t("cancelled", lang))
        except TelegramBadRequest:
            # Message has no text (media) or is too old to edit: just drop the buttons
            await callback.message.answer(t("cancelled", lang), reply_markup=main_menu_keyboard(lang))
    await callback.answer()


@router.message(Command("reset"))
async def cmd_reset(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("reset_confirm", lang), reply_markup=reset_options_keyboard(lang))


@router.callback_query(F.data == "reset:tx")
async def cb_reset_tx_only(callback: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    tx_count = await db.clear_user_transactions(callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(t("reset_tx_done", lang, tx=tx_count))
    await callback.answer(t("reset_toast", lang))


@router.callback_query(F.data == "reset:done_plans")
async def cb_reset_done_plans(callback: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    plan_count = await db.clear_done_plans(callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(t("clean_done_result", lang, count=plan_count))
    await callback.answer(t("reset_toast", lang))


@router.callback_query(F.data == "reset:confirm")
async def cb_reset_confirm(callback: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    tx_count, plan_count = await db.clear_user_data(callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(t("reset_done", lang, tx=tx_count, plans=plan_count))
    await callback.answer(t("reset_toast", lang))

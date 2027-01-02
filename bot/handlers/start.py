from __future__ import annotations

import html
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, User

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
    phone_request_keyboard,
    reset_options_keyboard,
    sub_required_keyboard,
)
from bot.middlewares import check_user_subscribed
from bot.states import RegistrationForm
from bot.user_log import announce_registration
from bot.utils import local_now, normalize_person_name, normalize_phone

router = Router()

# New users who pressed "Check subscription" and were subscribed (kept for this run only:
# the step matters during the first minutes of onboarding)
_sub_confirmed: set[int] = set()


def _welcome_text(user: User | None, lang: str) -> str:
    name = html.escape(user.first_name) if user and user.first_name else "🙂"
    return t("welcome", lang, name=name)


async def continue_onboarding(
    message: Message,
    user: User,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    """Channel subscription -> language -> name + phone -> main menu; a step already done is skipped.

    The subscription screen is the first thing every new user sees, even one who is
    already in the channel: they confirm it with the "Check" button.
    """
    no_lang = await db.get_user_lang(user.id) is None
    if config.required_channel and not config.is_admin(user.id) and user.id not in _sub_confirmed:
        unregistered = config.require_registration and not await db.is_user_registered(user.id)
        if no_lang or unregistered:
            await message.answer(
                t("sub_required_prompt", lang),
                reply_markup=sub_required_keyboard(config.required_channel_url, lang),
            )
            return
    if no_lang:
        await message.answer(t("choose_lang"), reply_markup=language_keyboard())
        return
    if (
        config.require_registration
        and not config.is_admin(user.id)
        and not await db.is_user_registered(user.id)
    ):
        await state.set_state(RegistrationForm.waiting_name)
        await message.answer(t("reg_ask_name", lang), reply_markup=ReplyKeyboardRemove())
        return
    await message.answer(_welcome_text(user, lang), reply_markup=main_menu_keyboard(lang))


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
    if user is None:
        await message.answer(t("choose_lang"), reply_markup=language_keyboard())
        return
    # First visit: language, then name + phone; the welcome comes after them
    await continue_onboarding(message, user, state, db, config, lang)


@router.callback_query(F.data == "start:go")
async def cb_start_button(callback: CallbackQuery, state: FSMContext, db: Database, config: Config, lang: str) -> None:
    """"Boshlash" under an update announcement: the same as sending /start."""
    await state.clear()
    await callback.answer()
    if callback.message:
        await continue_onboarding(callback.message, callback.from_user, state, db, config, lang)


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
    is_sub = await check_user_subscribed(bot, callback.from_user.id, config.required_channel, use_cache=False)
    if is_sub:
        _sub_confirmed.add(callback.from_user.id)
        await state.clear()
        await callback.answer(t("sub_success_toast", lang))
        if callback.message:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await continue_onboarding(callback.message, callback.from_user, state, db, config, lang)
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
        await continue_onboarding(callback.message, callback.from_user, state, db, config, lang)
    await callback.answer()


@router.message(RegistrationForm.waiting_name, F.text, ~F.text.startswith("/"))
async def reg_receive_name(message: Message, state: FSMContext, lang: str) -> None:
    name = normalize_person_name(message.text)
    if name is None:
        await message.answer(t("reg_name_invalid", lang))
        return
    await state.update_data(reg_name=name)
    await state.set_state(RegistrationForm.waiting_phone)
    await message.answer(
        t("reg_ask_phone", lang, name=html.escape(name)), reply_markup=phone_request_keyboard(lang)
    )


@router.message(RegistrationForm.waiting_name)
async def reg_name_not_text(message: Message, lang: str) -> None:
    await message.answer(t("reg_name_invalid", lang))


@router.message(RegistrationForm.waiting_phone, F.contact | (F.text & ~F.text.startswith("/")))
async def reg_receive_phone(
    message: Message, state: FSMContext, bot: Bot, db: Database, config: Config, lang: str
) -> None:
    user = message.from_user
    if message.contact:
        if message.contact.user_id and message.contact.user_id != user.id:
            await message.answer(t("reg_phone_not_own", lang), reply_markup=phone_request_keyboard(lang))
            return
        phone = normalize_phone(message.contact.phone_number)
    else:
        phone = normalize_phone(message.text)
    if phone is None:
        await message.answer(t("reg_phone_invalid", lang), reply_markup=phone_request_keyboard(lang))
        return

    data = await state.get_data()
    name = data.get("reg_name") or user.full_name or ""
    registered_at = local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S")
    await db.set_user_registration(user.id, name, phone, registered_at)
    await state.clear()
    await announce_registration(bot, db, config, user, name, phone, lang, registered_at)
    await message.answer(t("reg_done", lang, name=html.escape(name)))
    await message.answer(_welcome_text(user, lang), reply_markup=main_menu_keyboard(lang))


@router.message(RegistrationForm.waiting_phone)
async def reg_phone_not_text(message: Message, lang: str) -> None:
    await message.answer(t("reg_phone_invalid", lang), reply_markup=phone_request_keyboard(lang))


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

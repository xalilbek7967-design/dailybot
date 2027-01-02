from __future__ import annotations

import html
import logging
from dataclasses import replace
from datetime import date, timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Config
from bot.db import DEFAULT_PLAN_CATEGORY, REPEAT_MONTHLY, DailyPlan, Database
from bot.handlers.finance import save_and_reply_parsed_transactions
from bot.i18n import DEFAULT_LANG, adapt_script_to_user_lang, i18n, t
from bot.keyboards import (
    BTN_PLANS,
    BTN_SKIP,
    MAIN_MENU_BUTTONS,
    cancel_keyboard,
    main_menu_keyboard,
    plan_item_keyboard,
    plan_saved_keyboard,
    plans_batch_keyboard,
    plans_filter_keyboard,
)
from bot.nlp import parse_natural_plan, parse_natural_transactions
from bot.states import FinanceForm, PlanForm, ReminderEditForm
from bot.transcription import transcribe_telegram_audio
from bot.utils import delayed_loading_message, format_date_display, local_now, parse_reminder_time
from bot.vision import analyze_telegram_image
from bot.voice import analyze_telegram_voice

logger = logging.getLogger(__name__)
router = Router()


def _format_plan_text(plan: DailyPlan, lang: str = DEFAULT_LANG, today: date | None = None) -> str:
    status_icon = "✅" if plan.is_done else "⏳"
    kind_key = {"text": "kind_text", "voice": "kind_voice", "audio": "kind_audio"}.get(plan.kind)
    kind_label = t(kind_key, lang) if kind_key else plan.kind
    time_part = f" <b>{html.escape(plan.event_time)}</b>" if plan.event_time else ""
    date_label = format_date_display(plan.plan_date, today=today, lang=lang)
    lines = [
        f"{status_icon} <b>{kind_label}</b>",
        t("plan_category_line", lang, category=html.escape(i18n.category(plan.category, lang))),
        t("plan_date_line", lang, date=html.escape(date_label), time=time_part),
    ]
    if plan.text_content:
        lines.append(f"📌 {html.escape(plan.text_content)}")
    if plan.transcript:
        lines.append(t("plan_transcript_line", lang, text=html.escape(adapt_script_to_user_lang(plan.transcript, lang))))
    if plan.repeat_daily == REPEAT_MONTHLY and plan.event_time:
        day = plan.plan_date[8:10].lstrip("0")
        lines.append(t("plan_repeat_monthly_line", lang, day=day, time=html.escape(plan.event_time)))
    elif plan.repeat_daily and plan.event_time:
        lines.append(t("plan_repeat_daily_line", lang, time=html.escape(plan.event_time)))
    elif plan.remind_at:
        remind_state = t("plan_reminder_sent" if plan.reminded else "plan_reminder_auto", lang)
        remind_display = f"{format_date_display(plan.remind_at[:10], lang=lang)} {plan.remind_at[11:16]}"
        lines.append(t("plan_reminder_line", lang, time=html.escape(remind_display), state=remind_state))
    return "\n".join(lines)


async def _send_plans_list(
    target_message: Message,
    db: Database,
    user_id: int,
    config: Config,
    filter_date: str | None,
    lang: str,
) -> None:
    today = local_now(config.tz).date()
    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()

    plans = await db.get_plans(
        user_id=user_id,
        plan_date=None if filter_date == "all" else filter_date,
    )
    overdue_count = await db.count_overdue_undone_plans(user_id, today_iso)
    done_count = await db.count_done_plans(user_id)
    digest_enabled = await db.get_user_daily_digest(user_id)
    title = (
        t("plans_all_title", lang)
        if filter_date == "all"
        else t("plans_date_title", lang, date=format_date_display(filter_date or today_iso, today=today, lang=lang))
    )

    await target_message.answer(
        t("plans_list_header", lang, title=html.escape(title), count=len(plans)),
        reply_markup=plans_filter_keyboard(
            today_iso,
            tomorrow_iso,
            lang,
            overdue_count=overdue_count,
            done_count=done_count,
            digest_enabled=digest_enabled,
        ),
    )

    if not plans:
        await target_message.answer(t("plans_empty", lang))
        return

    for plan in plans[:15]:
        await target_message.answer(
            _format_plan_text(plan, lang, today=today),
            reply_markup=plan_item_keyboard(plan, lang),
        )
    if len(plans) > 15:
        await target_message.answer(t("plans_more_note", lang, extra=len(plans) - 15))


@router.message(Command("rejalar"))
@router.message(F.text.in_(BTN_PLANS))
async def show_today_plans(message: Message, state: FSMContext, db: Database, config: Config, lang: str) -> None:
    await state.clear()
    today_iso = local_now(config.tz).date().isoformat()
    await _send_plans_list(message, db, message.from_user.id, config, today_iso, lang)


@router.callback_query(F.data.startswith("pview:"))
async def cb_view_plans(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    await callback.answer()
    filter_key = callback.data.split(":", 1)[1]
    if callback.message:
        await _send_plans_list(callback.message, db, callback.from_user.id, config, filter_key, lang)


@router.callback_query(F.data == "pmove:overdue")
async def cb_move_overdue_plans(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    today_iso = local_now(config.tz).date().isoformat()
    moved = await db.move_overdue_plans_to_date(callback.from_user.id, today_iso)
    await callback.answer(t("moved_overdue_toast", lang, count=moved), show_alert=(moved == 0))
    if moved > 0 and callback.message:
        await _send_plans_list(callback.message, db, callback.from_user.id, config, today_iso, lang)


@router.callback_query(F.data == "pclean:done")
async def cb_clean_done_plans(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    deleted = await db.clear_done_plans(callback.from_user.id)
    today_iso = local_now(config.tz).date().isoformat()
    await callback.answer(t("clean_done_toast", lang, count=deleted), show_alert=(deleted == 0))
    if deleted > 0 and callback.message:
        await _send_plans_list(callback.message, db, callback.from_user.id, config, today_iso, lang)


@router.callback_query(F.data == "pdigest:toggle")
async def cb_toggle_daily_digest(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    now = local_now(config.tz)
    today = now.date()
    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()
    current = await db.get_user_daily_digest(callback.from_user.id)
    new_state = not current
    await db.set_user_daily_digest(
        callback.from_user.id, new_state, now.strftime("%Y-%m-%d %H:%M:%S")
    )
    overdue_count = await db.count_overdue_undone_plans(callback.from_user.id, today_iso)
    done_count = await db.count_done_plans(callback.from_user.id)
    if callback.message:
        try:
            await callback.message.edit_reply_markup(
                reply_markup=plans_filter_keyboard(
                    today_iso,
                    tomorrow_iso,
                    lang,
                    overdue_count=overdue_count,
                    done_count=done_count,
                    digest_enabled=new_state,
                )
            )
        except TelegramBadRequest:
            pass
    await callback.answer(t("digest_enabled_toast" if new_state else "digest_disabled_toast", lang), show_alert=True)


@router.message(Command("reja"))
async def start_new_plan(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await state.set_state(PlanForm.waiting_content)
    await message.answer(t("plan_new_prompt", lang), reply_markup=cancel_keyboard(False, lang))


@router.callback_query(F.data == "pnew:start")
async def cb_start_new_plan(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    await state.set_state(PlanForm.waiting_content)
    if callback.message:
        await callback.message.answer(t("plan_new_prompt", lang), reply_markup=cancel_keyboard(False, lang))
    await callback.answer()


@router.message(
    PlanForm.waiting_content,
    (F.text & ~F.text.in_(MAIN_MENU_BUTTONS)) | F.voice | F.audio,
)
async def receive_plan_content(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    now = local_now(config.tz)
    kind = "text"
    text_content = ""
    transcript = ""
    file_id: str | None = None

    if message.voice or message.audio:
        if message.voice:
            kind, file_id, filename = "voice", message.voice.file_id, "voice.ogg"
            text_content = (message.caption or "").strip()[:500]
            loading = t("loading_voice", lang)
        else:
            kind, file_id, filename = "audio", message.audio.file_id, "audio.mp3"
            text_content = (message.caption or message.audio.title or "").strip()[:500]
            loading = t("loading_audio", lang)
        async with delayed_loading_message(
            bot,
            message.chat.id,
            text=loading,
            delay_s=0.35,
            action="typing",
        ):
            transcript = await transcribe_telegram_audio(
                bot,
                file_id,
                config.openai_api_key,
                filename,
                gemini_api_key=config.gemini_api_key,
                gemini_timeout_s=config.gemini_timeout_s,
                gemini_total_timeout_s=config.gemini_total_timeout_s,
            )
    elif message.text:
        kind = "text"
        text_content = message.text.strip()[:1000]

    combined = " ".join(p for p in (text_content, transcript) if p).strip()
    parsed = parse_natural_plan(combined, now)

    # If time/reminder was automatically detected, save immediately in 1 step!
    if parsed.event_time:
        plan = await db.add_plan_returning(
            user_id=message.from_user.id,
            plan_date=parsed.plan_date,
            kind=kind,
            created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            category=parsed.category,
            text_content=text_content,
            transcript=transcript,
            telegram_file_id=file_id,
            event_time=parsed.event_time,
            remind_at=parsed.remind_at,
            repeat_daily=parsed.repeat_daily,
        )
        await state.clear()
        await message.answer(t("plan_saved_auto", lang), reply_markup=main_menu_keyboard(lang))
        await message.answer(
            _format_plan_text(plan, lang, today=now.date()), reply_markup=plan_saved_keyboard(plan.id, lang)
        )
        return

    # Otherwise ask optional reminder time
    await state.update_data(
        plan_date=parsed.plan_date,
        category=parsed.category,
        kind=kind,
        text_content=text_content,
        transcript=transcript,
        telegram_file_id=file_id,
    )
    await state.set_state(PlanForm.waiting_reminder)
    await message.answer(
        t(
            "plan_ask_reminder",
            lang,
            category=html.escape(i18n.category(parsed.category, lang)),
            date=format_date_display(parsed.plan_date, today=now.date(), lang=lang),
        ),
        reply_markup=cancel_keyboard(True, lang),
    )


@router.message(PlanForm.waiting_reminder, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_plan_reminder(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    now = local_now(config.tz)
    remind_at: str | None = None

    if message.text not in BTN_SKIP:
        parsed_dt = parse_reminder_time(message.text, now)
        if parsed_dt is None:
            await message.answer(t("reminder_invalid_full", lang))
            return
        remind_at = parsed_dt.strftime("%Y-%m-%d %H:%M")

    data = await state.get_data()
    plan = await db.add_plan_returning(
        user_id=message.from_user.id,
        plan_date=data["plan_date"],
        kind=data["kind"],
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        category=data.get("category", DEFAULT_PLAN_CATEGORY),
        text_content=data.get("text_content", ""),
        transcript=data.get("transcript", ""),
        telegram_file_id=data.get("telegram_file_id"),
        event_time=None,
        remind_at=remind_at,
    )
    await state.clear()
    await message.answer(t("plan_saved", lang), reply_markup=main_menu_keyboard(lang))
    await message.answer(
        _format_plan_text(plan, lang, today=now.date()), reply_markup=plan_saved_keyboard(plan.id, lang)
    )


@router.message(StateFilter(None), F.voice | F.audio)
async def smart_voice_or_audio_handler(
    message: Message,
    bot: Bot,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    """Transcribe voice/audio: automatically classify and save as finance OR scheduled plan."""
    now = local_now(config.tz)

    if message.voice:
        kind = "voice"
        file_id = message.voice.file_id
        text_content = (message.caption or "").strip()[:500]
        filename = "voice.ogg"
    else:
        kind = "audio"
        file_id = message.audio.file_id
        text_content = (message.caption or message.audio.title or "").strip()[:500]
        filename = "audio.mp3"

    async with delayed_loading_message(
        bot,
        message.chat.id,
        text=t("loading_voice", lang),
        delay_s=0.35,
        action="typing",
    ):
        result = await analyze_telegram_voice(bot, file_id, filename, config, now=now)
    transcript = result.transcript if result else ""

    if result and result.items:
        await save_and_reply_parsed_transactions(
            message, db, config, result.items, heard_text=transcript or text_content, lang=lang
        )
        return

    combined_text = " ".join(p for p in (text_content, transcript) if p).strip()
    if not result and not text_content:
        await message.answer(t("voice_not_understood", lang))
        return

    parsed_plan = parse_natural_plan(combined_text, now)
    if result and result.plan_category:
        parsed_plan = replace(parsed_plan, category=result.plan_category)
    plan = await db.add_plan_returning(
        user_id=message.from_user.id,
        plan_date=parsed_plan.plan_date,
        kind=kind,
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        category=parsed_plan.category,
        text_content=text_content,
        transcript=transcript,
        telegram_file_id=file_id,
        event_time=parsed_plan.event_time,
        remind_at=parsed_plan.remind_at,
        repeat_daily=parsed_plan.repeat_daily,
    )
    await message.answer(
        t("voice_plan_saved", lang) + _format_plan_text(plan, lang, today=now.date()),
        reply_markup=plan_saved_keyboard(plan.id, lang),
    )


_IMAGE = F.photo | (F.document & F.document.mime_type.startswith("image/"))


@router.message(StateFilter(None, FinanceForm.waiting_smart_entry), _IMAGE)
async def photo_handler(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    """A receipt, a written list of expenses/income, a bank SMS or a to-do list as a picture."""
    now = local_now(config.tz)
    await state.clear()
    caption = (message.caption or "").strip()[:500]
    if message.photo:
        file_id, mime = message.photo[-1].file_id, "image/jpeg"
    else:
        file_id, mime = message.document.file_id, message.document.mime_type or "image/jpeg"

    if not config.gemini_api_key:
        # Without Gemini the picture cannot be read; a caption like "non 5000" still works
        items = parse_natural_transactions(caption, now=now) if caption else []
        if items:
            await save_and_reply_parsed_transactions(message, db, config, items, lang=lang)
        else:
            await message.answer(t("image_needs_gemini", lang))
        return

    async with delayed_loading_message(bot, message.chat.id, text=t("loading_image", lang), delay_s=0.35, action="typing"):
        result = await analyze_telegram_image(bot, file_id, config, now, mime, caption)
    if result is None:
        await message.answer(t("image_not_understood", lang))
        return
    if not result.items and not result.plans:
        await message.answer(t("image_nothing_found", lang))
        return

    if result.items:
        await save_and_reply_parsed_transactions(
            message, db, config, result.items, heard_text=result.transcript, lang=lang, heard_key="image_read"
        )
    if result.plans:
        created_at = now.strftime("%Y-%m-%d %H:%M:%S")
        saved = [
            await db.add_plan_returning(
                user_id=message.from_user.id,
                plan_date=parsed.plan_date,
                kind="text",
                created_at=created_at,
                category=parsed.category,
                text_content=text,
                event_time=parsed.event_time,
                remind_at=parsed.remind_at,
                repeat_daily=parsed.repeat_daily,
            )
            for text, parsed in result.plans
        ]
        body = "\n\n".join(_format_plan_text(p, lang, today=now.date()) for p in saved)
        if len(body) > 3600:
            body = body[:3600].rsplit("\n", 1)[0] + "\n…"
        markup = (
            plan_saved_keyboard(saved[0].id, lang)
            if len(saved) == 1
            else plans_batch_keyboard(saved[0].id, saved[-1].id, lang)
        )
        await message.answer(t("image_plans_saved", lang, count=len(saved)) + "\n\n" + body, reply_markup=markup)


@router.callback_query(F.data.startswith("pundo:"))
async def cb_undo_plan_batch(callback: CallbackQuery, db: Database, lang: str) -> None:
    try:
        _, first_raw, last_raw = callback.data.split(":", 2)
        first_id, last_id = int(first_raw), int(last_raw)
    except ValueError:
        await callback.answer()
        return
    first = await db.get_plan(callback.from_user.id, first_id)
    if first is None:
        await callback.answer(t("plan_already_deleted", lang), show_alert=True)
        return
    count = await db.delete_plan_batch(callback.from_user.id, first_id, last_id, first.created_at)
    await callback.answer(t("tx_undone_toast", lang))
    if callback.message:
        try:
            await callback.message.edit_text(t("plans_undone", lang, count=count))
        except TelegramBadRequest:
            await callback.message.answer(t("plans_undone", lang, count=count))


@router.callback_query(F.data.startswith("ptoggle:"))
async def cb_toggle_plan(callback: CallbackQuery, db: Database, lang: str) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    new_state = await db.toggle_plan_done(callback.from_user.id, plan_id)
    if new_state is None:
        await callback.answer(t("plan_not_found", lang), show_alert=True)
        return
    plan = await db.get_plan(callback.from_user.id, plan_id)
    if callback.message and plan:
        try:
            if callback.message.text is not None:
                await callback.message.edit_text(
                    _format_plan_text(plan, lang),
                    reply_markup=plan_item_keyboard(plan, lang),
                )
            else:
                # Reminder with voice/audio attachment: text lives in the caption
                await callback.message.edit_caption(
                    caption=_format_plan_text(plan, lang)[:1024],
                    reply_markup=plan_item_keyboard(plan, lang),
                )
        except Exception as exc:
            logger.debug("Plan %s xabari yangilanmadi: %s", plan_id, exc)
    await callback.answer(t("plan_done_toast" if new_state else "plan_undone_toast", lang))


@router.callback_query(F.data.startswith("pplay:"))
async def cb_play_plan_audio(callback: CallbackQuery, db: Database, lang: str) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    plan = await db.get_plan(callback.from_user.id, plan_id)
    if not plan or not plan.telegram_file_id:
        await callback.answer(t("audio_not_found", lang), show_alert=True)
        return

    caption = t("plan_audio_caption", lang, id=plan.id, date=format_date_display(plan.plan_date, lang=lang))
    if callback.message:
        if plan.kind == "voice":
            await callback.message.answer_voice(plan.telegram_file_id, caption=caption)
        else:
            await callback.message.answer_audio(plan.telegram_file_id, caption=caption)
    await callback.answer()


@router.callback_query(F.data.startswith("pdel:"))
async def cb_delete_plan(callback: CallbackQuery, db: Database, lang: str) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    deleted = await db.delete_plan(callback.from_user.id, plan_id)
    if not deleted:
        await callback.answer(t("plan_already_deleted", lang), show_alert=True)
        return
    if callback.message:
        text = t("plan_deleted", lang, id=plan_id)
        try:
            if callback.message.text is not None:
                await callback.message.edit_text(text)
            else:
                # Reminder with voice/audio attachment: text lives in the caption
                await callback.message.edit_caption(caption=text)
        except Exception as exc:
            logger.debug("Plan %s xabari yangilanmadi: %s", plan_id, exc)
    await callback.answer(t("deleted_toast", lang))


@router.callback_query(F.data.startswith("pedit:"))
async def cb_edit_plan_text(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    await state.set_state(ReminderEditForm.waiting_edit_text)
    await state.update_data(plan_id=plan_id)
    if callback.message:
        await callback.message.answer(t("plan_edit_ask", lang, id=plan_id), reply_markup=cancel_keyboard(False, lang))
    await callback.answer()


@router.message(ReminderEditForm.waiting_edit_text, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_plan_text(
    message: Message,
    state: FSMContext,
    db: Database,
    lang: str,
) -> None:
    data = await state.get_data()
    plan_id = int(data["plan_id"])
    new_text = message.text.strip()[:1000]
    updated = await db.update_plan_text(message.from_user.id, plan_id, new_text)
    await state.clear()

    if not updated:
        await message.answer(t("plan_not_found", lang), reply_markup=main_menu_keyboard(lang))
        return
    plan = await db.get_plan(message.from_user.id, plan_id)
    await message.answer(t("plan_text_updated", lang), reply_markup=main_menu_keyboard(lang))
    if plan:
        await message.answer(_format_plan_text(plan, lang), reply_markup=plan_item_keyboard(plan, lang))


@router.callback_query(F.data.startswith("premind:"))
async def cb_edit_reminder(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    await state.set_state(ReminderEditForm.waiting_time)
    await state.update_data(plan_id=plan_id)
    if callback.message:
        await callback.message.answer(t("plan_remind_ask", lang, id=plan_id), reply_markup=cancel_keyboard(False, lang))
    await callback.answer()


@router.message(ReminderEditForm.waiting_time, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_reminder(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    now = local_now(config.tz)
    parsed_dt = parse_reminder_time(message.text, now)
    if parsed_dt is None:
        await message.answer(t("reminder_invalid", lang))
        return

    data = await state.get_data()
    plan_id = int(data["plan_id"])
    remind_at = parsed_dt.strftime("%Y-%m-%d %H:%M")
    updated = await db.set_plan_reminder(message.from_user.id, plan_id, remind_at)
    await state.clear()

    if not updated:
        await message.answer(t("plan_not_found", lang), reply_markup=main_menu_keyboard(lang))
        return

    plan = await db.get_plan(message.from_user.id, plan_id)
    await message.answer(t("reminder_set", lang, time=remind_at), reply_markup=main_menu_keyboard(lang))
    if plan:
        await message.answer(_format_plan_text(plan, lang), reply_markup=plan_item_keyboard(plan, lang))


@router.callback_query(F.data.startswith("psnooze:"))
async def cb_snooze_reminder(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    _, plan_id_str, mins_str = callback.data.split(":", 2)
    plan_id = int(plan_id_str)
    minutes = int(mins_str)

    new_time = (local_now(config.tz) + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
    updated = await db.set_plan_reminder(callback.from_user.id, plan_id, new_time)
    if not updated:
        await callback.answer(t("plan_not_found", lang), show_alert=True)
        return
    await callback.answer(t("snooze_toast", lang, time=new_time))
    if callback.message:
        await callback.message.answer(t("snoozed", lang, id=plan_id, time=new_time))

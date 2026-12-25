from __future__ import annotations

import html
import logging
from dataclasses import replace
from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Config
from bot.db import DailyPlan, Database
from bot.handlers.finance import save_and_reply_parsed_transactions
from bot.keyboards import (
    BTN_PLANS,
    BTN_SKIP,
    MAIN_MENU_BUTTONS,
    cancel_keyboard,
    main_menu_keyboard,
    plan_item_keyboard,
    plans_filter_keyboard,
)
from bot.nlp import parse_natural_plan
from bot.states import PlanForm, ReminderEditForm
from bot.transcription import transcribe_telegram_audio
from bot.utils import delayed_loading_message, local_now, parse_reminder_time
from bot.voice import analyze_telegram_voice

logger = logging.getLogger(__name__)
router = Router()


def _format_plan_text(plan: DailyPlan) -> str:
    status_icon = "✅" if plan.is_done else "⏳"
    kind_map = {
        "text": "📝 Yozma reja",
        "voice": "🎙 Ovozli reja",
        "audio": "🎵 Audio reja",
    }
    kind_label = kind_map.get(plan.kind, plan.kind)
    time_part = f" <b>{html.escape(plan.event_time)}</b>" if plan.event_time else ""
    lines = [
        f"{status_icon} <b>{kind_label}</b> (#{plan.id})",
        f"📂 Kategoriya: <b>{html.escape(plan.category)}</b>",
        f"📅 Sana: <code>{html.escape(plan.plan_date)}</code>{time_part}",
    ]
    if plan.text_content:
        lines.append(f"📌 {html.escape(plan.text_content)}")
    if plan.transcript:
        lines.append(f"🗣 <i>Matni: {html.escape(plan.transcript)}</i>")
    if plan.remind_at:
        remind_state = " (yuborilgan)" if plan.reminded else " (avtomatik eslatma)"
        lines.append(f"⏰ Eslatma: <code>{html.escape(plan.remind_at)}</code>{remind_state}")
    return "\n".join(lines)


async def _send_plans_list(
    target_message: Message,
    db: Database,
    user_id: int,
    config: Config,
    filter_date: str | None,
) -> None:
    today = local_now(config.tz).date()
    today_iso = today.isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()

    plans = await db.get_plans(
        user_id=user_id,
        plan_date=None if filter_date == "all" else filter_date,
    )
    label = "Barcha kunlik rejalar" if filter_date == "all" else f"{filter_date} uchun rejalar"

    await target_message.answer(
        f"📋 <b>{html.escape(label)}</b> ({len(plans)} ta):",
        reply_markup=plans_filter_keyboard(today_iso, tomorrow_iso),
    )

    if not plans:
        await target_message.answer("Hozircha bu kun uchun rejalar yo'q. Yangi reja qo'shing!")
        return

    for plan in plans[:15]:
        await target_message.answer(
            _format_plan_text(plan),
            reply_markup=plan_item_keyboard(plan),
        )


@router.message(Command("rejalar"))
@router.message(F.text == BTN_PLANS)
async def show_today_plans(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    today_iso = local_now(config.tz).date().isoformat()
    await _send_plans_list(message, db, message.from_user.id, config, today_iso)


@router.callback_query(F.data.startswith("pview:"))
async def cb_view_plans(callback: CallbackQuery, db: Database, config: Config) -> None:
    await callback.answer()
    filter_key = callback.data.split(":", 1)[1]
    if callback.message:
        await _send_plans_list(callback.message, db, callback.from_user.id, config, filter_key)


@router.message(Command("reja"))
async def start_new_plan(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(PlanForm.waiting_content)
    await message.answer(
        "🗓 <b>Yangi reja qo'shish</b>\n"
        "Rejangizni <b>yozing</b> yoki <b>ovozli xabar</b> yuboring — sana, vaqt, kategoriya va 30 daqiqa oldingi eslatma avtomatik belgilanadi!\n\n"
        "Misollar:\n"
        "• <code>Bugun 15:00 da ofisda bo'lishim kerak</code>\n"
        "• <code>Ertaga soat 10:00 da Anvar bilan ko'rishishim kerak</code>",
        reply_markup=cancel_keyboard(allow_skip=False),
    )


@router.callback_query(F.data == "pnew:start")
async def cb_start_new_plan(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(PlanForm.waiting_content)
    if callback.message:
        await callback.message.answer(
            "🗓 <b>Yangi reja qo'shish</b>\n"
            "Rejangizni <b>yozing</b> yoki <b>ovozli xabar</b> yuboring — sana, vaqt, kategoriya va 30 daqiqa oldingi eslatma avtomatik belgilanadi!\n\n"
            "Misollar:\n"
            "• <code>Bugun 15:00 da ofisda bo'lishim kerak</code>\n"
            "• <code>Ertaga soat 10:00 da Anvar bilan ko'rishishim kerak</code>",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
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
) -> None:
    now = local_now(config.tz)
    kind = "text"
    text_content = ""
    transcript = ""
    file_id: str | None = None

    if message.voice:
        kind = "voice"
        file_id = message.voice.file_id
        text_content = (message.caption or "").strip()[:500]
        async with delayed_loading_message(
            bot,
            message.chat.id,
            text="Ovoz tahlil qilinmoqda...",
            delay_s=0.35,
            action="typing",
        ):
            transcript = await transcribe_telegram_audio(
                bot,
                file_id,
                config.openai_api_key,
                "voice.ogg",
                gemini_api_key=config.gemini_api_key,
                gemini_timeout_s=config.gemini_timeout_s,
                gemini_total_timeout_s=config.gemini_total_timeout_s,
            )
    elif message.audio:
        kind = "audio"
        file_id = message.audio.file_id
        text_content = (message.caption or message.audio.title or "").strip()[:500]
        async with delayed_loading_message(
            bot,
            message.chat.id,
            text="Audio tahlil qilinmoqda...",
            delay_s=0.35,
            action="typing",
        ):
            transcript = await transcribe_telegram_audio(
                bot,
                file_id,
                config.openai_api_key,
                "audio.mp3",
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
        )
        await state.clear()
        await message.answer("✅ Reja avtomatik saqlandi!", reply_markup=main_menu_keyboard())
        await message.answer(_format_plan_text(plan), reply_markup=plan_item_keyboard(plan))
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
        f"📂 Kategoriya: <b>{html.escape(parsed.category)}</b> | 📅 Sana: <code>{parsed.plan_date}</code>\n"
        "⏰ Eslatma vaqtini belgilaysizmi?\n"
        "Masalan: <code>14:30</code>, <code>ertaga 09:00</code> yoki <b>O'tkazib yuborish</b> tugmasini bosing:",
        reply_markup=cancel_keyboard(allow_skip=True),
    )


@router.message(PlanForm.waiting_reminder, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_plan_reminder(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
) -> None:
    now = local_now(config.tz)
    remind_at: str | None = None

    if message.text != BTN_SKIP:
        parsed_dt = parse_reminder_time(message.text, now)
        if parsed_dt is None:
            await message.answer(
                "❗️ Vaqtni tushunmadim. Misollar:\n"
                "• <code>14:30</code>\n"
                "• <code>ertaga 09:00</code>\n"
                "• <code>2026-12-20 09:00</code>\n"
                "Yoki <b>O'tkazib yuborish</b> tugmasini bosing."
            )
            return
        remind_at = parsed_dt.strftime("%Y-%m-%d %H:%M")

    data = await state.get_data()
    plan = await db.add_plan_returning(
        user_id=message.from_user.id,
        plan_date=data["plan_date"],
        kind=data["kind"],
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        category=data.get("category", "📌 Shaxsiy / Boshqa"),
        text_content=data.get("text_content", ""),
        transcript=data.get("transcript", ""),
        telegram_file_id=data.get("telegram_file_id"),
        event_time=None,
        remind_at=remind_at,
    )
    await state.clear()
    await message.answer("✅ Kunlik reja saqlandi!", reply_markup=main_menu_keyboard())
    await message.answer(_format_plan_text(plan), reply_markup=plan_item_keyboard(plan))


@router.message(StateFilter(None), F.voice | F.audio)
async def smart_voice_or_audio_handler(
    message: Message,
    bot: Bot,
    db: Database,
    config: Config,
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
        text="Ovoz tahlil qilinmoqda...",
        delay_s=0.35,
        action="typing",
    ):
        result = await analyze_telegram_voice(bot, file_id, filename, config)
    transcript = result.transcript if result else ""

    if result and result.items:
        await save_and_reply_parsed_transactions(
            message, db, config, result.items, heard_text=transcript or text_content
        )
        return

    combined_text = " ".join(p for p in (text_content, transcript) if p).strip()
    if not result and not text_content:
        await message.answer(
            "❗️ Ovozli xabarni tushuna olmadim. Iltimos, aniqroq gapirib qayta yuboring yoki yozib yuboring."
        )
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
    )
    await message.answer(
        "🎙 <b>Ovozli xabar avtomatik reja sifatida saqlandi!</b>\n\n" + _format_plan_text(plan),
        reply_markup=plan_item_keyboard(plan),
    )


@router.callback_query(F.data.startswith("ptoggle:"))
async def cb_toggle_plan(callback: CallbackQuery, db: Database) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    new_state = await db.toggle_plan_done(callback.from_user.id, plan_id)
    if new_state is None:
        await callback.answer("Reja topilmadi.", show_alert=True)
        return
    plan = await db.get_plan(callback.from_user.id, plan_id)
    if callback.message and plan:
        try:
            if callback.message.text is not None:
                await callback.message.edit_text(
                    _format_plan_text(plan),
                    reply_markup=plan_item_keyboard(plan),
                )
            else:
                # Reminder with voice/audio attachment: text lives in the caption
                await callback.message.edit_caption(
                    caption=_format_plan_text(plan)[:1024],
                    reply_markup=plan_item_keyboard(plan),
                )
        except Exception as exc:
            logger.debug("Plan %s xabari yangilanmadi: %s", plan_id, exc)
    await callback.answer("✅ Bajarildi!" if new_state else "⏳ Kutilmoqda holatiga qaytarildi")


@router.callback_query(F.data.startswith("pplay:"))
async def cb_play_plan_audio(callback: CallbackQuery, db: Database) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    plan = await db.get_plan(callback.from_user.id, plan_id)
    if not plan or not plan.telegram_file_id:
        await callback.answer("Audio topilmadi.", show_alert=True)
        return

    caption = f"🎧 Reja #{plan.id} ({plan.plan_date})"
    if callback.message:
        if plan.kind == "voice":
            await callback.message.answer_voice(plan.telegram_file_id, caption=caption)
        else:
            await callback.message.answer_audio(plan.telegram_file_id, caption=caption)
    await callback.answer()


@router.callback_query(F.data.startswith("pdel:"))
async def cb_delete_plan(callback: CallbackQuery, db: Database) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    deleted = await db.delete_plan(callback.from_user.id, plan_id)
    if not deleted:
        await callback.answer("Reja allaqachon o'chirilgan.", show_alert=True)
        return
    if callback.message:
        text = f"🗑 Reja #{plan_id} o'chirildi."
        try:
            if callback.message.text is not None:
                await callback.message.edit_text(text)
            else:
                # Reminder with voice/audio attachment: text lives in the caption
                await callback.message.edit_caption(caption=text)
        except Exception as exc:
            logger.debug("Plan %s xabari yangilanmadi: %s", plan_id, exc)
    await callback.answer("O'chirildi!")


@router.callback_query(F.data.startswith("pedit:"))
async def cb_edit_plan_text(callback: CallbackQuery, state: FSMContext) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    await state.set_state(ReminderEditForm.waiting_edit_text)
    await state.update_data(plan_id=plan_id)
    if callback.message:
        await callback.message.answer(
            f"✏️ Reja #{plan_id} uchun to'g'ri matn / ismni yozing:",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
    await callback.answer()


@router.message(ReminderEditForm.waiting_edit_text, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_plan_text(
    message: Message,
    state: FSMContext,
    db: Database,
) -> None:
    data = await state.get_data()
    plan_id = int(data["plan_id"])
    new_text = message.text.strip()[:1000]
    updated = await db.update_plan_text(message.from_user.id, plan_id, new_text)
    await state.clear()

    if not updated:
        await message.answer("Reja topilmadi.", reply_markup=main_menu_keyboard())
        return
    plan = await db.get_plan(message.from_user.id, plan_id)
    await message.answer("✅ Reja matni yangilandi!", reply_markup=main_menu_keyboard())
    if plan:
        await message.answer(_format_plan_text(plan), reply_markup=plan_item_keyboard(plan))


@router.callback_query(F.data.startswith("premind:"))
async def cb_edit_reminder(callback: CallbackQuery, state: FSMContext) -> None:
    plan_id = int(callback.data.split(":", 1)[1])
    await state.set_state(ReminderEditForm.waiting_time)
    await state.update_data(plan_id=plan_id)
    if callback.message:
        await callback.message.answer(
            f"⏰ Reja #{plan_id} uchun eslatma vaqtini yozing:\n"
            "Misol: <code>16:00</code>, <code>ertaga 08:30</code> yoki <code>2026-12-20 09:00</code>",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
    await callback.answer()


@router.message(ReminderEditForm.waiting_time, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_reminder(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
) -> None:
    now = local_now(config.tz)
    parsed_dt = parse_reminder_time(message.text, now)
    if parsed_dt is None:
        await message.answer(
            "❗️ Vaqt noto'g'ri. Masalan: <code>16:00</code> yoki <code>ertaga 08:30</code>"
        )
        return

    data = await state.get_data()
    plan_id = int(data["plan_id"])
    remind_at = parsed_dt.strftime("%Y-%m-%d %H:%M")
    updated = await db.set_plan_reminder(message.from_user.id, plan_id, remind_at)
    await state.clear()

    if not updated:
        await message.answer("Reja topilmadi.", reply_markup=main_menu_keyboard())
        return

    plan = await db.get_plan(message.from_user.id, plan_id)
    await message.answer(
        f"⏰ Eslatma <code>{remind_at}</code> ga o'rnatildi!",
        reply_markup=main_menu_keyboard(),
    )
    if plan:
        await message.answer(_format_plan_text(plan), reply_markup=plan_item_keyboard(plan))


@router.callback_query(F.data.startswith("psnooze:"))
async def cb_snooze_reminder(callback: CallbackQuery, db: Database, config: Config) -> None:
    _, plan_id_str, mins_str = callback.data.split(":", 2)
    plan_id = int(plan_id_str)
    minutes = int(mins_str)

    new_time = (local_now(config.tz) + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
    updated = await db.set_plan_reminder(callback.from_user.id, plan_id, new_time)
    if not updated:
        await callback.answer("Reja topilmadi.", show_alert=True)
        return
    await callback.answer(f"⏰ Eslatma {new_time} ga surildi!")
    if callback.message:
        await callback.message.answer(f"⏰ Reja #{plan_id} eslatmasi <code>{new_time}</code> ga surildi.")

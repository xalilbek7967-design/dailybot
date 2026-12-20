from __future__ import annotations

import asyncio
import html
import logging
from datetime import tzinfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from bot.db import Database
from bot.keyboards import reminder_quick_keyboard
from bot.utils import local_now

logger = logging.getLogger(__name__)


async def send_plan_reminder(bot: Bot, plan) -> None:
    """Deliver a reminder message (and voice/audio attachment if present) to the user."""
    time_suffix = f" {html.escape(plan.event_time)}" if plan.event_time else ""
    header = f"⏰ <b>Reja eslatmasi</b> ({html.escape(plan.plan_date)}{time_suffix})"
    body_parts = [header, f"📂 Kategoriya: <b>{html.escape(plan.category)}</b>"]
    if plan.text_content:
        body_parts.append(f"📝 {html.escape(plan.text_content)}")
    if plan.transcript:
        body_parts.append(f"🗣 <i>{html.escape(plan.transcript)}</i>")
    caption = "\n".join(body_parts)
    markup = reminder_quick_keyboard(plan.id)

    if plan.kind == "voice" and plan.telegram_file_id:
        await bot.send_voice(
            chat_id=plan.user_id,
            voice=plan.telegram_file_id,
            caption=caption,
            reply_markup=markup,
        )
    elif plan.kind == "audio" and plan.telegram_file_id:
        await bot.send_audio(
            chat_id=plan.user_id,
            audio=plan.telegram_file_id,
            caption=caption,
            reply_markup=markup,
        )
    else:
        await bot.send_message(
            chat_id=plan.user_id,
            text=caption,
            reply_markup=markup,
        )


async def reminder_loop(
    bot: Bot,
    db: Database,
    tz: tzinfo,
    poll_interval_seconds: float = 20.0,
) -> None:
    """Periodically check for due plan reminders and send them."""
    while True:
        try:
            now_str = local_now(tz).strftime("%Y-%m-%d %H:%M")
            due_plans = await db.get_due_reminders(now_str)
            for plan in due_plans:
                try:
                    await send_plan_reminder(bot, plan)
                    await db.mark_reminded(plan.id)
                except (TelegramForbiddenError, TelegramBadRequest) as exc:
                    # User blocked the bot or file/chat is invalid: retrying every 20s forever is pointless
                    logger.warning("Reminder %s dropped: %s", plan.id, exc)
                    await db.mark_reminded(plan.id)
                except Exception as exc:
                    logger.exception("Failed to send reminder for plan %s: %s", plan.id, exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Reminder loop error: %s", exc)

        await asyncio.sleep(poll_interval_seconds)

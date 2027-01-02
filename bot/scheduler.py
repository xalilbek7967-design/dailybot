from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timedelta, tzinfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.db import REPEAT_MONTHLY, Database
from bot.nlp import _add_months
from bot.i18n import DEFAULT_LANG, adapt_script_to_user_lang, i18n, normalize_lang, t
from bot.keyboards import reminder_quick_keyboard
from bot.utils import format_date_display, format_money, local_now, period_bounds

logger = logging.getLogger(__name__)


async def send_plan_reminder(bot: Bot, plan, lang: str = DEFAULT_LANG) -> None:
    """Deliver a reminder message (and voice/audio attachment if present) to the user."""
    time_suffix = f" {html.escape(plan.event_time)}" if plan.event_time else ""
    date_label = format_date_display(plan.plan_date, lang=lang)
    header = t("reminder_header", lang, date=html.escape(date_label), time=time_suffix)
    body_parts = [
        header,
        t("plan_category_line", lang, category=html.escape(i18n.category(plan.category, lang))),
    ]
    if plan.text_content:
        body_parts.append(f"📝 {html.escape(plan.text_content)}")
    if plan.transcript:
        body_parts.append(f"🗣 <i>{html.escape(adapt_script_to_user_lang(plan.transcript, lang))}</i>")
    caption = "\n".join(body_parts)
    markup = reminder_quick_keyboard(plan.id, lang)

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


async def _maybe_send_monthly_reports(bot: Bot, db: Database, now: datetime) -> None:
    """On the 1st of each month (at/after 09:00), send users a summary of the previous month."""
    if now.day != 1 or now.hour < 9:
        return
    start_iso, end_iso, _ = period_bounds("prev_month", now.date())
    if not start_iso:
        return
    prev_month_key = start_iso[:7]
    if await db.get_setting("last_monthly_report_month") == prev_month_key:
        return
    await db.set_setting("last_monthly_report_month", prev_month_key)

    user_ids = await db.get_all_user_ids()
    for user_id in user_ids:
        try:
            summary = await db.get_balance_summary(user_id, start_iso, end_iso)
            if summary.total_income <= 0 and summary.total_expense <= 0:
                continue
            lang = normalize_lang(await db.get_user_lang(user_id))
            _, _, period_label = period_bounds("prev_month", now.date(), lang)
            text = t(
                "monthly_auto_summary",
                lang,
                period=html.escape(period_label),
                income=format_money(summary.total_income, lang),
                expense=format_money(summary.total_expense, lang),
                balance=format_money(summary.balance, lang),
            )
            markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text=t("btn_excel_prev_month", lang), callback_data="excel:prev_month")],
                    [InlineKeyboardButton(text=t("btn_new_month_balance", lang), callback_data="bal:month")],
                ]
            )
            await bot.send_message(chat_id=user_id, text=text, reply_markup=markup)
        except (TelegramForbiddenError, TelegramBadRequest):
            continue
        except Exception as exc:
            logger.warning("Monthly summary failed for %s: %s", user_id, exc)


async def _maybe_send_daily_digests(bot: Bot, db: Database, now: datetime) -> None:
    """Send opt-in morning (08:30) plan count and evening (21:00) expense summary."""
    today_iso = now.date().isoformat()
    hm = now.strftime("%H:%M")

    if "08:30" <= hm < "10:00" and await db.get_setting("last_morning_digest_date") != today_iso:
        await db.set_setting("last_morning_digest_date", today_iso)
        for user_id in await db.get_digest_user_ids():
            try:
                plans = await db.get_plans(user_id, plan_date=today_iso)
                undone = sum(1 for p in plans if not p.is_done)
                overdue = await db.count_overdue_undone_plans(user_id, today_iso)
                if undone == 0 and overdue == 0:
                    continue
                lang = normalize_lang(await db.get_user_lang(user_id))
                extra = t("digest_overdue_part", lang, count=overdue) if overdue else ""
                text = t("digest_morning", lang, count=undone, extra=extra)
                markup = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text=t("btn_plans", lang), callback_data=f"pview:{today_iso}")]
                    ]
                )
                await bot.send_message(chat_id=user_id, text=text, reply_markup=markup)
            except (TelegramForbiddenError, TelegramBadRequest):
                continue
            except Exception as exc:
                logger.warning("Morning digest failed for %s: %s", user_id, exc)

    if "21:00" <= hm < "22:30" and await db.get_setting("last_evening_digest_date") != today_iso:
        await db.set_setting("last_evening_digest_date", today_iso)
        from bot.handlers.finance import _build_balance_report

        # Every user who saved something today gets the day's list (in order) and totals
        for user_id in await db.get_user_ids_with_transactions_on(today_iso):
            try:
                lang = normalize_lang(await db.get_user_lang(user_id))
                report, _ = await _build_balance_report(db, user_id, "today", now.date(), lang)
                text = t("evening_report_title", lang) + "\n\n" + report
                markup = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(text=t("btn_period_today", lang), callback_data="bal:today"),
                            InlineKeyboardButton(text=t("btn_excel", lang), callback_data="excel:today"),
                        ]
                    ]
                )
                await bot.send_message(chat_id=user_id, text=text, reply_markup=markup)
            except (TelegramForbiddenError, TelegramBadRequest):
                continue
            except Exception as exc:
                logger.warning("Evening digest failed for %s: %s", user_id, exc)


async def _after_reminder(db: Database, plan, now: datetime) -> None:
    """One-off plans are done reminding; daily ones ring again tomorrow, monthly ones next month."""
    if not plan.repeat_daily or not plan.remind_at:
        await db.mark_reminded(plan.id)
        return
    nxt = datetime.strptime(plan.remind_at, "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    while nxt <= now:  # the bot may have been offline for a while
        if plan.repeat_daily == REPEAT_MONTHLY:
            nxt = datetime.combine(_add_months(nxt.date(), 1), nxt.timetz())
        else:
            nxt += timedelta(days=1)
    await db.reschedule_daily_plan(plan.id, nxt.date().isoformat(), nxt.strftime("%Y-%m-%d %H:%M"))


async def reminder_loop(
    bot: Bot,
    db: Database,
    tz: tzinfo,
    poll_interval_seconds: float = 20.0,
) -> None:
    """Periodically check for due plan reminders, monthly summaries, and opt-in daily digests."""
    while True:
        try:
            now = local_now(tz)
            now_str = now.strftime("%Y-%m-%d %H:%M")
            due_plans = await db.get_due_reminders(now_str)
            for plan in due_plans:
                try:
                    lang = normalize_lang(await db.get_user_lang(plan.user_id))
                    await send_plan_reminder(bot, plan, lang)
                    await _after_reminder(db, plan, now)
                except (TelegramForbiddenError, TelegramBadRequest) as exc:
                    # User blocked the bot or file/chat is invalid: retrying every 20s forever is pointless
                    logger.warning("Reminder %s dropped: %s", plan.id, exc)
                    await db.mark_reminded(plan.id)
                except Exception as exc:
                    logger.exception("Failed to send reminder for plan %s: %s", plan.id, exc)

            await _maybe_send_monthly_reports(bot, db, now)
            await _maybe_send_daily_digests(bot, db, now)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Reminder loop error: %s", exc)

        await asyncio.sleep(poll_interval_seconds)

from __future__ import annotations

import asyncio
import html
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.config import NON_CASH_CATEGORIES, Config, EXPENSE_CATEGORIES, INCOME_CATEGORIES
from bot.db import REPEAT_MONTHLY, BalanceSummary, Database, Transaction, summarize_transactions
from bot.debts import summarize_debts
from bot.excel_export import build_finance_excel
from bot.i18n import DEFAULT_LANG, adapt_script_to_user_lang, i18n, t, to_old_latin
from bot.keyboards import (
    BTN_BACK,
    BTN_BALANCE,
    BTN_EXPENSE,
    BTN_INCOME,
    BTN_SKIP,
    MAIN_MENU_BUTTONS,
    balance_actions_keyboard,
    cancel_keyboard,
    categories_keyboard,
    excel_period_keyboard,
    main_menu_keyboard,
    new_cycle_confirm_keyboard,
    quick_or_manual_keyboard,
)
from bot.nlp import (
    PaymentReminder,
    amounts_missing,
    DEBT_ALL_CATEGORIES,
    DEBT_CATEGORIES,
    DEBT_PLAN_CATEGORY,
    ParsedTransactionItem,
    classify_category,
    parse_natural_plan,
    parse_natural_transactions,
)
from bot.states import FinanceForm
from bot.utils import (
    delayed_loading_message,
    format_date_display,
    format_money,
    local_now,
    parse_amount,
    period_bounds,
)
from bot.voice import analyze_telegram_voice

router = Router()

_GREETINGS = {
    "salom", "assalomu alaykum", "assalom alaykum", "rahmat", "raxmat",
    "ok", "yaxshi", "xo'p", "xop", "ha", "yo'q", "yoq", "tushundim",
    "tushunmadim", "qandaysiz", "yaxshimisiz", "yordam", "qalay", "nima",
    "салом", "ассалому алайкум", "раҳмат", "рахмат", "ок", "яхши", "хўп", "хоп",
    "тушундим", "тушунмадим", "қандайсиз", "яхшимисиз", "ёрдам",
    "привет", "здравствуйте", "спасибо", "хорошо", "ладно", "понял", "понятно",
    "не понял", "не поняла", "как дела", "помощь", "да", "нет",
    "hi", "hello", "hey", "thanks", "thank you", "okay", "good", "help", "yes", "no",
}

_BALANCE_QUERY_WORDS = (
    "balans", "hisobot", "qancha pul", "pulim qancha", "qoldiq",
    "баланс", "ҳисобот", "қолдиқ", "отчет", "отчёт", "остаток",
    "balance", "report",
)

_PLAN_HINT_WORDS = (
    "bugun", "ertaga", "indin", "soat", "kerak", "borish", "qilish",
    "ko'rish", "korish", "uchrash", "eslat", "reja", "boshlash",
    "бугун", "эртага", "индин", "соат", "керак", "бориш", "қилиш",
    "учраш", "эслат", "режа",
    "сегодня", "завтра", "послезавтра", "напомни", "нужно", "надо", "встреч", "план",
    "today", "tomorrow", "remind", "need to", "meeting", "plan",
)


def _type_label(tx_type: str, lang: str) -> str:
    return t("type_income" if tx_type == "income" else "type_expense", lang)


def _type_icon(tx_type: str, lang: str, category: str = "") -> str:
    if category in NON_CASH_CATEGORIES:  # an existing debt: neither income nor expense
        return t("icon_debt_record", lang)
    return t("icon_income" if tx_type == "income" else "icon_expense", lang)


def _tx_sign(tx_type: str, category: str) -> str:
    if category in NON_CASH_CATEGORIES:
        return "📋 "
    return "🟢 +" if tx_type == "income" else "🔴 -"


def _format_summary_text(
    summary: BalanceSummary,
    period_label: str,
    today_summary: BalanceSummary | None = None,
    today_iso: str | None = None,
    lang: str = DEFAULT_LANG,
    cycle_start: str | None = None,
    is_today: bool = False,
    today_txs: list[Transaction] | None = None,
) -> str:
    money = lambda amount: format_money(amount, lang)  # noqa: E731
    lines = [
        t("summary_title", lang, period=html.escape(period_label)),
    ]
    if cycle_start:
        lines.append(t("summary_cycle_note", lang, date=html.escape(format_date_display(cycle_start, lang=lang))))
    lines.extend(
        [
            t("summary_income", lang, amount=money(summary.total_income)),
            t("summary_expense", lang, amount=money(summary.total_expense)),
            t("summary_balance", lang, amount=money(summary.balance)),
        ]
    )
    if today_summary is not None and today_summary.total_expense > 0:
        lines.append(
            t("summary_today_expense_line", lang, amount=money(today_summary.total_expense))
        )
    if is_today:
        lines.append(f"\n<b>{t('summary_today_tx_list', lang)}</b>")
        if today_txs:
            ordered = list(reversed(today_txs[:25]))
            for tx in ordered:
                sign = _tx_sign(tx.tx_type, tx.category)
                time_part = tx.created_at[11:16] if len(tx.created_at) >= 16 else ""
                note_part = f" — <i>{html.escape(tx.note)}</i>" if tx.note else ""
                lines.append(
                    f"• {time_part} | {sign}{money(tx.amount)} | "
                    f"{html.escape(i18n.category(tx.category, lang))}{note_part}"
                )
            if len(today_txs) > 25:
                lines.append(t("summary_today_tx_more", lang, extra=len(today_txs) - 25))
        else:
            lines.append(t("summary_no_tx_today", lang))
    if summary.expense_by_category:
        lines.append(f"\n<b>{t('summary_exp_cats', lang)}</b>")
        for cat, amount in summary.expense_by_category[:8]:
            pct = (amount / summary.total_expense * 100) if summary.total_expense > 0 else 0
            lines.append(f"• {html.escape(i18n.category(cat, lang))}: {money(amount)} ({pct:.1f}%)")
    if summary.income_by_category:
        lines.append(f"\n<b>{t('summary_inc_cats', lang)}</b>")
        for cat, amount in summary.income_by_category[:6]:
            pct = (amount / summary.total_income * 100) if summary.total_income > 0 else 0
            lines.append(f"• {html.escape(i18n.category(cat, lang))}: {money(amount)} ({pct:.1f}%)")
    return "\n".join(lines)


def _effective_start(period_key: str, start_iso: str | None, cycle_start: str | None) -> tuple[str | None, str | None]:
    """Apply user's manual cycle start to 'month' and 'today' without hiding history in 'all'/'prev_month'."""
    if not cycle_start or period_key not in ("month", "today"):
        return start_iso, None
    if start_iso is None or cycle_start > start_iso:
        return cycle_start, cycle_start
    return start_iso, None


def _tx_action_buttons(tx_id: int, lang: str) -> list[InlineKeyboardButton]:
    return [
        InlineKeyboardButton(text=t("btn_tx_flip_short", lang), callback_data=f"txflip:{tx_id}"),
        InlineKeyboardButton(text=t("btn_tx_note_short", lang), callback_data=f"txedit:{tx_id}"),
        InlineKeyboardButton(text="🗑", callback_data=f"txdel:{tx_id}"),
    ]


def undo_keyboard(first_id: int, last_id: int, lang: str) -> InlineKeyboardMarkup:
    """A single "Cancel" under a saved message: it removes every entry that message saved."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_cancel", lang), callback_data=f"txundo:{first_id}:{last_id}")]
        ]
    )


async def _add_debt_reminder(
    db: Database, user_id: int, item: ParsedTransactionItem, created_at: str, lang: str
) -> None:
    """Lent money -> remind to collect it; borrowed money -> remind to pay it back."""
    key = "debt_plan_lent" if item.category == "🤝 Qarz berdim" else "debt_plan_borrowed"
    await db.add_plan_returning(
        user_id=user_id,
        plan_date=item.due_at[:10],
        kind="text",
        created_at=created_at,
        category=DEBT_PLAN_CATEGORY,
        text_content=t(key, lang, who=item.note or "—", amount=format_money(item.amount, lang)),
        transcript="",
        telegram_file_id=None,
        event_time=item.due_at[11:16],
        remind_at=item.due_at,
    )


async def _month_balance_line(db: Database, user_id: int, config: Config, lang: str) -> str:
    now = local_now(config.tz)
    start_iso, end_iso, period_label = period_bounds("month", now.date(), lang)
    cycle_start = await db.get_user_cycle_start(user_id)
    eff_start, active_cycle = _effective_start("month", start_iso, cycle_start)
    summary = await db.get_balance_summary(user_id, eff_start, end_iso)
    if active_cycle:
        return t(
            "period_balance_cycle",
            lang,
            date=html.escape(format_date_display(active_cycle, lang=lang)),
            amount=format_money(summary.balance, lang),
        )
    return t("period_balance", lang, period=html.escape(period_label), amount=format_money(summary.balance, lang))


async def save_and_reply_parsed_transactions(
    message: Message,
    db: Database,
    config: Config,
    items: list[ParsedTransactionItem],
    heard_text: str | None = None,
    lang: str = DEFAULT_LANG,
    heard_key: str = "heard",
    reminders: list[PaymentReminder] | None = None,
) -> None:
    """Save one or more parsed transactions and send a clean categorized confirmation.

    `heard_key` labels the recognised text: what was heard in a voice, or read from a photo.
    """
    now = local_now(config.tz)
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")
    user_id = message.from_user.id

    saved_lines: list[str] = []
    saved_ids: list[int] = []
    debt_lines: list[str] = []
    now_minute = now.strftime("%Y-%m-%d %H:%M")
    numbered = len(items) > 1
    cash = [i for i in items if i.category not in NON_CASH_CATEGORIES]
    total_income = sum(i.amount for i in cash if i.tx_type == "income")
    total_expense = sum(i.amount for i in cash if i.tx_type == "expense")
    for n, item in enumerate(items, start=1):
        tx_id = await db.add_transaction(
            user_id=user_id,
            tx_type=item.tx_type,
            amount=item.amount,
            category=item.category,
            note=item.note,
            created_at=created_at,
        )
        saved_ids.append(tx_id)
        note_part = f" — <i>{html.escape(item.note)}</i>" if item.note else ""
        # Several entries are listed in the order they were said, numbered
        saved_lines.append(
            (f"{n}. " if numbered else "")
            + f"{_type_icon(item.tx_type, lang, item.category)}: <b>{format_money(item.amount, lang)}</b> | "
            f"{html.escape(i18n.category(item.category, lang))}{note_part}"
        )
        if item.category in DEBT_CATEGORIES:
            if item.due_at and item.due_at > now_minute:
                await _add_debt_reminder(db, user_id, item, created_at, lang)
                key = "debt_reminder_set_lent" if item.category == "🤝 Qarz berdim" else "debt_reminder_set_borrowed"
                debt_lines.append(
                    t(
                        key,
                        lang,
                        date=html.escape(format_date_display(item.due_at[:10], today=now.date(), lang=lang)),
                        time=item.due_at[11:16],
                        who=html.escape(item.note or "—"),
                    )
                )
            elif not debt_lines:
                debt_lines.append(t("debt_due_hint", lang))

    parts: list[str] = []
    if heard_text:
        parts.append(t(heard_key, lang, text=html.escape(adapt_script_to_user_lang(heard_text, lang))))
    parts.append(t("saved_title", lang))
    parts.extend(saved_lines)
    if numbered:
        parts.append(
            t(
                "saved_totals",
                lang,
                count=len(items),
                income=format_money(total_income, lang),
                expense=format_money(total_expense, lang),
            )
        )
    # "Oylik to'lov 448 ming, 8-yanvargacha to'lashim kerak, eslat": reminders, no money moved
    first_plan_id = None
    for rem in reminders or []:
        what = html.escape(rem.note or t("payment_default_note", lang))
        plan = await db.add_plan_returning(
            user_id=user_id,
            plan_date=rem.due_at[:10],
            kind="text",
            created_at=created_at,
            category=DEBT_PLAN_CATEGORY,
            text_content=t("payment_plan_text", lang, what=rem.note or t("payment_default_note", lang),
                           amount=format_money(rem.amount, lang)),
            event_time=rem.due_at[11:16],
            remind_at=rem.due_at,
            repeat_daily=REPEAT_MONTHLY if rem.monthly else 0,
        )
        first_plan_id = first_plan_id or plan.id
        debt_lines.append(
            t(
                "payment_reminder_set_monthly" if rem.monthly else "payment_reminder_set",
                lang,
                date=html.escape(format_date_display(rem.due_at[:10], today=now.date(), lang=lang)),
                time=rem.due_at[11:16],
                day=rem.due_at[8:10].lstrip("0"),
                what=what,
                amount=format_money(rem.amount, lang),
            )
        )
    if heard_key == "heard" and heard_text and amounts_missing(heard_text):
        # Speech-to-text lost a number: say so instead of hiding that entry inside a note
        debt_lines.append(t("voice_amounts_missing", lang))
    if debt_lines:
        parts.append("")
        parts.extend(debt_lines)
    parts.append("\n" + await _month_balance_line(db, user_id, config, lang))

    if saved_ids:
        markup = undo_keyboard(min(saved_ids), max(saved_ids), lang)
    elif first_plan_id:
        from bot.keyboards import plan_saved_keyboard

        markup = plan_saved_keyboard(first_plan_id, lang)
    else:
        markup = main_menu_keyboard(lang)
    await message.answer("\n".join(parts), reply_markup=markup)


@router.message(Command("kirim"))
@router.message(F.text.in_(BTN_INCOME))
async def start_income(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await state.set_state(FinanceForm.waiting_smart_entry)
    await state.update_data(tx_type="income")
    await message.answer(t("income_prompt", lang), reply_markup=quick_or_manual_keyboard("income", lang))


@router.message(Command("chiqim"))
@router.message(F.text.in_(BTN_EXPENSE))
async def start_expense(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await state.set_state(FinanceForm.waiting_smart_entry)
    await state.update_data(tx_type="expense")
    await message.answer(t("expense_prompt", lang), reply_markup=quick_or_manual_keyboard("expense", lang))


@router.message(
    FinanceForm.waiting_smart_entry,
    (F.text & ~F.text.in_(MAIN_MENU_BUTTONS)) | F.voice | F.audio,
)
async def receive_smart_finance_entry(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    data = await state.get_data()
    forced_type: str = data["tx_type"]
    heard_text: str | None = None
    now = local_now(config.tz)

    if message.voice or message.audio:
        file_id = message.voice.file_id if message.voice else message.audio.file_id
        ext = "voice.ogg" if message.voice else "audio.mp3"
        async with delayed_loading_message(
            bot,
            message.chat.id,
            text=t("loading_voice", lang),
            delay_s=0.35,
            action="typing",
        ):
            result = await analyze_telegram_voice(bot, file_id, ext, config, forced_tx_type=forced_type, now=now)
        if not result:
            await message.answer(t("voice_failed", lang))
            return
        heard_text = result.transcript
        items = result.items
    else:
        items = parse_natural_transactions(message.text.strip(), forced_tx_type=forced_type, now=now)

    if not items:
        await message.answer(t("amount_not_found", lang))
        return

    await state.clear()
    await save_and_reply_parsed_transactions(message, db, config, items, heard_text=heard_text, lang=lang)


@router.callback_query(F.data.startswith("cat_manual:"))
async def open_manual_categories(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    tx_type = callback.data.split(":", 1)[1]
    await state.set_state(FinanceForm.waiting_category)
    await state.update_data(tx_type=tx_type)
    if callback.message:
        await callback.message.edit_text(
            t("choose_category", lang, type=_type_label(tx_type, lang)),
            reply_markup=categories_keyboard(tx_type, lang),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def select_category(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    parts = callback.data.split(":", 2)
    tx_type, idx = parts[1], int(parts[2])
    items = INCOME_CATEGORIES if tx_type == "income" else EXPENSE_CATEGORIES
    if idx < 0 or idx >= len(items):
        await callback.answer(t("category_not_found", lang), show_alert=True)
        return

    category = items[idx]
    await state.set_state(FinanceForm.waiting_amount)
    await state.update_data(tx_type=tx_type, category=category)

    if callback.message:
        await callback.message.edit_text(
            t(
                "category_chosen",
                lang,
                category=html.escape(i18n.category(category, lang)),
                type=_type_label(tx_type, lang),
            )
        )
        await callback.message.answer(
            t("enter_amount", lang), reply_markup=cancel_keyboard(False, lang, allow_back=True)
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat_custom:"))
async def select_custom_category(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    tx_type = callback.data.split(":", 1)[1]
    await state.set_state(FinanceForm.waiting_custom_category)
    await state.update_data(tx_type=tx_type)
    if callback.message:
        await callback.message.edit_text(t("custom_category_ask", lang))
        await callback.message.answer(
            t("custom_category_example", lang), reply_markup=cancel_keyboard(False, lang, allow_back=True)
        )
    await callback.answer()


@router.message(FinanceForm.waiting_custom_category, F.text.in_(BTN_BACK))
@router.message(FinanceForm.waiting_amount, F.text.in_(BTN_BACK))
async def back_to_categories(message: Message, state: FSMContext, lang: str) -> None:
    data = await state.get_data()
    tx_type: str = data.get("tx_type", "expense")
    await state.set_state(FinanceForm.waiting_category)
    await message.answer(
        t("choose_category", lang, type=_type_label(tx_type, lang)),
        reply_markup=categories_keyboard(tx_type, lang),
    )


@router.message(FinanceForm.waiting_custom_category, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_custom_category(message: Message, state: FSMContext, lang: str) -> None:
    category = message.text.strip()
    if len(category) > 60:
        await message.answer(t("custom_category_too_long", lang))
        return
    await state.update_data(category=category)
    await state.set_state(FinanceForm.waiting_amount)
    await message.answer(
        t("custom_category_set", lang, category=html.escape(category)),
        reply_markup=cancel_keyboard(False, lang, allow_back=True),
    )


@router.message(FinanceForm.waiting_amount, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_amount(message: Message, state: FSMContext, lang: str) -> None:
    amount = parse_amount(message.text)
    if amount is None:
        await message.answer(t("amount_invalid", lang))
        return

    await state.update_data(amount=amount)
    await state.set_state(FinanceForm.waiting_note)
    await message.answer(
        t("ask_note", lang, amount=format_money(amount, lang)),
        reply_markup=cancel_keyboard(True, lang),
    )


@router.message(FinanceForm.waiting_note, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_note_and_save(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
) -> None:
    data = await state.get_data()
    tx_type: str = data["tx_type"]
    category: str = data["category"]
    amount: float = float(data["amount"])
    note = "" if message.text in BTN_SKIP else message.text.strip()[:200]

    now = local_now(config.tz)
    user_id = message.from_user.id
    tx_id = await db.add_transaction(
        user_id=user_id,
        tx_type=tx_type,
        amount=amount,
        category=category,
        note=note,
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
    )
    await state.clear()

    saved = t("saved_income" if tx_type == "income" else "saved_expense", lang)
    details = t(
        "saved_details",
        lang,
        category=html.escape(i18n.category(category, lang)),
        amount=format_money(amount, lang),
    )
    note_line = t("note_line", lang, note=html.escape(note)) if note else ""
    balance_line = await _month_balance_line(db, user_id, config, lang)
    await message.answer(
        f"{saved}\n{details}{note_line}\n\n{balance_line}",
        reply_markup=main_menu_keyboard(lang),
    )
    await message.answer(t("tx_saved_actions_hint", lang), reply_markup=undo_keyboard(tx_id, tx_id, lang))


async def _build_balance_report(
    db: Database, user_id: int, period_key: str, today, lang: str
) -> tuple[str, bool]:
    if period_key not in ("today", "month", "prev_month", "all"):
        period_key = "today"
    start_iso, end_iso, label = period_bounds(period_key, today, lang)
    cycle_start = await db.get_user_cycle_start(user_id)
    eff_start, active_cycle = _effective_start(period_key, start_iso, cycle_start)
    today_iso = today.isoformat()
    today_txs: list[Transaction] | None = None
    # Each period shows only its own entries: no "today" line inside the month report
    if period_key == "today":
        today_txs = await db.get_transactions(user_id, eff_start, end_iso)
        summary = summarize_transactions(today_txs)
    else:
        summary = await db.get_balance_summary(user_id, eff_start, end_iso)
    text = _format_summary_text(
        summary,
        label,
        today_summary=None,
        today_iso=today_iso,
        lang=lang,
        cycle_start=active_cycle,
        is_today=(period_key == "today"),
        today_txs=today_txs,
    )
    if period_key == "all":
        debts = await _debts_block(db, user_id, lang)
    else:
        debts = await _debts_block(db, user_id, lang, eff_start, end_iso, label)
    return (f"{text}\n\n{debts}" if debts else text), bool(cycle_start)


async def _debts_block(
    db: Database,
    user_id: int,
    lang: str,
    start_iso: str | None = None,
    end_iso: str | None = None,
    period_label: str | None = None,
) -> str:
    """Who owes me and whom I owe, per person, returns subtracted.

    Without a period: everything still open. With one: only that period's debt entries.
    """
    debts = summarize_debts(await db.get_debt_transactions(user_id, DEBT_ALL_CATEGORIES, start_iso, end_iso))

    def section(title_key: str, rows: list[tuple[str, float]]) -> list[str]:
        if not rows:
            return []
        total = sum(a for _, a in rows)
        out = [t(title_key, lang, total=format_money(total, lang))]
        out += [f"• {html.escape(w)}: <b>{format_money(a, lang)}</b>" for w, a in rows[:15]]
        return out

    lines = section("debts_lent_title", debts.lent) + section("debts_borrowed_title", debts.borrowed)
    if not lines:
        return ""
    title = (
        t("debts_title_period", lang, period=html.escape(period_label))
        if period_label
        else t("debts_title", lang)
    )
    return "\n".join([title] + lines)


@router.message(Command("balans"))
@router.message(F.text.in_(BTN_BALANCE))
async def show_balance(message: Message, state: FSMContext, db: Database, config: Config, lang: str) -> None:
    await state.clear()
    today = local_now(config.tz).date()
    text, has_cycle = await _build_balance_report(db, message.from_user.id, "today", today, lang)
    await message.answer(text, reply_markup=balance_actions_keyboard("today", lang, has_cycle_start=has_cycle))


@router.callback_query(F.data == "bal:new_cycle")
async def cb_new_cycle_prompt(callback: CallbackQuery, lang: str) -> None:
    if callback.message:
        await callback.message.answer(
            t("new_cycle_confirm", lang), reply_markup=new_cycle_confirm_keyboard(lang)
        )
    await callback.answer()


@router.callback_query(F.data == "bal:new_cycle_confirm")
async def cb_new_cycle_confirm(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    now_str = local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S")
    await db.set_user_cycle_start(callback.from_user.id, now_str, now_str)
    if callback.message:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=t("btn_period_today", lang), callback_data="bal:today")],
                [InlineKeyboardButton(text=t("btn_restore_cycle", lang), callback_data="bal:restore_cycle")],
            ]
        )
        await callback.message.edit_text(
            t("new_cycle_done", lang, date=html.escape(format_date_display(now_str, lang=lang))),
            reply_markup=markup,
        )
    await callback.answer(t("new_cycle_toast", lang))


@router.callback_query(F.data == "bal:restore_cycle")
async def cb_restore_cycle(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    now = local_now(config.tz)
    await db.set_user_cycle_start(callback.from_user.id, None, now.strftime("%Y-%m-%d %H:%M:%S"))
    text, has_cycle = await _build_balance_report(db, callback.from_user.id, "today", now.date(), lang)
    if callback.message:
        try:
            await callback.message.edit_text(
                text, reply_markup=balance_actions_keyboard("today", lang, has_cycle_start=has_cycle)
            )
        except TelegramBadRequest:
            pass
    await callback.answer(t("restore_cycle_toast", lang))


@router.callback_query(F.data.startswith("bal:"))
async def cb_balance_period(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    period_key = callback.data.split(":", 1)[1]
    if period_key not in ("today", "month", "prev_month", "all"):
        period_key = "today"
    today = local_now(config.tz).date()
    text, has_cycle = await _build_balance_report(db, callback.from_user.id, period_key, today, lang)
    if callback.message:
        try:
            await callback.message.edit_text(
                text, reply_markup=balance_actions_keyboard(period_key, lang, has_cycle_start=has_cycle)
            )
        except TelegramBadRequest:
            pass  # "message is not modified": same period pressed twice
    await callback.answer()


async def _render_recent_transactions(db: Database, user_id: int, lang: str) -> tuple[str, InlineKeyboardMarkup] | None:
    txs = await db.get_transactions(user_id, limit=10)
    if not txs:
        return None
    lines = [t("recent_title", lang)]
    buttons: list[list[InlineKeyboardButton]] = []
    for idx, tx in enumerate(txs, start=1):
        icon = _tx_sign(tx.tx_type, tx.category)
        note_part = f" ({html.escape(tx.note)})" if tx.note else ""
        date_short = format_date_display(tx.created_at[:10], lang=lang)[:5]
        time_short = tx.created_at[11:16]
        lines.append(
            f"{idx}. {date_short} {time_short} | {icon}{format_money(tx.amount, lang)} | "
            f"{html.escape(i18n.category(tx.category, lang))}{note_part}"
        )
        buttons.append(
            [
                InlineKeyboardButton(text=t("btn_tx_flip", lang, id=idx), callback_data=f"txflip:{tx.id}"),
                InlineKeyboardButton(
                    text=f"🗑 {idx}. ({format_money(tx.amount, lang)})",
                    callback_data=f"txdel:{tx.id}",
                ),
            ]
        )
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data == "tx:recent")
async def cb_recent_transactions(callback: CallbackQuery, db: Database, lang: str) -> None:
    rendered = await _render_recent_transactions(db, callback.from_user.id, lang)
    if not rendered:
        await callback.answer(t("no_transactions", lang), show_alert=True)
        return
    text, markup = rendered
    if callback.message:
        await callback.message.answer(text, reply_markup=markup)
    await callback.answer()


def _is_recent_list_message(callback: CallbackQuery) -> bool:
    markup = getattr(callback.message, "reply_markup", None)
    if not markup or not getattr(markup, "inline_keyboard", None):
        return False
    return len(markup.inline_keyboard) > 4


@router.callback_query(F.data.startswith("txdel:"))
async def cb_delete_tx(callback: CallbackQuery, db: Database, lang: str) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    deleted = await db.delete_transaction(callback.from_user.id, tx_id)
    if not deleted:
        await callback.answer(t("tx_already_deleted", lang), show_alert=True)
        return
    await callback.answer(t("tx_deleted_toast", lang, id=tx_id))
    if callback.message:
        text = t("tx_deleted", lang, id=tx_id)
        try:
            if _is_recent_list_message(callback):
                rendered = await _render_recent_transactions(db, callback.from_user.id, lang)
                if rendered:
                    await callback.message.edit_text(rendered[0], reply_markup=rendered[1])
                else:
                    await callback.message.edit_text(t("no_transactions", lang))
            else:
                await callback.message.edit_text(text)
        except TelegramBadRequest:
            await callback.message.answer(text)


@router.callback_query(F.data.startswith("txundo:"))
async def cb_undo_saved(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    """The single "Cancel" under a saved message: remove all its entries and debt reminders."""
    try:
        _, first_raw, last_raw = callback.data.split(":", 2)
        first_id, last_id = int(first_raw), int(last_raw)
    except ValueError:
        await callback.answer()
        return
    user_id = callback.from_user.id
    first = await db.get_transaction(user_id, first_id)
    if first is None:
        await callback.answer(t("tx_already_deleted", lang), show_alert=True)
        if callback.message:
            try:
                await callback.message.edit_reply_markup(reply_markup=None)
            except TelegramBadRequest:
                pass
        return
    count = await db.delete_transaction_batch(user_id, first_id, last_id, first.created_at)
    await db.delete_plans_created_at(user_id, first.created_at, DEBT_PLAN_CATEGORY)
    await callback.answer(t("tx_undone_toast", lang))
    if callback.message:
        text = t("tx_undone", lang, count=count) + "\n\n" + await _month_balance_line(db, user_id, config, lang)
        try:
            await callback.message.edit_text(text)
        except TelegramBadRequest:
            await callback.message.answer(text)


@router.callback_query(F.data.startswith("txflip:"))
async def cb_flip_tx_type(callback: CallbackQuery, db: Database, config: Config, lang: str) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    target = await db.get_transaction(callback.from_user.id, tx_id)
    if not target:
        await callback.answer(t("tx_not_found", lang), show_alert=True)
        return
    next_type = "expense" if target.tx_type == "income" else "income"
    new_cat = classify_category(next_type, target.note)
    flipped = await db.flip_transaction_type(
        callback.from_user.id,
        tx_id,
        new_category=new_cat,
        current_type=target.tx_type,
    )
    if not flipped:
        await callback.answer(t("tx_flip_failed", lang), show_alert=True)
        return
    label = _type_icon(flipped, lang)
    await callback.answer(t("tx_flipped_toast", lang, id=tx_id, type=label))
    if callback.message:
        if _is_recent_list_message(callback):
            rendered = await _render_recent_transactions(db, callback.from_user.id, lang)
            if rendered:
                try:
                    await callback.message.edit_text(rendered[0], reply_markup=rendered[1])
                    return
                except TelegramBadRequest:
                    pass
        changed = t(
            "tx_flipped",
            lang,
            id=tx_id,
            type=label,
            amount=format_money(target.amount, lang),
            category=html.escape(i18n.category(new_cat, lang)),
        )
        balance_line = await _month_balance_line(db, callback.from_user.id, config, lang)
        try:
            await callback.message.edit_text(
                f"{changed}\n{balance_line}",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[_tx_action_buttons(tx_id, lang)]),
            )
        except TelegramBadRequest:
            await callback.message.answer(f"{changed}\n{balance_line}")


@router.callback_query(F.data.startswith("txedit:"))
async def cb_edit_tx_note(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    await state.set_state(FinanceForm.waiting_edit_note)
    await state.update_data(edit_tx_id=tx_id)
    if callback.message:
        await callback.message.answer(t("tx_edit_ask", lang, id=tx_id), reply_markup=cancel_keyboard(False, lang))
    await callback.answer()


@router.message(FinanceForm.waiting_edit_note, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_tx_note(
    message: Message,
    state: FSMContext,
    db: Database,
    lang: str,
) -> None:
    data = await state.get_data()
    tx_id = int(data["edit_tx_id"])
    new_note = message.text.strip()[:200]
    updated = await db.update_transaction_note(message.from_user.id, tx_id, new_note)
    await state.clear()
    if not updated:
        await message.answer(t("tx_not_found", lang), reply_markup=main_menu_keyboard(lang))
        return
    await message.answer(
        t("tx_note_updated", lang, id=tx_id, note=html.escape(new_note)),
        reply_markup=main_menu_keyboard(lang),
    )


@router.message(Command("excel"))
async def ask_excel_period(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("excel_ask", lang), reply_markup=excel_period_keyboard(lang))


@router.callback_query(F.data.startswith("excel:"))
async def send_excel_report(callback: CallbackQuery, bot: Bot, db: Database, config: Config, lang: str) -> None:
    period_key = callback.data.split(":", 1)[1]
    now = local_now(config.tz)
    start_iso, end_iso, period_label = period_bounds(period_key, now.date(), lang)
    user_id = callback.from_user.id

    chat_id = callback.message.chat.id if callback.message else user_id
    async with delayed_loading_message(
        bot,
        chat_id,
        text=t("loading_excel", lang),
        delay_s=0.35,
        action="upload_document",
    ):
        transactions, plans, debt_txs = await asyncio.gather(
            db.get_transactions(user_id, start_iso, end_iso),
            db.get_plans(user_id, start_date=start_iso, end_date=end_iso),
            # Same period as the rest of the file ("all" = everything still open)
            db.get_debt_transactions(user_id, DEBT_ALL_CATEGORIES, start_iso, end_iso),
        )
        summary = summarize_transactions(transactions)

        user_label = callback.from_user.full_name or callback.from_user.username or str(user_id)
        excel_io = await asyncio.to_thread(
            build_finance_excel,
            user_label,
            period_label,
            summary,
            transactions,
            plans,
            lang,
            summarize_debts(debt_txs),
            debt_txs,
        )

    filename = f"moliya_hisobot_{period_key}_{now.strftime('%Y%m%d_%H%M')}.xlsx"
    doc = BufferedInputFile(excel_io.getvalue(), filename=filename)

    if callback.message:
        await callback.message.answer_document(
            document=doc,
            caption=t(
                "excel_caption",
                lang,
                period=html.escape(period_label),
                income=format_money(summary.total_income, lang),
                expense=format_money(summary.total_expense, lang),
                balance=format_money(summary.balance, lang),
                plans=len(plans),
            ),
        )
    await callback.answer(t("excel_sent_toast", lang))


@router.message(StateFilter(None), F.text, ~F.text.in_(MAIN_MENU_BUTTONS), ~F.text.startswith("/"))
async def freeform_text_handler(message: Message, state: FSMContext, db: Database, config: Config, lang: str) -> None:
    """Detect natural-language finance messages or clear plans; avoid saving casual chat as plans."""
    raw = message.text.strip()
    low = to_old_latin(raw).lower()

    now = local_now(config.tz)
    reminders: list[PaymentReminder] = []
    items = parse_natural_transactions(raw, forced_tx_type=None, now=now, payment_reminders=reminders)
    if items or reminders:
        await save_and_reply_parsed_transactions(message, db, config, items, lang=lang, reminders=reminders)
        return

    # Direct balance questions -> show balance report immediately
    if any(kw in low for kw in _BALANCE_QUERY_WORDS):
        await show_balance(message, state, db, config, lang)
        return

    # Casual greetings, thanks, short unclear text, or questions -> helpful hint (not a fake plan!)
    bare = low.strip(" .,!?;:")
    if (
        bare in _GREETINGS
        or any(bare.startswith(g + " ") for g in ("salom", "assalomu alaykum", "assalom alaykum", "rahmat", "raxmat", "привет", "здравствуйте", "спасибо", "hello", "hi"))
        or raw.endswith("?")
    ):
        await message.answer(t("greeting_hint", lang), reply_markup=main_menu_keyboard(lang))
        return

    parsed_plan = parse_natural_plan(raw, now)
    looks_like_plan = (
        parsed_plan.event_time is not None
        or parsed_plan.category != "📌 Shaxsiy / Boshqa"
        or any(kw in low for kw in _PLAN_HINT_WORDS)
        or len(raw.split()) >= 3
    )
    if not looks_like_plan:
        await message.answer(t("greeting_hint", lang), reply_markup=main_menu_keyboard(lang))
        return

    # Save clear freeform plan text directly as smart categorized plan with 30-min reminder
    plan = await db.add_plan_returning(
        user_id=message.from_user.id,
        plan_date=parsed_plan.plan_date,
        kind="text",
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        category=parsed_plan.category,
        text_content=raw[:1000],
        transcript="",
        telegram_file_id=None,
        event_time=parsed_plan.event_time,
        remind_at=parsed_plan.remind_at,
        repeat_daily=parsed_plan.repeat_daily,
    )
    from bot.handlers.plans import _format_plan_text
    from bot.keyboards import plan_saved_keyboard

    await message.answer(
        t("plan_auto_saved_title", lang) + _format_plan_text(plan, lang, today=now.date()),
        reply_markup=plan_saved_keyboard(plan.id, lang),
    )

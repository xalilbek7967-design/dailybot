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

from bot.config import Config, EXPENSE_CATEGORIES, INCOME_CATEGORIES
from bot.db import BalanceSummary, Database, summarize_transactions
from bot.excel_export import build_finance_excel
from bot.keyboards import (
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
    quick_or_manual_keyboard,
)
from bot.nlp import ParsedTransactionItem, classify_category, parse_natural_plan, parse_natural_transactions
from bot.states import FinanceForm
from bot.utils import delayed_loading_message, format_money, local_now, parse_amount, period_bounds
from bot.voice import analyze_telegram_voice

router = Router()


def _format_summary_text(
    summary: BalanceSummary,
    period_label: str,
    today_summary: BalanceSummary | None = None,
    today_iso: str | None = None,
) -> str:
    lines = [
        f"📊 <b>Moliyaviy hisobot — {html.escape(period_label)}</b>\n",
        f"🟢 Jami kirim: <b>{format_money(summary.total_income)}</b>",
        f"🔴 Jami chiqim: <b>{format_money(summary.total_expense)}</b>",
        f"💼 Qoldiq balans: <b>{format_money(summary.balance)}</b>",
    ]
    exp_source = today_summary if today_summary is not None else summary
    exp_title = (
        f"Chiqimlar (bugun — {html.escape(today_iso)}):"
        if today_summary is not None and today_iso
        else "Chiqimlar (bugun):"
        if today_summary is not None
        else "Chiqimlar (kategoriyalar):"
    )
    if today_summary is not None or exp_source.expense_by_category:
        lines.append(f"\n<b>{exp_title}</b>")
        if exp_source.expense_by_category:
            for cat, amount in exp_source.expense_by_category[:8]:
                pct = (amount / exp_source.total_expense * 100) if exp_source.total_expense > 0 else 0
                lines.append(f"• {html.escape(cat)}: {format_money(amount)} ({pct:.1f}%)")
        else:
            lines.append("• Bugun chiqim yo'q")
    if summary.income_by_category:
        lines.append("\n<b>Kirimlar (kategoriyalar):</b>")
        for cat, amount in summary.income_by_category[:6]:
            pct = (amount / summary.total_income * 100) if summary.total_income > 0 else 0
            lines.append(f"• {html.escape(cat)}: {format_money(amount)} ({pct:.1f}%)")
    return "\n".join(lines)


async def save_and_reply_parsed_transactions(
    message: Message,
    db: Database,
    config: Config,
    items: list[ParsedTransactionItem],
    heard_text: str | None = None,
) -> None:
    """Save one or more parsed transactions and send a clean categorized confirmation."""
    now = local_now(config.tz)
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")
    user_id = message.from_user.id

    saved_lines: list[str] = []
    saved_ids: list[tuple[int, float]] = []
    for item in items:
        tx_id = await db.add_transaction(
            user_id=user_id,
            tx_type=item.tx_type,
            amount=item.amount,
            category=item.category,
            note=item.note,
            created_at=created_at,
        )
        saved_ids.append((tx_id, item.amount))
        icon = "🟢 Kirim" if item.tx_type == "income" else "🔴 Chiqim"
        note_part = f" — <i>{html.escape(item.note)}</i>" if item.note else ""
        saved_lines.append(
            f"{icon}: <b>{format_money(item.amount)}</b> | {html.escape(item.category)}{note_part}"
        )

    start_iso, end_iso, period_label = period_bounds("month", now.date())
    summary = await db.get_balance_summary(user_id, start_iso, end_iso)

    parts: list[str] = []
    if heard_text:
        parts.append(f"🎙 <i>Eshitildi: \"{html.escape(heard_text)}\"</i>\n")
    parts.append("✅ <b>Saqlandi:</b>")
    parts.extend(saved_lines)
    parts.append(f"\n💼 {html.escape(period_label)} qoldig'i: <b>{format_money(summary.balance)}</b>")

    undo_buttons = [
        [
            InlineKeyboardButton(
                text=f"🔄 #{tx_id} Kirim↔Chiqim",
                callback_data=f"txflip:{tx_id}",
            ),
            InlineKeyboardButton(
                text=f"✏️ #{tx_id} izoh",
                callback_data=f"txedit:{tx_id}",
            ),
            InlineKeyboardButton(
                text=f"🗑 #{tx_id}",
                callback_data=f"txdel:{tx_id}",
            ),
        ]
        for tx_id, amt in saved_ids[:4]
    ]
    await message.answer(
        "\n".join(parts),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=undo_buttons) if undo_buttons else main_menu_keyboard(),
    )


@router.message(Command("kirim"))
@router.message(F.text == BTN_INCOME)
async def start_income(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(FinanceForm.waiting_smart_entry)
    await state.update_data(tx_type="income")
    await message.answer(
        "💰 <b>Kirim qo'shish</b>\n"
        "Qancha va qayerdan kirim bo'ldi? <b>Yozing</b> yoki <b>ovozli xabar</b> yuboring:\n"
        "Misol: <code>3mln oylik</code>, <code>500ming avans</code>",
        reply_markup=quick_or_manual_keyboard("income"),
    )


@router.message(Command("chiqim"))
@router.message(F.text == BTN_EXPENSE)
async def start_expense(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(FinanceForm.waiting_smart_entry)
    await state.update_data(tx_type="expense")
    await message.answer(
        "💸 <b>Chiqim qo'shish</b>\n"
        "Qancha va nimaga sarfladingiz? <b>Yozing</b> yoki <b>ovozli xabar</b> yuboring:\n"
        "Misol: <code>50ming taksi</code>, <code>120ming bozorlik, 30ming non</code>",
        reply_markup=quick_or_manual_keyboard("expense"),
    )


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
) -> None:
    data = await state.get_data()
    forced_type: str = data["tx_type"]
    heard_text: str | None = None

    if message.voice or message.audio:
        file_id = message.voice.file_id if message.voice else message.audio.file_id
        ext = "voice.ogg" if message.voice else "audio.mp3"
        async with delayed_loading_message(
            bot,
            message.chat.id,
            text="Ovoz tahlil qilinmoqda...",
            delay_s=0.35,
            action="typing",
        ):
            result = await analyze_telegram_voice(bot, file_id, ext, config, forced_tx_type=forced_type)
        if not result:
            await message.answer(
                "❗️ Ovozli xabarni matnga o'girib bo'lmadi. Iltimos, aniqroq gapiring yoki yozib yuboring."
            )
            return
        heard_text = result.transcript
        items = result.items
    else:
        items = parse_natural_transactions(message.text.strip(), forced_tx_type=forced_type)

    if not items:
        await message.answer(
            "❗️ Summani aniqlay olmadim.\n"
            "Misol: <code>3mln oylik</code> yoki <code>45ming tushlik</code> deb yozing/ayting."
        )
        return

    await state.clear()
    await save_and_reply_parsed_transactions(message, db, config, items, heard_text=heard_text)


@router.callback_query(F.data.startswith("cat_manual:"))
async def open_manual_categories(callback: CallbackQuery, state: FSMContext) -> None:
    tx_type = callback.data.split(":", 1)[1]
    await state.set_state(FinanceForm.waiting_category)
    await state.update_data(tx_type=tx_type)
    title = "Kirim" if tx_type == "income" else "Chiqim"
    if callback.message:
        await callback.message.edit_text(
            f"📂 <b>{title} kategoriyasini tanlang:</b>",
            reply_markup=categories_keyboard(tx_type),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def select_category(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split(":", 2)
    tx_type, idx = parts[1], int(parts[2])
    items = INCOME_CATEGORIES if tx_type == "income" else EXPENSE_CATEGORIES
    if idx < 0 or idx >= len(items):
        await callback.answer("Kategoriya topilmadi.", show_alert=True)
        return

    category = items[idx]
    await state.set_state(FinanceForm.waiting_amount)
    await state.update_data(tx_type=tx_type, category=category)

    title = "Kirim" if tx_type == "income" else "Chiqim"
    if callback.message:
        await callback.message.edit_text(
            f"✅ Tanlandi: <b>{html.escape(category)}</b> ({title})"
        )
        await callback.message.answer(
            "Summani kiriting (masalan: <code>3mln</code>, <code>50ming</code> yoki <code>125000</code>):",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat_custom:"))
async def select_custom_category(callback: CallbackQuery, state: FSMContext) -> None:
    tx_type = callback.data.split(":", 1)[1]
    await state.set_state(FinanceForm.waiting_custom_category)
    await state.update_data(tx_type=tx_type)
    if callback.message:
        await callback.message.edit_text("✍️ Yangi kategoriya nomini yozing:")
        await callback.message.answer(
            "Masalan: <code>Kvartira ijarasi</code> yoki <code>Frilans</code>",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
    await callback.answer()


@router.message(FinanceForm.waiting_custom_category, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_custom_category(message: Message, state: FSMContext) -> None:
    category = message.text.strip()
    if len(category) > 60:
        await message.answer("Kategoriya nomi 60 ta belgidan oshmasin. Qayta kiriting:")
        return
    await state.update_data(category=category)
    await state.set_state(FinanceForm.waiting_amount)
    await message.answer(
        f"✅ Kategoriya: <b>{html.escape(category)}</b>\n"
        "Endi summani kiriting (masalan: <code>3mln</code>, <code>50ming</code>, <code>200000</code>):",
        reply_markup=cancel_keyboard(allow_skip=False),
    )


@router.message(FinanceForm.waiting_amount, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_amount(message: Message, state: FSMContext) -> None:
    amount = parse_amount(message.text)
    if amount is None:
        await message.answer(
            "❗️ Summani tushunmadim. Iltimos, musbat son kiriting.\n"
            "Misollar: <code>3mln</code>, <code>45 ming</code>, <code>150000</code>, <code>1.5mln</code>"
        )
        return

    await state.update_data(amount=amount)
    await state.set_state(FinanceForm.waiting_note)
    await message.answer(
        f"Summa: <b>{format_money(amount)}</b>\n"
        "Qisqacha izoh yozing (ixtiyoriy) yoki <b>O'tkazib yuborish</b> tugmasini bosing:",
        reply_markup=cancel_keyboard(allow_skip=True),
    )


@router.message(FinanceForm.waiting_note, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_note_and_save(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
) -> None:
    data = await state.get_data()
    tx_type: str = data["tx_type"]
    category: str = data["category"]
    amount: float = float(data["amount"])
    note = "" if message.text == BTN_SKIP else message.text.strip()[:200]

    now = local_now(config.tz)
    user_id = message.from_user.id
    await db.add_transaction(
        user_id=user_id,
        tx_type=tx_type,
        amount=amount,
        category=category,
        note=note,
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
    )
    await state.clear()

    start_iso, end_iso, period_label = period_bounds("month", now.date())
    summary = await db.get_balance_summary(user_id, start_iso, end_iso)
    sign_icon = "🟢 Kirim saqlandi" if tx_type == "income" else "🔴 Chiqim saqlandi"
    note_line = f"\n📝 Izoh: {html.escape(note)}" if note else ""

    await message.answer(
        f"{sign_icon}!\n"
        f"📂 Kategoriya: <b>{html.escape(category)}</b>\n"
        f"💵 Summa: <b>{format_money(amount)}</b>"
        f"{note_line}\n\n"
        f"💼 {html.escape(period_label)} qoldig'i: <b>{format_money(summary.balance)}</b>",
        reply_markup=main_menu_keyboard(),
    )


async def _build_balance_report(db: Database, user_id: int, period_key: str, today) -> str:
    start_iso, end_iso, label = period_bounds(period_key, today)
    today_iso = today.isoformat()
    if period_key == "today":
        summary = await db.get_balance_summary(user_id, start_iso, end_iso)
        today_summary = summary
    else:
        summary, today_summary = await asyncio.gather(
            db.get_balance_summary(user_id, start_iso, end_iso),
            db.get_balance_summary(user_id, today_iso, today_iso),
        )
    return _format_summary_text(summary, label, today_summary=today_summary, today_iso=today_iso)


@router.message(Command("balans"))
@router.message(F.text == BTN_BALANCE)
async def show_balance(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    today = local_now(config.tz).date()
    text = await _build_balance_report(db, message.from_user.id, "month", today)
    await message.answer(text, reply_markup=balance_actions_keyboard("month"))


@router.callback_query(F.data.startswith("bal:"))
async def cb_balance_period(callback: CallbackQuery, db: Database, config: Config) -> None:
    period_key = callback.data.split(":", 1)[1]
    today = local_now(config.tz).date()
    text = await _build_balance_report(db, callback.from_user.id, period_key, today)
    if callback.message:
        try:
            await callback.message.edit_text(text, reply_markup=balance_actions_keyboard(period_key))
        except TelegramBadRequest:
            pass  # "message is not modified": same period pressed twice
    await callback.answer()


@router.callback_query(F.data == "tx:recent")
async def cb_recent_transactions(callback: CallbackQuery, db: Database) -> None:
    txs = await db.get_transactions(callback.from_user.id, limit=10)
    if not txs:
        await callback.answer("Hozircha kirim yoki chiqimlar yo'q.", show_alert=True)
        return

    lines = ["🧾 <b>Oxirgi 10 ta amal:</b>\n"]
    buttons: list[list[InlineKeyboardButton]] = []
    for tx in txs:
        icon = "🟢 +" if tx.tx_type == "income" else "🔴 -"
        note_part = f" ({html.escape(tx.note)})" if tx.note else ""
        lines.append(
            f"#{tx.id} | {tx.created_at[:16]} | {icon}{format_money(tx.amount)} | "
            f"{html.escape(tx.category)}{note_part}"
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    text=f"🔄 #{tx.id} Kirim↔Chiqim",
                    callback_data=f"txflip:{tx.id}",
                ),
                InlineKeyboardButton(
                    text=f"🗑 #{tx.id} ({format_money(tx.amount)})",
                    callback_data=f"txdel:{tx.id}",
                ),
            ]
        )

    if callback.message:
        await callback.message.answer(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("txdel:"))
async def cb_delete_tx(callback: CallbackQuery, db: Database) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    deleted = await db.delete_transaction(callback.from_user.id, tx_id)
    if not deleted:
        await callback.answer("Amal allaqachon o'chirilgan.", show_alert=True)
        return
    await callback.answer(f"#{tx_id} o'chirildi!")
    if callback.message:
        await callback.message.answer(f"🗑 #{tx_id} raqamli amal o'chirildi.")


@router.callback_query(F.data.startswith("txflip:"))
async def cb_flip_tx_type(callback: CallbackQuery, db: Database, config: Config) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    target = await db.get_transaction(callback.from_user.id, tx_id)
    if not target:
        await callback.answer("Amal topilmadi.", show_alert=True)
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
        await callback.answer("O'zgartirib bo'lmadi.", show_alert=True)
        return
    now = local_now(config.tz)
    start_iso, end_iso, period_label = period_bounds("month", now.date())
    summary = await db.get_balance_summary(callback.from_user.id, start_iso, end_iso)
    label = "🟢 Kirim" if flipped == "income" else "🔴 Chiqim"
    await callback.answer(f"#{tx_id} -> {label} ga o'zgartirildi!")
    if callback.message:
        await callback.message.answer(
            f"🔄 #{tx_id} o'zgartirildi: {label} (<b>{format_money(target.amount)}</b>, {html.escape(new_cat)})\n"
            f"💼 {html.escape(period_label)} qoldig'i: <b>{format_money(summary.balance)}</b>"
        )


@router.callback_query(F.data.startswith("txedit:"))
async def cb_edit_tx_note(callback: CallbackQuery, state: FSMContext) -> None:
    tx_id = int(callback.data.split(":", 1)[1])
    await state.set_state(FinanceForm.waiting_edit_note)
    await state.update_data(edit_tx_id=tx_id)
    if callback.message:
        await callback.message.answer(
            f"✏️ #{tx_id} uchun to'g'ri izoh / ismni yozing (masalan: <code>Mirjaloldan</code>):",
            reply_markup=cancel_keyboard(allow_skip=False),
        )
    await callback.answer()


@router.message(FinanceForm.waiting_edit_note, F.text, ~F.text.in_(MAIN_MENU_BUTTONS))
async def receive_edited_tx_note(
    message: Message,
    state: FSMContext,
    db: Database,
) -> None:
    data = await state.get_data()
    tx_id = int(data["edit_tx_id"])
    new_note = message.text.strip()[:200]
    updated = await db.update_transaction_note(message.from_user.id, tx_id, new_note)
    await state.clear()
    if not updated:
        await message.answer("Amal topilmadi.", reply_markup=main_menu_keyboard())
        return
    await message.answer(
        f"✅ #{tx_id} izohi yangilandi: <b>{html.escape(new_note)}</b>",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("excel"))
async def ask_excel_period(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "📥 <b>Excel hisobot yuklab olish</b>\nQaysi davr uchun Excel fayl tayyorlay?",
        reply_markup=excel_period_keyboard(),
    )


@router.callback_query(F.data.startswith("excel:"))
async def send_excel_report(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    period_key = callback.data.split(":", 1)[1]
    now = local_now(config.tz)
    start_iso, end_iso, period_label = period_bounds(period_key, now.date())
    user_id = callback.from_user.id

    chat_id = callback.message.chat.id if callback.message else user_id
    async with delayed_loading_message(
        bot,
        chat_id,
        text="Excel hisobot tayyorlanmoqda...",
        delay_s=0.35,
        action="upload_document",
    ):
        transactions, plans = await asyncio.gather(
            db.get_transactions(user_id, start_iso, end_iso),
            db.get_plans(user_id, start_date=start_iso, end_date=end_iso),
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
        )

    filename = f"moliya_hisobot_{period_key}_{now.strftime('%Y%m%d_%H%M')}.xlsx"
    doc = BufferedInputFile(excel_io.getvalue(), filename=filename)

    if callback.message:
        await callback.message.answer_document(
            document=doc,
            caption=(
                f"📊 <b>{html.escape(period_label)}</b> uchun Excel hisobot tayyor!\n"
                f"🟢 Kirim: <b>{format_money(summary.total_income)}</b>\n"
                f"🔴 Chiqim: <b>{format_money(summary.total_expense)}</b>\n"
                f"💼 Qoldiq: <b>{format_money(summary.balance)}</b>\n"
                f"📝 Rejalar soni: <b>{len(plans)}</b> ta"
            ),
        )
    await callback.answer("Excel fayl yuborildi!")


@router.message(StateFilter(None), F.text, ~F.text.in_(MAIN_MENU_BUTTONS), ~F.text.startswith("/"))
async def freeform_text_handler(message: Message, db: Database, config: Config) -> None:
    """Detect natural-language finance messages anywhere in chat and auto-categorize them."""
    items = parse_natural_transactions(message.text, forced_tx_type=None)
    if items:
        await save_and_reply_parsed_transactions(message, db, config, items)
        return

    # If user just typed a greeting, give a short hint; otherwise offer saving as today's plan?
    low = message.text.strip().lower()
    if low in {
        "salom", "assalomu alaykum", "rahmat", "ok", "yaxshi", "xo'p", "xop",
        "салом", "ассалому алайкум", "раҳмат", "рахмат", "ок", "яхши", "хўп", "хоп",
        "привет", "здравствуйте", "спасибо", "хорошо", "ладно", "понял",
    }:
        await message.answer(
            "Salom! 👋 Kirim/chiqim yozishingiz (masalan: <code>3mln oylik kirim</code> yoki <code>50ming taksi</code>) "
            "yoki ovozli xabar yuborishingiz mumkin.",
            reply_markup=main_menu_keyboard(),
        )
        return

    # Save non-finance freeform text directly as smart categorized plan with 30-min reminder
    now = local_now(config.tz)
    parsed_plan = parse_natural_plan(message.text, now)
    plan = await db.add_plan_returning(
        user_id=message.from_user.id,
        plan_date=parsed_plan.plan_date,
        kind="text",
        created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        category=parsed_plan.category,
        text_content=message.text.strip()[:1000],
        transcript="",
        telegram_file_id=None,
        event_time=parsed_plan.event_time,
        remind_at=parsed_plan.remind_at,
    )
    from bot.handlers.plans import _format_plan_text
    from bot.keyboards import plan_item_keyboard

    await message.answer(
        "📝 <b>Reja avtomatik saqlandi!</b>\n" + _format_plan_text(plan),
        reply_markup=plan_item_keyboard(plan),
    )

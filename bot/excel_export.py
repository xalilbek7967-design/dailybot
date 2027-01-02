from __future__ import annotations

from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from bot.config import NON_CASH_CATEGORIES
from bot.db import BalanceSummary, DailyPlan, Transaction, UserRecord
from bot.debts import DebtSummary
from bot.i18n import DEFAULT_LANG, i18n, t

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1F4E78")
_SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="1F4E78")
_INCOME_FILL = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
_EXPENSE_FILL = PatternFill(start_color="FFEBEE", end_color="FFEBEE", fill_type="solid")
_DONE_FILL = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
_PENDING_FILL = PatternFill(start_color="FFF8E1", end_color="FFF8E1", fill_type="solid")
_TOTAL_FILL = PatternFill(start_color="EDF2F7", end_color="EDF2F7", fill_type="solid")

_THIN_BORDER = Border(
    left=Side(style="thin", color="D0D7DE"),
    right=Side(style="thin", color="D0D7DE"),
    top=Side(style="thin", color="D0D7DE"),
    bottom=Side(style="thin", color="D0D7DE"),
)


def _money_format(lang: str) -> str:
    return '#,##0" ' + t("money_suffix", lang) + '"'


def _style_header_row(ws, row_idx: int, col_count: int) -> None:
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _THIN_BORDER
    ws.row_dimensions[row_idx].height = 24


def _auto_fit_columns(ws, min_width: int = 12, max_width: int = 44) -> None:
    for column_cells in ws.columns:
        col_idx = column_cells[0].column
        max_len = 0
        for cell in column_cells:
            val = "" if cell.value is None else str(cell.value)
            if val.startswith("="):
                continue
            max_len = max(max_len, len(val))
        ws.column_dimensions[get_column_letter(col_idx)].width = max(
            min_width, min(max_len + 4, max_width)
        )


def _write_category_table(
    ws,
    start_row: int,
    title: str,
    rows: list[tuple[str, float]],
    total_amount: float,
    lang: str,
) -> int:
    money_format = _money_format(lang)
    ws.cell(row=start_row, column=1, value=title).font = _SECTION_FONT
    header_row = start_row + 1
    headers = [
        t("xl_category", lang),
        t("xl_amount_col", lang, cur=t("money_suffix", lang)),
        t("xl_share", lang),
    ]
    for col, text in enumerate(headers, start=1):
        ws.cell(row=header_row, column=col, value=text)
    _style_header_row(ws, header_row, 3)

    curr = header_row + 1
    if not rows:
        ws.cell(row=curr, column=1, value=t("xl_no_data", lang)).border = _THIN_BORDER
        ws.cell(row=curr, column=2, value=0).number_format = money_format
        ws.cell(row=curr, column=2).border = _THIN_BORDER
        ws.cell(row=curr, column=3, value=0).number_format = "0.0%"
        ws.cell(row=curr, column=3).border = _THIN_BORDER
        return curr + 1

    for category, amount in rows:
        c1 = ws.cell(row=curr, column=1, value=i18n.category(category, lang))
        c2 = ws.cell(row=curr, column=2, value=round(amount, 2))
        share = (amount / total_amount) if total_amount > 0 else 0
        c3 = ws.cell(row=curr, column=3, value=round(share, 4))

        c2.number_format = money_format
        c3.number_format = "0.0%"
        for c in (c1, c2, c3):
            c.border = _THIN_BORDER
        curr += 1

    return curr


def _write_debts_sheet(ws, debts: DebtSummary, debt_txs: list[Transaction], lang: str) -> None:
    """Per person who owes me / whom I owe, then every lend, borrow and return entry."""
    money_format = _money_format(lang)
    ws["A1"] = t("xl_sheet_debts", lang)
    ws["A1"].font = _TITLE_FONT
    row = 3
    for title, rows, fill in (
        (t("xl_debts_owed_to_me", lang), debts.lent, _INCOME_FILL),
        (t("xl_debts_i_owe", lang), debts.borrowed, _EXPENSE_FILL),
    ):
        ws.cell(row=row, column=1, value=title).font = _SECTION_FONT
        row += 1
        ws.cell(row=row, column=1, value=t("xl_debt_person", lang))
        ws.cell(row=row, column=2, value=t("xl_amount_col", lang, cur=t("money_suffix", lang)))
        _style_header_row(ws, row, 2)
        row += 1
        if not rows:
            ws.cell(row=row, column=1, value=t("xl_no_data", lang)).border = _THIN_BORDER
            row += 1
        for who, amount in rows:
            c1 = ws.cell(row=row, column=1, value=who)
            c2 = ws.cell(row=row, column=2, value=amount)
            c2.number_format = money_format
            for c in (c1, c2):
                c.fill = fill
                c.border = _THIN_BORDER
            row += 1
        total = ws.cell(row=row, column=2, value=sum(a for _, a in rows))
        total.number_format = money_format
        total.font = Font(bold=True)
        ws.cell(row=row, column=1, value=t("xl_total", lang)).font = Font(bold=True)
        row += 2

    ws.cell(row=row, column=1, value=t("xl_debt_history", lang)).font = _SECTION_FONT
    row += 1
    headers = [t("xl_datetime", lang), t("xl_category", lang), t("xl_amount", lang), t("xl_note", lang)]
    for col, header in enumerate(headers, start=1):
        ws.cell(row=row, column=col, value=header)
    _style_header_row(ws, row, len(headers))
    for tx in debt_txs:
        row += 1
        values = [tx.created_at, i18n.category(tx.category, lang), round(tx.amount, 2), tx.note or "-"]
        for col, val in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=val)
            cell.border = _THIN_BORDER
            cell.fill = _INCOME_FILL if tx.tx_type == "income" else _EXPENSE_FILL
            if col == 3:
                cell.number_format = money_format
    _auto_fit_columns(ws, min_width=14, max_width=44)


def build_finance_excel(
    user_label: str,
    period_label: str,
    summary: BalanceSummary,
    transactions: list[Transaction],
    plans: list[DailyPlan],
    lang: str = DEFAULT_LANG,
    debts: DebtSummary | None = None,
    debt_transactions: list[Transaction] | None = None,
) -> BytesIO:
    """Create a multi-sheet formatted Excel workbook with finance, debts and daily plan data."""
    money_format = _money_format(lang)
    wb = Workbook()

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = t("xl_sheet_summary", lang)
    ws_sum["A1"] = t("xl_title", lang)
    ws_sum["A1"].font = _TITLE_FONT
    ws_sum["A2"] = t("xl_user", lang, user=user_label)
    ws_sum["A3"] = t("xl_period", lang, period=period_label)

    ws_sum["A5"] = t("xl_metric", lang)
    ws_sum["B5"] = t("xl_value", lang)
    _style_header_row(ws_sum, 5, 2)

    kpi_rows = [
        (t("xl_total_income", lang), summary.total_income, _INCOME_FILL),
        (t("xl_total_expense", lang), summary.total_expense, _EXPENSE_FILL),
        (t("xl_balance", lang), summary.balance, _TOTAL_FILL),
    ]
    if debts is not None:
        # Dashboard: how much others must return to me, and how much I must return
        kpi_rows += [
            (t("xl_debts_owed_to_me", lang), debts.total_lent, _INCOME_FILL),
            (t("xl_debts_i_owe", lang), debts.total_borrowed, _EXPENSE_FILL),
        ]
    for offset, (label, val, fill) in enumerate(kpi_rows, start=6):
        c_lbl = ws_sum.cell(row=offset, column=1, value=label)
        c_val = ws_sum.cell(row=offset, column=2, value=round(val, 2))
        c_lbl.font = Font(name="Calibri", size=11, bold=True)
        c_val.font = Font(name="Calibri", size=11, bold=True)
        c_val.number_format = money_format
        c_lbl.fill = fill
        c_val.fill = fill
        c_lbl.border = _THIN_BORDER
        c_val.border = _THIN_BORDER

    next_row = _write_category_table(
        ws_sum, 7 + len(kpi_rows), t("xl_expense_by_cat", lang), summary.expense_by_category, summary.total_expense, lang
    )
    _write_category_table(
        ws_sum, next_row + 1, t("xl_income_by_cat", lang), summary.income_by_category, summary.total_income, lang
    )
    _auto_fit_columns(ws_sum, min_width=16, max_width=40)

    # Sheet 2: Transactions
    ws_tx = wb.create_sheet(t("xl_sheet_tx", lang))
    tx_headers = [
        "#",
        t("xl_datetime", lang),
        t("xl_type", lang),
        t("xl_category", lang),
        t("xl_amount", lang),
        t("xl_note", lang),
    ]
    for col, header in enumerate(tx_headers, start=1):
        ws_tx.cell(row=1, column=col, value=header)
    _style_header_row(ws_tx, 1, len(tx_headers))
    ws_tx.freeze_panes = "A2"

    # Sort chronologically for clean Excel ledger reading
    # Existing debts ("kreditim bor") are on the debts sheet, not in the money ledger
    sorted_tx = sorted(
        (tx for tx in transactions if tx.category not in NON_CASH_CATEGORIES), key=lambda tx: (tx.created_at, tx.id)
    )
    for idx, tx in enumerate(sorted_tx, start=1):
        row_idx = idx + 1
        tx_label = t("type_income" if tx.tx_type == "income" else "type_expense", lang)
        row_fill = _INCOME_FILL if tx.tx_type == "income" else _EXPENSE_FILL
        signed_amount = tx.amount if tx.tx_type == "income" else -tx.amount

        values = [
            idx,
            tx.created_at,
            tx_label,
            i18n.category(tx.category, lang),
            round(signed_amount, 2),
            tx.note or "-",
        ]
        for col, val in enumerate(values, start=1):
            cell = ws_tx.cell(row=row_idx, column=col, value=val)
            cell.fill = row_fill
            cell.border = _THIN_BORDER
            if col == 1:
                cell.alignment = Alignment(horizontal="center")
            elif col == 5:
                cell.number_format = money_format

    if sorted_tx:
        total_row = len(sorted_tx) + 2
        ws_tx.cell(row=total_row, column=4, value=t("xl_total_balance", lang)).font = Font(bold=True)
        total_cell = ws_tx.cell(row=total_row, column=5, value=f"=SUM(E2:E{total_row - 1})")
        total_cell.font = Font(bold=True)
        total_cell.number_format = money_format
        for col in range(1, len(tx_headers) + 1):
            c = ws_tx.cell(row=total_row, column=col)
            c.fill = _TOTAL_FILL
            c.border = _THIN_BORDER

    ws_tx.auto_filter.ref = f"A1:F{max(1, len(sorted_tx) + 1)}"
    _auto_fit_columns(ws_tx, min_width=12, max_width=44)

    if debts is not None:
        _write_debts_sheet(wb.create_sheet(t("xl_sheet_debts", lang)), debts, debt_transactions or [], lang)

    # Sheet: Daily Plans
    ws_plans = wb.create_sheet(t("xl_sheet_plans", lang))
    plan_headers = [
        "#",
        t("xl_plan_date", lang),
        t("xl_event_time", lang),
        t("xl_category", lang),
        t("xl_type", lang),
        t("xl_content", lang),
        t("xl_remind_time", lang),
        t("xl_status", lang),
    ]
    for col, header in enumerate(plan_headers, start=1):
        ws_plans.cell(row=1, column=col, value=header)
    _style_header_row(ws_plans, 1, len(plan_headers))
    ws_plans.freeze_panes = "A2"

    kind_labels = {
        "text": t("xl_kind_text", lang),
        "voice": t("xl_kind_voice", lang),
        "audio": t("xl_kind_audio", lang),
    }
    for idx, plan in enumerate(plans, start=1):
        row_idx = idx + 1
        content = plan.text_content or plan.transcript or t("xl_voice_placeholder", lang)
        if plan.text_content and plan.transcript:
            content = t("xl_content_with_transcript", lang, text=plan.text_content, transcript=plan.transcript)
        status_label = t("xl_done", lang) if plan.is_done else t("xl_pending", lang)
        row_fill = _DONE_FILL if plan.is_done else _PENDING_FILL

        values = [
            idx,
            plan.plan_date,
            plan.event_time or "-",
            i18n.category(plan.category, lang),
            kind_labels.get(plan.kind, plan.kind),
            content,
            plan.remind_at or "-",
            status_label,
        ]
        for col, val in enumerate(values, start=1):
            cell = ws_plans.cell(row=row_idx, column=col, value=val)
            cell.fill = row_fill
            cell.border = _THIN_BORDER
            if col in (1, 2, 3, 7, 8):
                cell.alignment = Alignment(horizontal="center")

    ws_plans.auto_filter.ref = f"A1:H{max(1, len(plans) + 1)}"
    _auto_fit_columns(ws_plans, min_width=12, max_width=50)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


_LANG_NAMES = {"uz_latn": "O'zbek (lotin)", "uz_cyrl": "O'zbek (kirill)", "ru": "Rus", "en": "Ingliz"}


def build_users_excel(users: list[UserRecord], generated_at: str) -> BytesIO:
    """Admin export: every bot user with the name and phone given at registration."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Foydalanuvchilar"
    headers = [
        "#",
        "Telegram ID",
        "Ism familiya",
        "Telefon",
        "Username",
        "Telegram ismi",
        "Bot tili",
        "Botga kirgan",
        "Ro'yxatdan o'tgan",
    ]
    for col, header in enumerate(headers, start=1):
        ws.cell(row=1, column=col, value=header)
    _style_header_row(ws, 1, len(headers))
    ws.freeze_panes = "A2"

    for idx, u in enumerate(users, start=1):
        registered = bool(u.phone)
        values = [
            idx,
            u.user_id,
            u.reg_name or "-",
            u.phone or "-",
            f"@{u.username}" if u.username else "-",
            u.full_name or "-",
            _LANG_NAMES.get(u.lang, u.lang or "-"),
            u.created_at or "-",
            u.registered_at or "ro'yxatdan o'tmagan",
        ]
        for col, val in enumerate(values, start=1):
            cell = ws.cell(row=idx + 1, column=col, value=val)
            cell.fill = _DONE_FILL if registered else _PENDING_FILL
            cell.border = _THIN_BORDER
            if col in (1, 2):
                cell.alignment = Alignment(horizontal="center")
            if col == 2:
                cell.number_format = "0"  # keep long Telegram IDs readable, not 1.23E+09

    ws.auto_filter.ref = f"A1:I{max(1, len(users) + 1)}"
    # Fit the table first so the long summary line below does not widen column A
    _auto_fit_columns(ws, min_width=10, max_width=40)

    summary_row = len(users) + 3
    registered_count = sum(1 for u in users if u.phone)
    ws.cell(row=summary_row, column=1, value=f"Jami: {len(users)} ta, ro'yxatdan o'tgan: {registered_count} ta").font = (
        Font(bold=True)
    )
    ws.cell(row=summary_row + 1, column=1, value=f"Yuklab olingan: {generated_at}")

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output

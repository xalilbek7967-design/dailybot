from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES
from bot.db import DailyPlan
from bot.i18n import DEFAULT_LANG, SUPPORTED_LANGUAGES, i18n, t

# Reply-keyboard buttons in every language: a user's old keyboard may still show
# another language right after switching, so handlers match all variants.
BTN_INCOME = i18n.variants("btn_income")
BTN_EXPENSE = i18n.variants("btn_expense")
BTN_BALANCE = i18n.variants("btn_balance")
BTN_PLANS = i18n.variants("btn_plans")
BTN_CANCEL = i18n.variants("btn_cancel")
BTN_SKIP = i18n.variants("btn_skip")
BTN_HELP = i18n.variants("btn_help")
BTN_LANG = i18n.variants("btn_lang")
BTN_SUPPORT_END = i18n.variants("btn_support_end")

MAIN_MENU_BUTTONS: frozenset[str] = frozenset().union(
    BTN_INCOME,
    BTN_EXPENSE,
    BTN_BALANCE,
    BTN_PLANS,
    BTN_CANCEL,
    BTN_HELP,
    BTN_LANG,
    BTN_SUPPORT_END,
)


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"lang:{code}")]
            for code, label in SUPPORTED_LANGUAGES.items()
        ]
    )


def main_menu_keyboard(lang: str = DEFAULT_LANG) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t("btn_income", lang)), KeyboardButton(text=t("btn_expense", lang))],
            [KeyboardButton(text=t("btn_balance", lang)), KeyboardButton(text=t("btn_plans", lang))],
            [KeyboardButton(text=t("btn_help", lang)), KeyboardButton(text=t("btn_lang", lang))],
        ],
        resize_keyboard=True,
    )


def support_chat_keyboard(lang: str = DEFAULT_LANG) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t("btn_support_end", lang))]],
        resize_keyboard=True,
    )


def help_keyboard(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_operator", lang), callback_data="support:start")]
        ]
    )


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Yangilash", callback_data="adm:stats")],
            [InlineKeyboardButton(text="📢 Hammaga xabar yuborish", callback_data="adm:bc")],
            [InlineKeyboardButton(text="📋 Ro'yxatni kanalga yuborish", callback_data="adm:list")],
        ]
    )


def cancel_keyboard(allow_skip: bool = False, lang: str = DEFAULT_LANG) -> ReplyKeyboardMarkup:
    rows: list[list[KeyboardButton]] = []
    if allow_skip:
        rows.append([KeyboardButton(text=t("btn_skip", lang))])
    rows.append([KeyboardButton(text=t("btn_cancel", lang))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def inline_cancel_button(lang: str = DEFAULT_LANG) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=t("btn_cancel", lang), callback_data="flow:cancel")


def quick_or_manual_keyboard(tx_type: str, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=t("btn_manual_category", lang),
                    callback_data=f"cat_manual:{tx_type}",
                )
            ],
            [inline_cancel_button(lang)],
        ]
    )


def categories_keyboard(tx_type: str, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    items = INCOME_CATEGORIES if tx_type == "income" else EXPENSE_CATEGORIES
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(items), 2):
        pair = items[i : i + 2]
        rows.append(
            [
                InlineKeyboardButton(
                    text=i18n.category(label, lang),
                    callback_data=f"cat:{tx_type}:{i + idx}",
                )
                for idx, label in enumerate(pair)
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=t("btn_custom_category", lang),
                callback_data=f"cat_custom:{tx_type}",
            )
        ]
    )
    rows.append([inline_cancel_button(lang)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def balance_actions_keyboard(period_key: str = "month", lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_period_month", lang), callback_data="bal:month"),
                InlineKeyboardButton(text=t("btn_period_today", lang), callback_data="bal:today"),
            ],
            [
                InlineKeyboardButton(text=t("btn_period_30", lang), callback_data="bal:30days"),
                InlineKeyboardButton(text=t("btn_period_all", lang), callback_data="bal:all"),
            ],
            [
                InlineKeyboardButton(text=t("btn_recent", lang), callback_data="tx:recent"),
                InlineKeyboardButton(
                    text=t("btn_excel", lang),
                    callback_data=f"excel:{period_key}",
                ),
            ],
        ]
    )


def excel_period_keyboard(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_period_month", lang), callback_data="excel:month"),
                InlineKeyboardButton(text=t("btn_period_today", lang), callback_data="excel:today"),
            ],
            [
                InlineKeyboardButton(text=t("btn_period_30", lang), callback_data="excel:30days"),
                InlineKeyboardButton(text=t("btn_period_all", lang), callback_data="excel:all"),
            ],
        ]
    )


def plans_filter_keyboard(today_iso: str, tomorrow_iso: str, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_period_today", lang), callback_data=f"pview:{today_iso}"),
                InlineKeyboardButton(text=t("btn_plans_tomorrow", lang), callback_data=f"pview:{tomorrow_iso}"),
                InlineKeyboardButton(text=t("btn_plans_all", lang), callback_data="pview:all"),
            ],
            [InlineKeyboardButton(text=t("btn_plan_new", lang), callback_data="pnew:start")],
        ]
    )


def plan_item_keyboard(plan: DailyPlan, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    done_text = t("btn_plan_undone", lang) if plan.is_done else t("btn_plan_done", lang)
    row1 = [
        InlineKeyboardButton(text=done_text, callback_data=f"ptoggle:{plan.id}"),
        InlineKeyboardButton(text=t("btn_plan_remind", lang), callback_data=f"premind:{plan.id}"),
        InlineKeyboardButton(text=t("btn_plan_edit", lang), callback_data=f"pedit:{plan.id}"),
        InlineKeyboardButton(text="🗑", callback_data=f"pdel:{plan.id}"),
    ]
    rows = [row1]
    if plan.telegram_file_id:
        rows.append(
            [InlineKeyboardButton(text=t("btn_plan_play", lang), callback_data=f"pplay:{plan.id}")]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def reminder_quick_keyboard(plan_id: int, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_plan_done", lang), callback_data=f"ptoggle:{plan_id}"),
                InlineKeyboardButton(text=t("btn_snooze", lang), callback_data=f"psnooze:{plan_id}:15"),
            ]
        ]
    )

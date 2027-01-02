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
BTN_BACK = i18n.variants("btn_back")
BTN_HELP = i18n.variants("btn_help")
BTN_LANG = i18n.variants("btn_lang")
BTN_SUPPORT_END = i18n.variants("btn_support_end")

MAIN_MENU_BUTTONS: frozenset[str] = frozenset().union(
    BTN_INCOME,
    BTN_EXPENSE,
    BTN_BALANCE,
    BTN_PLANS,
    BTN_CANCEL,
    BTN_BACK,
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


def sub_required_keyboard(channel_url: str, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_sub_channel", lang), url=channel_url)],
            [InlineKeyboardButton(text=t("btn_check_sub", lang), callback_data="sub:check")],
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


def phone_request_keyboard(lang: str = DEFAULT_LANG) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t("btn_send_phone", lang), request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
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
            [InlineKeyboardButton(text="📥 Foydalanuvchilar (Excel)", callback_data="adm:users_xlsx")],
        ]
    )


def cancel_keyboard(
    allow_skip: bool = False,
    lang: str = DEFAULT_LANG,
    allow_back: bool = False,
) -> ReplyKeyboardMarkup:
    rows: list[list[KeyboardButton]] = []
    if allow_skip:
        rows.append([KeyboardButton(text=t("btn_skip", lang))])
    bottom_row: list[KeyboardButton] = []
    if allow_back:
        bottom_row.append(KeyboardButton(text=t("btn_back", lang)))
    bottom_row.append(KeyboardButton(text=t("btn_cancel", lang)))
    rows.append(bottom_row)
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


def _period_btn_text(key: str, active_key: str, label_key: str, lang: str) -> str:
    text = t(label_key, lang)
    return f"✅ {text}" if key == active_key else text


def balance_actions_keyboard(
    period_key: str = "today",
    lang: str = DEFAULT_LANG,
    has_cycle_start: bool = False,
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=_period_btn_text("today", period_key, "btn_period_today", lang),
                callback_data="bal:today",
            ),
            InlineKeyboardButton(
                text=_period_btn_text("month", period_key, "btn_period_month", lang),
                callback_data="bal:month",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_period_btn_text("prev_month", period_key, "btn_period_prev_month", lang),
                callback_data="bal:prev_month",
            ),
            InlineKeyboardButton(
                text=_period_btn_text("all", period_key, "btn_period_all", lang),
                callback_data="bal:all",
            ),
        ],
        [
            InlineKeyboardButton(text=t("btn_recent", lang), callback_data="tx:recent"),
            InlineKeyboardButton(
                text=t("btn_excel", lang),
                callback_data=f"excel:{period_key}",
            ),
        ],
        [
            InlineKeyboardButton(
                text=t("btn_new_cycle", lang),
                callback_data="bal:new_cycle",
            ),
        ],
    ]
    if has_cycle_start:
        rows.append(
            [InlineKeyboardButton(text=t("btn_restore_cycle", lang), callback_data="bal:restore_cycle")]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def new_cycle_confirm_keyboard(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_excel_backup_first", lang), callback_data="excel:all")],
            [InlineKeyboardButton(text=t("btn_new_cycle_yes", lang), callback_data="bal:new_cycle_confirm")],
            [inline_cancel_button(lang)],
        ]
    )


def reset_options_keyboard(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_excel_backup_first", lang), callback_data="excel:all")],
            [InlineKeyboardButton(text=t("btn_reset_tx_only", lang), callback_data="reset:tx")],
            [InlineKeyboardButton(text=t("btn_reset_done_plans", lang), callback_data="reset:done_plans")],
            [InlineKeyboardButton(text=t("btn_reset_yes", lang), callback_data="reset:confirm")],
            [inline_cancel_button(lang)],
        ]
    )


def excel_period_keyboard(lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=t("btn_period_today", lang), callback_data="excel:today"),
                InlineKeyboardButton(text=t("btn_period_month", lang), callback_data="excel:month"),
            ],
            [
                InlineKeyboardButton(text=t("btn_period_prev_month", lang), callback_data="excel:prev_month"),
                InlineKeyboardButton(text=t("btn_period_all", lang), callback_data="excel:all"),
            ],
        ]
    )


def plans_filter_keyboard(
    today_iso: str,
    tomorrow_iso: str,
    lang: str = DEFAULT_LANG,
    overdue_count: int = 0,
    done_count: int = 0,
    digest_enabled: bool = False,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text=t("btn_period_today", lang), callback_data=f"pview:{today_iso}"),
            InlineKeyboardButton(text=t("btn_plans_tomorrow", lang), callback_data=f"pview:{tomorrow_iso}"),
            InlineKeyboardButton(text=t("btn_plans_all", lang), callback_data="pview:all"),
        ],
        [InlineKeyboardButton(text=t("btn_plan_new", lang), callback_data="pnew:start")],
    ]
    if overdue_count > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("btn_move_overdue", lang, count=overdue_count),
                    callback_data="pmove:overdue",
                )
            ]
        )
    if done_count > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=t("btn_clean_done", lang, count=done_count),
                    callback_data="pclean:done",
                )
            ]
        )
    digest_key = "btn_digest_on" if digest_enabled else "btn_digest_off"
    rows.append([InlineKeyboardButton(text=t(digest_key, lang), callback_data="pdigest:toggle")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def plan_saved_keyboard(plan_id: int, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    """Under a just-saved plan: only "Cancel", same as under a saved income/expense."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t("btn_cancel", lang), callback_data=f"pdel:{plan_id}")]]
    )


def plans_batch_keyboard(first_id: int, last_id: int, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    """Under several plans saved at once (from a photo): one "Cancel" for all of them."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_cancel", lang), callback_data=f"pundo:{first_id}:{last_id}")]
        ]
    )


def plan_item_keyboard(plan: DailyPlan, lang: str = DEFAULT_LANG) -> InlineKeyboardMarkup:
    """A plan in the list: mark it done, or cancel it."""
    done_text = t("btn_plan_undone", lang) if plan.is_done else t("btn_plan_done", lang)
    rows = [
        [
            InlineKeyboardButton(text=done_text, callback_data=f"ptoggle:{plan.id}"),
            InlineKeyboardButton(text=t("btn_cancel", lang), callback_data=f"pdel:{plan.id}"),
        ],
    ]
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

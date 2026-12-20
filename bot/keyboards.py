from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES
from bot.db import DailyPlan

BTN_INCOME = "💰 Kirim"
BTN_EXPENSE = "💸 Chiqim"
BTN_BALANCE = "📊 Balans va Hisobot"
BTN_PLANS = "📝 Kunlik rejalar"
BTN_CANCEL = "❌ Bekor qilish"
BTN_SKIP = "⏭ O'tkazib yuborish"
BTN_HELP = "ℹ️ Yordam"
BTN_SUPPORT_END = "✅ Suhbatni yakunlash"

MAIN_MENU_BUTTONS: frozenset[str] = frozenset(
    {
        BTN_INCOME,
        BTN_EXPENSE,
        BTN_BALANCE,
        BTN_PLANS,
        BTN_CANCEL,
        BTN_HELP,
        BTN_SUPPORT_END,
    }
)


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_INCOME), KeyboardButton(text=BTN_EXPENSE)],
            [KeyboardButton(text=BTN_BALANCE), KeyboardButton(text=BTN_PLANS)],
            [KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
    )


def support_chat_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_SUPPORT_END)]],
        resize_keyboard=True,
    )


def help_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👨‍💼 Operator bilan bog'lanish", callback_data="support:start")]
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


def cancel_keyboard(allow_skip: bool = False) -> ReplyKeyboardMarkup:
    rows: list[list[KeyboardButton]] = []
    if allow_skip:
        rows.append([KeyboardButton(text=BTN_SKIP)])
    rows.append([KeyboardButton(text=BTN_CANCEL)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def quick_or_manual_keyboard(tx_type: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📂 Kategoriyani qo'lda tanlash",
                    callback_data=f"cat_manual:{tx_type}",
                )
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="flow:cancel")],
        ]
    )


def categories_keyboard(tx_type: str) -> InlineKeyboardMarkup:
    items = INCOME_CATEGORIES if tx_type == "income" else EXPENSE_CATEGORIES
    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(items), 2):
        pair = items[i : i + 2]
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"cat:{tx_type}:{i + idx}",
                )
                for idx, label in enumerate(pair)
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Boshqa (qo'lda yozish)",
                callback_data=f"cat_custom:{tx_type}",
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="❌ Bekor qilish", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def balance_actions_keyboard(period_key: str = "month") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Shu oy", callback_data="bal:month"),
                InlineKeyboardButton(text="📆 Bugun", callback_data="bal:today"),
            ],
            [
                InlineKeyboardButton(text="🗓 Oxirgi 30 kun", callback_data="bal:30days"),
                InlineKeyboardButton(text="📁 Barchasi", callback_data="bal:all"),
            ],
            [
                InlineKeyboardButton(text="🧾 Oxirgi amallar", callback_data="tx:recent"),
                InlineKeyboardButton(
                    text="📥 Excel yuklab olish",
                    callback_data=f"excel:{period_key}",
                ),
            ],
        ]
    )


def excel_period_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Shu oy", callback_data="excel:month"),
                InlineKeyboardButton(text="📆 Bugun", callback_data="excel:today"),
            ],
            [
                InlineKeyboardButton(text="🗓 Oxirgi 30 kun", callback_data="excel:30days"),
                InlineKeyboardButton(text="📁 Barcha davr", callback_data="excel:all"),
            ],
        ]
    )


def plan_date_keyboard(today_iso: str, tomorrow_iso: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=f"📆 Bugun ({today_iso})", callback_data=f"pdate:{today_iso}"),
                InlineKeyboardButton(text=f"🌅 Ertaga ({tomorrow_iso})", callback_data=f"pdate:{tomorrow_iso}"),
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="flow:cancel")],
        ]
    )


def plans_filter_keyboard(today_iso: str, tomorrow_iso: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📆 Bugun", callback_data=f"pview:{today_iso}"),
                InlineKeyboardButton(text="🌅 Ertaga", callback_data=f"pview:{tomorrow_iso}"),
                InlineKeyboardButton(text="📋 Barchasi", callback_data="pview:all"),
            ],
            [InlineKeyboardButton(text="➕ Yangi reja qo'shish", callback_data="pnew:start")],
        ]
    )


def plan_item_keyboard(plan: DailyPlan) -> InlineKeyboardMarkup:
    done_text = "↩️ Bajarilmadi" if plan.is_done else "✅ Bajarildi"
    row1 = [
        InlineKeyboardButton(text=done_text, callback_data=f"ptoggle:{plan.id}"),
        InlineKeyboardButton(text="⏰ Eslatma", callback_data=f"premind:{plan.id}"),
        InlineKeyboardButton(text="✏️ Tahrir", callback_data=f"pedit:{plan.id}"),
        InlineKeyboardButton(text="🗑", callback_data=f"pdel:{plan.id}"),
    ]
    rows = [row1]
    if plan.telegram_file_id:
        rows.append(
            [InlineKeyboardButton(text="🎧 Ovoz/Audioni eshitish", callback_data=f"pplay:{plan.id}")]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def reminder_quick_keyboard(plan_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Bajarildi", callback_data=f"ptoggle:{plan_id}"),
                InlineKeyboardButton(text="⏰ +15 daqiqa", callback_data=f"psnooze:{plan_id}:15"),
            ]
        ]
    )

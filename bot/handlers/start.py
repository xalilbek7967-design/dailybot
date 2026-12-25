from __future__ import annotations

import html
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import Config
from bot.db import Database
from bot.keyboards import BTN_CANCEL, BTN_HELP, help_keyboard, main_menu_keyboard
from bot.utils import local_now

router = Router()

HELP_TEXT = (
    "<b>🤖 Shaxsiy Moliya va Kunlik Rejalar Boti</b>\n\n"
    "<b>1. Kategoriya tanlamasdan tezkor Kirim / Chiqim (yozma yoki audio):</b>\n"
    "• Chatga to'g'ridan-to'g'ri yozing yoki <b>ovozli xabar</b> yuboring — bot o'zi avtomatik kategoriyaga ajratadi:\n"
    "  <code>3mln oylik kirim</code>\n"
    "  <code>50ming taksiga chiqim</code>\n"
    "  <code>120ming bozorlik, 30ming non</code>\n"
    "• Yoki <b>💰 Kirim</b> / <b>💸 Chiqim</b> tugmasini bosing.\n\n"
    "<b>2. Balans va Excel hisobot:</b>\n"
    "• <b>📊 Balans va Hisobot</b> bo'limida kunlik/oylik qoldiqni ko'rasiz va shu yerdan <b>📥 Excel yuklab olish</b> tugmasi bilan <code>.xlsx</code> faylni olasiz.\n\n"
    "<b>3. Aqlli Kunlik Rejalar (Yozma va Ovozli):</b>\n"
    "• Shunchaki yozing yoki <b>ovozli xabar</b> yuboring — kategoriya, sana, vaqt va <b>30 daqiqa oldingi eslatma</b> avtomatik belgilanadi:\n"
    "  <code>Bugun 15:00 da ofisda bo'lishim kerak</code>\n"
    "  <code>Ertaga soat 10:00 da Anvar bilan ko'rishishim kerak</code>\n"
    "• <b>📝 Kunlik rejalar</b> bo'limida bugungi/ertangi rejalarni ko'rish va ✅ bajarildi deb belgilash mumkin.\n\n"
    "<b>4. 0 dan boshlash:</b>\n"
    "• Barcha eski kirim-chiqim va rejalarni tozalash uchun <code>/reset</code> buyrug'ini yuboring."
)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    user_ensured: bool = False,
) -> None:
    await state.clear()
    user = message.from_user
    if user and not user_ensured:
        await db.ensure_user(
            user_id=user.id,
            full_name=user.full_name or "",
            username=user.username or "",
            created_at=local_now(config.tz).strftime("%Y-%m-%d %H:%M:%S"),
        )
    name = html.escape(user.first_name) if user and user.first_name else "Do'stim"
    await message.answer(
        f"Assalomu alaykum, <b>{name}</b>! 👋\n\n"
        "Kategoriya tanlab o'tirmasdan ham bemalol <b>yozma</b> yoki <b>ovozli xabar</b> yuborishingiz mumkin:\n"
        "• <code>3mln oylik kirim</code>\n"
        "• <code>50ming taksiga chiqim</code>\n"
        "• Yoki kunlik rejangizni yozing / ovozda ayting — o'zi avtomatik ajratib saqlaydi!",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("help"))
@router.message(F.text == BTN_HELP)
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        HELP_TEXT + "\n\n<b>5. Savol yoki muammo bo'lsa:</b>\n• Pastdagi tugma orqali operatorga yozing 👇",
        reply_markup=help_keyboard(),
    )


@router.message(Command("cancel"))
@router.message(F.text == BTN_CANCEL)
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Amal bekor qilindi.", reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "flow:cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        try:
            await callback.message.edit_text("Amal bekor qilindi.")
        except TelegramBadRequest:
            # Message has no text (media) or is too old to edit: just drop the buttons
            await callback.message.answer("Amal bekor qilindi.", reply_markup=main_menu_keyboard())
    await callback.answer()


@router.message(Command("reset"))
async def cmd_reset(message: Message, state: FSMContext) -> None:
    await state.clear()
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Ha, hammasini o'chirib 0 dan boshlash",
                    callback_data="reset:confirm",
                )
            ],
            [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="flow:cancel")],
        ]
    )
    await message.answer(
        "⚠️ <b>Diqqat!</b>\n"
        "Barcha saqlangan <b>kirim-chiqimlar</b> va <b>kunlik rejalar</b> o'chiriladi va hisob 0 dan boshlanadi.\n"
        "Tasdiqlaysizmi?",
        reply_markup=markup,
    )


@router.callback_query(F.data == "reset:confirm")
async def cb_reset_confirm(callback: CallbackQuery, state: FSMContext, db: Database) -> None:
    await state.clear()
    tx_count, plan_count = await db.clear_user_data(callback.from_user.id)
    if callback.message:
        await callback.message.edit_text(
            f"🧹 <b>Baza 0 ga tozalandi!</b>\n"
            f"• O'chirilgan kirim-chiqimlar: <b>{tx_count}</b> ta\n"
            f"• O'chirilgan rejalar: <b>{plan_count}</b> ta\n\n"
            "Endi bemalol <code>/start</code> bosib yangidan boshlashingiz mumkin."
        )
    await callback.answer("Tozalandi!")

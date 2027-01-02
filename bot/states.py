from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class FinanceForm(StatesGroup):
    waiting_smart_entry = State()
    waiting_category = State()
    waiting_custom_category = State()
    waiting_amount = State()
    waiting_note = State()
    waiting_edit_note = State()


class PlanForm(StatesGroup):
    waiting_date = State()
    waiting_content = State()
    waiting_reminder = State()


class AdminForm(StatesGroup):
    waiting_broadcast = State()
    confirm_broadcast = State()
    replying = State()


class SupportForm(StatesGroup):
    chatting = State()


class RegistrationForm(StatesGroup):
    waiting_name = State()
    waiting_phone = State()


class ReminderEditForm(StatesGroup):
    waiting_time = State()
    waiting_edit_text = State()

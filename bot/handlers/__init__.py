from __future__ import annotations

from aiogram import Router

from bot.handlers.admin import router as admin_router
from bot.handlers.finance import router as finance_router
from bot.handlers.plans import router as plans_router
from bot.handlers.start import router as start_router


def setup_routers() -> Router:
    root = Router()
    # Admin/support first: its handlers only fire in their own states or for admin replies
    root.include_router(admin_router)
    root.include_router(start_router)
    root.include_router(finance_router)
    root.include_router(plans_router)
    return root

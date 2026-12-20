from __future__ import annotations

from aiogram import Router

from bot.handlers.finance import router as finance_router
from bot.handlers.plans import router as plans_router
from bot.handlers.start import router as start_router


def setup_routers() -> Router:
    root = Router()
    root.include_router(start_router)
    root.include_router(finance_router)
    root.include_router(plans_router)
    return root

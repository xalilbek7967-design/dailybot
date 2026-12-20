from __future__ import annotations

import pytest

from bot.handlers.admin import router as admin_router
from bot.handlers.finance import router as finance_router
from bot.handlers.plans import router as plans_router
from bot.handlers.start import router as start_router


@pytest.fixture(autouse=True)
def _detach_routers():
    """aiogram routers are module-level and may be attached to one parent only.

    Several tests build their own Dispatcher, so detach them between tests.
    """
    yield
    for r in (admin_router, start_router, finance_router, plans_router):
        parent = r.parent_router
        if parent is not None and r in parent.sub_routers:
            parent.sub_routers.remove(r)
        r._parent_router = None

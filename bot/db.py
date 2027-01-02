from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Sequence

import aiosqlite

from bot.config import NON_CASH_CATEGORIES

DEFAULT_PLAN_CATEGORY = "📌 Shaxsiy / Boshqa"
# daily_plans.repeat_daily: 0 = once, 1 = every day, 2 = every month (same day and time)
REPEAT_DAILY = 1
REPEAT_MONTHLY = 2


def _next_day_iso(iso_date: str) -> str:
    """Convert 'YYYY-MM-DD' to the following day so range checks can use indexed `<`."""
    try:
        return (date.fromisoformat(iso_date) + timedelta(days=1)).isoformat()
    except ValueError:
        return f"{iso_date}\uffff"


_SQLITE_SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    lang TEXT,
    cycle_start TEXT,
    daily_digest INTEGER NOT NULL DEFAULT 0,
    reg_name TEXT,
    phone TEXT,
    registered_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_users_created_at
    ON users (created_at);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    tx_type TEXT NOT NULL CHECK (tx_type IN ('income', 'expense')),
    amount REAL NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tx_user_date
    ON transactions (user_id, created_at);

CREATE INDEX IF NOT EXISTS idx_tx_created_at
    ON transactions (created_at);

CREATE TABLE IF NOT EXISTS daily_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    plan_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('text', 'voice', 'audio')),
    category TEXT NOT NULL DEFAULT '📌 Shaxsiy / Boshqa',
    text_content TEXT NOT NULL DEFAULT '',
    transcript TEXT NOT NULL DEFAULT '',
    telegram_file_id TEXT,
    event_time TEXT,
    remind_at TEXT,
    reminded INTEGER NOT NULL DEFAULT 0,
    is_done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    repeat_daily INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_plans_user_date
    ON daily_plans (user_id, plan_date);

CREATE INDEX IF NOT EXISTS idx_plans_reminders
    ON daily_plans (reminded, remind_at);

CREATE INDEX IF NOT EXISTS idx_plans_due
    ON daily_plans (reminded, is_done, remind_at);

CREATE INDEX IF NOT EXISTS idx_plans_created_at
    ON daily_plans (created_at);

CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# PostgreSQL schema (Supabase). Telegram user IDs exceed 32 bits, so BIGINT is required.
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS {s}.users (
    user_id BIGINT PRIMARY KEY,
    full_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    lang TEXT,
    cycle_start TEXT,
    daily_digest INTEGER NOT NULL DEFAULT 0,
    reg_name TEXT,
    phone TEXT,
    registered_at TEXT
);

ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS lang TEXT;
ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS cycle_start TEXT;
ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS daily_digest INTEGER NOT NULL DEFAULT 0;
ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS reg_name TEXT;
ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS phone TEXT;
ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS registered_at TEXT;

CREATE INDEX IF NOT EXISTS idx_users_created_at
    ON {s}.users (created_at);

CREATE TABLE IF NOT EXISTS {s}.transactions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    tx_type TEXT NOT NULL CHECK (tx_type IN ('income', 'expense')),
    amount DOUBLE PRECISION NOT NULL CHECK (amount > 0),
    category TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tx_user_date
    ON {s}.transactions (user_id, created_at);

CREATE INDEX IF NOT EXISTS idx_tx_created_at
    ON {s}.transactions (created_at);

CREATE TABLE IF NOT EXISTS {s}.daily_plans (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    plan_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('text', 'voice', 'audio')),
    category TEXT NOT NULL DEFAULT '📌 Shaxsiy / Boshqa',
    text_content TEXT NOT NULL DEFAULT '',
    transcript TEXT NOT NULL DEFAULT '',
    telegram_file_id TEXT,
    event_time TEXT,
    remind_at TEXT,
    reminded INTEGER NOT NULL DEFAULT 0,
    is_done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    repeat_daily INTEGER NOT NULL DEFAULT 0
);

ALTER TABLE {s}.daily_plans ADD COLUMN IF NOT EXISTS repeat_daily INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_plans_user_date
    ON {s}.daily_plans (user_id, plan_date);

CREATE INDEX IF NOT EXISTS idx_plans_reminders
    ON {s}.daily_plans (reminded, remind_at);

CREATE INDEX IF NOT EXISTS idx_plans_due
    ON {s}.daily_plans (reminded, is_done, remind_at);

CREATE INDEX IF NOT EXISTS idx_plans_created_at
    ON {s}.daily_plans (created_at);

CREATE TABLE IF NOT EXISTS {s}.bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_TABLE_RE = re.compile(r"\b(users|transactions|daily_plans|bot_settings)\b")


@dataclass(frozen=True)
class Transaction:
    id: int
    user_id: int
    tx_type: str
    amount: float
    category: str
    note: str
    created_at: str


@dataclass(frozen=True)
class DailyPlan:
    id: int
    user_id: int
    plan_date: str
    kind: str
    category: str
    text_content: str
    transcript: str
    telegram_file_id: str | None
    event_time: str | None
    remind_at: str | None
    reminded: bool
    is_done: bool
    created_at: str
    repeat_daily: int = 0  # 0 once, REPEAT_DAILY, REPEAT_MONTHLY


@dataclass(frozen=True)
class UserRecord:
    user_id: int
    full_name: str
    username: str
    created_at: str
    lang: str
    reg_name: str
    phone: str
    registered_at: str


@dataclass(frozen=True)
class BalanceSummary:
    total_income: float
    total_expense: float
    balance: float
    income_by_category: list[tuple[str, float]]
    expense_by_category: list[tuple[str, float]]


def summarize_transactions(transactions: Sequence[Transaction]) -> BalanceSummary:
    """Compute BalanceSummary in memory from already-fetched transactions (zero DB queries)."""
    income_totals: dict[str, float] = {}
    expense_totals: dict[str, float] = {}
    total_income = 0.0
    total_expense = 0.0
    for tx in transactions:
        if tx.category in NON_CASH_CATEGORIES:  # existing debts, no money moved
            continue
        if tx.tx_type == "income":
            total_income += tx.amount
            income_totals[tx.category] = income_totals.get(tx.category, 0.0) + tx.amount
        else:
            total_expense += tx.amount
            expense_totals[tx.category] = expense_totals.get(tx.category, 0.0) + tx.amount
    return BalanceSummary(
        total_income=total_income,
        total_expense=total_expense,
        balance=total_income - total_expense,
        income_by_category=sorted(income_totals.items(), key=lambda x: x[1], reverse=True),
        expense_by_category=sorted(expense_totals.items(), key=lambda x: x[1], reverse=True),
    )


class _SqliteBackend:
    """Persistent aiosqlite connection in WAL mode (avoids opening a thread/FD per query)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.db_path, timeout=5.0)
        try:
            await conn.execute("PRAGMA journal_mode = WAL;")
            await conn.execute("PRAGMA synchronous = NORMAL;")
            await conn.execute("PRAGMA busy_timeout = 5000;")
            await conn.execute("PRAGMA cache_size = -16000;")
            await conn.execute("PRAGMA temp_store = MEMORY;")
            await conn.execute("PRAGMA foreign_keys = ON;")
            # Migrate existing databases missing new daily_plans columns BEFORE creating indexes on them
            cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='daily_plans'")
            has_plans = await cursor.fetchone() is not None
            if has_plans:
                cursor = await conn.execute("PRAGMA table_info(daily_plans)")
                cols = {row[1] for row in await cursor.fetchall()}
                if "category" not in cols:
                    await conn.execute(
                        "ALTER TABLE daily_plans ADD COLUMN category TEXT NOT NULL DEFAULT '📌 Shaxsiy / Boshqa'"
                    )
                if "event_time" not in cols:
                    await conn.execute("ALTER TABLE daily_plans ADD COLUMN event_time TEXT")
                if "repeat_daily" not in cols:
                    await conn.execute(
                        "ALTER TABLE daily_plans ADD COLUMN repeat_daily INTEGER NOT NULL DEFAULT 0"
                    )
            cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
            if await cursor.fetchone() is not None:
                cursor = await conn.execute("PRAGMA table_info(users)")
                user_cols = {row[1] for row in await cursor.fetchall()}
                if "lang" not in user_cols:
                    await conn.execute("ALTER TABLE users ADD COLUMN lang TEXT")
                if "cycle_start" not in user_cols:
                    await conn.execute("ALTER TABLE users ADD COLUMN cycle_start TEXT")
                if "daily_digest" not in user_cols:
                    await conn.execute("ALTER TABLE users ADD COLUMN daily_digest INTEGER NOT NULL DEFAULT 0")
                for col in ("reg_name", "phone", "registered_at"):
                    if col not in user_cols:
                        await conn.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")
            await conn.executescript(_SQLITE_SCHEMA)
            await conn.commit()
        except Exception:
            await conn.close()
            raise
        self._conn = conn

    async def _require_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            await self.init()
        assert self._conn is not None
        return self._conn

    async def close(self) -> None:
        async with self._lock:
            if self._conn is not None:
                await self._conn.close()
                self._conn = None

    async def fetchall(self, query: str, params: Sequence[Any] = ()) -> list[tuple]:
        async with self._lock:
            conn = await self._require_conn()
            async with conn.execute(query, tuple(params)) as cursor:
                return [tuple(r) for r in await cursor.fetchall()]

    async def fetchone(self, query: str, params: Sequence[Any] = ()) -> tuple | None:
        async with self._lock:
            conn = await self._require_conn()
            async with conn.execute(query, tuple(params)) as cursor:
                row = await cursor.fetchone()
                return tuple(row) if row else None

    async def execute(self, query: str, params: Sequence[Any] = ()) -> int:
        """Run a write statement and return the affected row count."""
        async with self._lock:
            conn = await self._require_conn()
            async with conn.execute(query, tuple(params)) as cursor:
                rowcount = cursor.rowcount
            await conn.commit()
            return rowcount

    async def insert(self, query: str, params: Sequence[Any] = ()) -> int:
        """Run an INSERT and return the new row ID."""
        async with self._lock:
            conn = await self._require_conn()
            async with conn.execute(query, tuple(params)) as cursor:
                last_id = int(cursor.lastrowid)
            await conn.commit()
            return last_id

    async def ensure_user(
        self,
        user_id: int,
        full_name: str,
        username: str,
        created_at: str,
    ) -> bool:
        """Atomic upsert inside the SQLite lock; skips write if metadata is unchanged."""
        async with self._lock:
            conn = await self._require_conn()
            async with conn.execute(
                "SELECT full_name, username FROM users WHERE user_id = ?",
                (user_id,),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                await conn.execute(
                    "INSERT INTO users (user_id, full_name, username, created_at) VALUES (?, ?, ?, ?)",
                    (user_id, full_name, username, created_at),
                )
                await conn.commit()
                return True
            if (row[0] or "") != full_name or (row[1] or "") != username:
                await conn.execute(
                    "UPDATE users SET full_name = ?, username = ? WHERE user_id = ?",
                    (full_name, username, user_id),
                )
                await conn.commit()
            return False


class _PostgresBackend:
    """asyncpg pool for Supabase. Queries are written with '?' and converted to $1, $2..."""

    def __init__(self, dsn: str, schema: str) -> None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError(f"Noto'g'ri DB_SCHEMA nomi: {schema!r}")
        self.dsn = dsn
        self.schema = schema
        self.pool = None

    def _sql(self, query: str) -> str:
        counter = 0

        def _repl(_m: re.Match) -> str:
            nonlocal counter
            counter += 1
            return f"${counter}"

        query = re.sub(r"\?", _repl, query)
        # Schema-qualify table names (works with any Supabase pooler mode, unlike search_path)
        return _TABLE_RE.sub(lambda m: f"{self.schema}.{m.group(1)}", query)

    async def init(self) -> None:
        import asyncpg

        # statement_cache_size=0 keeps it compatible with Supabase's transaction pooler (port 6543)
        self.pool = await asyncpg.create_pool(
            self.dsn, min_size=1, max_size=5, statement_cache_size=0, command_timeout=30
        )
        async with self.pool.acquire() as conn:
            await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {self.schema}")
            await conn.execute(POSTGRES_SCHEMA.format(s=self.schema))

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()

    async def fetchall(self, query: str, params: Sequence[Any] = ()) -> list[tuple]:
        rows = await self.pool.fetch(self._sql(query), *params)
        return [tuple(r) for r in rows]

    async def fetchone(self, query: str, params: Sequence[Any] = ()) -> tuple | None:
        row = await self.pool.fetchrow(self._sql(query), *params)
        return tuple(row) if row else None

    async def execute(self, query: str, params: Sequence[Any] = ()) -> int:
        status = await self.pool.execute(self._sql(query), *params)
        # asyncpg returns e.g. "DELETE 3" / "UPDATE 1"
        try:
            return int(status.rsplit(" ", 1)[-1])
        except ValueError:
            return 0

    async def insert(self, query: str, params: Sequence[Any] = ()) -> int:
        value = await self.pool.fetchval(self._sql(query) + " RETURNING id", *params)
        return int(value)

    async def ensure_user(
        self,
        user_id: int,
        full_name: str,
        username: str,
        created_at: str,
    ) -> bool:
        """Single atomic round-trip upsert; xmax = 0 is true only on INSERT."""
        is_new = await self.pool.fetchval(
            self._sql(
                """
                INSERT INTO users (user_id, full_name, username, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    full_name = excluded.full_name,
                    username = excluded.username
                RETURNING (xmax = 0)
                """
            ),
            user_id,
            full_name,
            username,
            created_at,
        )
        return bool(is_new)


class Database:
    """Async data access layer for finances and daily plans (SQLite locally, PostgreSQL on server)."""

    def __init__(
        self,
        db_path: Path,
        database_url: str | None = None,
        schema: str = "public",
    ) -> None:
        self.db_path = db_path
        self.is_postgres = bool(database_url)
        self._settings_cache: dict[str, str | None] = {}
        self._lang_cache: dict[int, str | None] = {}
        self._cycle_cache: dict[int, str | None] = {}
        self._registered_cache: set[int] = set()
        self._b: _SqliteBackend | _PostgresBackend = (
            _PostgresBackend(database_url, schema) if database_url else _SqliteBackend(db_path)
        )

    async def init(self) -> None:
        """Create database tables if they do not exist."""
        await self._b.init()

    async def close(self) -> None:
        await self._b.close()

    async def ensure_user(
        self,
        user_id: int,
        full_name: str,
        username: str,
        created_at: str,
    ) -> bool:
        """Insert or update user metadata. Returns True if the user is new."""
        return await self._b.ensure_user(user_id, full_name, username, created_at)

    async def get_user_lang(self, user_id: int) -> str | None:
        """Language the user picked (None if never chosen). Cached: read on every update."""
        if user_id in self._lang_cache:
            return self._lang_cache[user_id]
        row = await self._b.fetchone("SELECT lang FROM users WHERE user_id = ?", (user_id,))
        lang = str(row[0]) if row and row[0] else None
        self._lang_cache[user_id] = lang
        return lang

    async def set_user_lang(self, user_id: int, lang: str, created_at: str) -> None:
        await self._b.execute(
            """
            INSERT INTO users (user_id, created_at, lang) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET lang = excluded.lang
            """,
            (user_id, created_at, lang),
        )
        self._lang_cache[user_id] = lang

    async def get_user_cycle_start(self, user_id: int) -> str | None:
        """Timestamp when user started a new balance cycle (None = calendar month)."""
        if user_id in self._cycle_cache:
            return self._cycle_cache[user_id]
        row = await self._b.fetchone("SELECT cycle_start FROM users WHERE user_id = ?", (user_id,))
        val = str(row[0]) if row and row[0] else None
        self._cycle_cache[user_id] = val
        return val

    async def set_user_cycle_start(self, user_id: int, cycle_start: str | None, created_at: str) -> None:
        await self._b.execute(
            """
            INSERT INTO users (user_id, created_at, cycle_start) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET cycle_start = excluded.cycle_start
            """,
            (user_id, created_at, cycle_start),
        )
        self._cycle_cache[user_id] = cycle_start

    async def get_user_daily_digest(self, user_id: int) -> bool:
        row = await self._b.fetchone("SELECT daily_digest FROM users WHERE user_id = ?", (user_id,))
        return bool(row and row[0])

    async def set_user_daily_digest(self, user_id: int, enabled: bool, created_at: str) -> None:
        await self._b.execute(
            """
            INSERT INTO users (user_id, created_at, daily_digest) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET daily_digest = excluded.daily_digest
            """,
            (user_id, created_at, 1 if enabled else 0),
        )

    async def get_user_ids_with_transactions_on(self, day_iso: str) -> list[int]:
        """Everyone who saved at least one income/expense on this day (evening report)."""
        rows = await self._b.fetchall(
            "SELECT DISTINCT user_id FROM transactions WHERE created_at >= ? AND created_at < ?",
            (day_iso, _next_day_iso(day_iso)),
        )
        return sorted(int(r[0]) for r in rows)

    async def get_digest_user_ids(self) -> list[int]:
        rows = await self._b.fetchall("SELECT user_id FROM users WHERE daily_digest = 1")
        return [int(r[0]) for r in rows]

    async def get_setting(self, key: str) -> str | None:
        if key in self._settings_cache:
            return self._settings_cache[key]
        row = await self._b.fetchone("SELECT value FROM bot_settings WHERE key = ?", (key,))
        val = str(row[0]) if row else None
        self._settings_cache[key] = val
        return val

    async def set_setting(self, key: str, value: str) -> None:
        await self._b.execute(
            """
            INSERT INTO bot_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._settings_cache[key] = value

    async def get_all_users(self) -> list[tuple[int, str, str, str]]:
        """(user_id, full_name, username, created_at), oldest first."""
        rows = await self._b.fetchall(
            "SELECT user_id, full_name, username, created_at FROM users ORDER BY created_at ASC"
        )
        return [(int(r[0]), str(r[1] or ""), str(r[2] or ""), str(r[3])) for r in rows]

    async def is_user_registered(self, user_id: int) -> bool:
        """True once the user gave name + phone. Cached: read on every update."""
        if user_id in self._registered_cache:
            return True
        row = await self._b.fetchone("SELECT phone FROM users WHERE user_id = ?", (user_id,))
        if row and row[0]:
            self._registered_cache.add(user_id)
            return True
        return False

    async def set_user_registration(self, user_id: int, reg_name: str, phone: str, registered_at: str) -> None:
        await self._b.execute(
            """
            INSERT INTO users (user_id, created_at, reg_name, phone, registered_at) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                reg_name = excluded.reg_name,
                phone = excluded.phone,
                registered_at = excluded.registered_at
            """,
            (user_id, registered_at, reg_name, phone, registered_at),
        )
        self._registered_cache.add(user_id)

    async def count_registered_users(self) -> int:
        row = await self._b.fetchone("SELECT COUNT(*) FROM users WHERE phone IS NOT NULL AND phone <> ''")
        return int(row[0]) if row and row[0] is not None else 0

    async def get_users_for_export(self) -> list[UserRecord]:
        """Every user with registration data, oldest first (admin Excel export)."""
        rows = await self._b.fetchall(
            """
            SELECT user_id, full_name, username, created_at, lang, reg_name, phone, registered_at
            FROM users ORDER BY created_at ASC
            """
        )
        return [
            UserRecord(
                user_id=int(r[0]),
                full_name=str(r[1] or ""),
                username=str(r[2] or ""),
                created_at=str(r[3] or ""),
                lang=str(r[4] or ""),
                reg_name=str(r[5] or ""),
                phone=str(r[6] or ""),
                registered_at=str(r[7] or ""),
            )
            for r in rows
        ]

    async def add_transaction(
        self,
        user_id: int,
        tx_type: str,
        amount: float,
        category: str,
        note: str,
        created_at: str,
    ) -> int:
        """Store an income or expense transaction and return its ID."""
        return await self._b.insert(
            """
            INSERT INTO transactions (user_id, tx_type, amount, category, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, tx_type, float(amount), category, note, created_at),
        )

    async def get_transactions(
        self,
        user_id: int,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int | None = None,
    ) -> list[Transaction]:
        """Fetch user transactions ordered newest first."""
        query = (
            "SELECT id, user_id, tx_type, amount, category, note, created_at "
            "FROM transactions WHERE user_id = ?"
        )
        params: list[object] = [user_id]
        if start_date:
            query += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            query += " AND created_at < ?"
            params.append(_next_day_iso(end_date))
        query += " ORDER BY created_at DESC, id DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)

        rows = await self._b.fetchall(query, params)
        return [self._row_to_tx(row) for row in rows]

    async def get_transaction(self, user_id: int, tx_id: int) -> Transaction | None:
        """Fetch a single transaction owned by the user."""
        row = await self._b.fetchone(
            "SELECT id, user_id, tx_type, amount, category, note, created_at "
            "FROM transactions WHERE id = ? AND user_id = ?",
            (tx_id, user_id),
        )
        return self._row_to_tx(row) if row else None

    async def delete_transaction(self, user_id: int, tx_id: int) -> bool:
        """Delete a transaction belonging to the given user."""
        count = await self._b.execute(
            "DELETE FROM transactions WHERE id = ? AND user_id = ?",
            (tx_id, user_id),
        )
        return count > 0

    async def delete_transaction_batch(self, user_id: int, first_id: int, last_id: int, created_at: str) -> int:
        """Undo one saved message: its rows share created_at and have consecutive-ish IDs."""
        return await self._b.execute(
            "DELETE FROM transactions WHERE user_id = ? AND id >= ? AND id <= ? AND created_at = ?",
            (user_id, first_id, last_id, created_at),
        )

    async def delete_plan_batch(self, user_id: int, first_id: int, last_id: int, created_at: str) -> int:
        """Undo the plans saved together from one photo."""
        return await self._b.execute(
            "DELETE FROM daily_plans WHERE user_id = ? AND id >= ? AND id <= ? AND created_at = ?",
            (user_id, first_id, last_id, created_at),
        )

    async def delete_plans_created_at(self, user_id: int, created_at: str, category: str) -> int:
        """Remove the debt reminders that were created together with an undone message."""
        return await self._b.execute(
            "DELETE FROM daily_plans WHERE user_id = ? AND created_at = ? AND category = ?",
            (user_id, created_at, category),
        )

    async def update_transaction_note(self, user_id: int, tx_id: int, note: str) -> bool:
        """Update the note of an existing transaction owned by the user."""
        count = await self._b.execute(
            "UPDATE transactions SET note = ? WHERE id = ? AND user_id = ?",
            (note, tx_id, user_id),
        )
        return count > 0

    async def flip_transaction_type(
        self,
        user_id: int,
        tx_id: int,
        new_category: str | None = None,
        current_type: str | None = None,
    ) -> str | None:
        """Flip a transaction between 'income' and 'expense' and return the new type."""
        if current_type is None:
            row = await self._b.fetchone(
                "SELECT tx_type FROM transactions WHERE id = ? AND user_id = ?",
                (tx_id, user_id),
            )
            if not row:
                return None
            current_type = str(row[0])
        new_type = "expense" if current_type == "income" else "income"
        if new_category is not None:
            count = await self._b.execute(
                "UPDATE transactions SET tx_type = ?, category = ? WHERE id = ? AND user_id = ?",
                (new_type, new_category, tx_id, user_id),
            )
        else:
            count = await self._b.execute(
                "UPDATE transactions SET tx_type = ? WHERE id = ? AND user_id = ?",
                (new_type, tx_id, user_id),
            )
        return new_type if count > 0 else None

    async def get_balance_summary(
        self,
        user_id: int,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> BalanceSummary:
        """Compute total income, expense, net balance, and category totals in 1 indexed query."""
        where = "WHERE user_id = ?"
        params: list[object] = [user_id]
        if start_date:
            where += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            where += " AND created_at < ?"
            params.append(_next_day_iso(end_date))
        # Existing debts ("kreditim bor") are not money moving: keep them out of the balance
        where += f" AND category NOT IN ({', '.join('?' for _ in NON_CASH_CATEGORIES)})"
        params.extend(NON_CASH_CATEGORIES)

        cat_rows = await self._b.fetchall(
            f"""
            SELECT tx_type, category, SUM(amount) AS total
            FROM transactions
            {where}
            GROUP BY tx_type, category
            ORDER BY total DESC
            """,
            params,
        )

        income_cats: list[tuple[str, float]] = []
        expense_cats: list[tuple[str, float]] = []
        total_income_f = 0.0
        total_expense_f = 0.0
        for tx_type, category, total in cat_rows:
            amount_f = float(total)
            if tx_type == "income":
                income_cats.append((category, amount_f))
                total_income_f += amount_f
            else:
                expense_cats.append((category, amount_f))
                total_expense_f += amount_f

        return BalanceSummary(
            total_income=total_income_f,
            total_expense=total_expense_f,
            balance=total_income_f - total_expense_f,
            income_by_category=income_cats,
            expense_by_category=expense_cats,
        )

    async def add_plan_returning(
        self,
        user_id: int,
        plan_date: str,
        kind: str,
        created_at: str,
        category: str = DEFAULT_PLAN_CATEGORY,
        text_content: str = "",
        transcript: str = "",
        telegram_file_id: str | None = None,
        event_time: str | None = None,
        remind_at: str | None = None,
        repeat_daily: bool = False,
    ) -> DailyPlan:
        """Create a daily plan and return the DailyPlan object without an extra SELECT."""
        plan_id = await self.add_plan(
            user_id=user_id,
            plan_date=plan_date,
            kind=kind,
            created_at=created_at,
            category=category,
            text_content=text_content,
            transcript=transcript,
            telegram_file_id=telegram_file_id,
            event_time=event_time,
            remind_at=remind_at,
            repeat_daily=int(repeat_daily),
        )
        return DailyPlan(
            id=plan_id,
            user_id=user_id,
            plan_date=plan_date,
            kind=kind,
            category=category,
            text_content=text_content,
            transcript=transcript,
            telegram_file_id=telegram_file_id,
            event_time=event_time,
            remind_at=remind_at,
            reminded=False,
            is_done=False,
            created_at=created_at,
            repeat_daily=int(repeat_daily),
        )

    async def add_plan(
        self,
        user_id: int,
        plan_date: str,
        kind: str,
        created_at: str,
        category: str = DEFAULT_PLAN_CATEGORY,
        text_content: str = "",
        transcript: str = "",
        telegram_file_id: str | None = None,
        event_time: str | None = None,
        remind_at: str | None = None,
        repeat_daily: bool = False,
    ) -> int:
        """Create a daily plan (text, voice, or audio) and return its ID."""
        return await self._b.insert(
            """
            INSERT INTO daily_plans (
                user_id, plan_date, kind, category, text_content, transcript,
                telegram_file_id, event_time, remind_at, reminded, is_done, created_at, repeat_daily
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
            """,
            (
                user_id,
                plan_date,
                kind,
                category,
                text_content,
                transcript,
                telegram_file_id,
                event_time,
                remind_at,
                created_at,
                int(repeat_daily),
            ),
        )

    _PLAN_COLUMNS = (
        "id, user_id, plan_date, kind, category, text_content, transcript, "
        "telegram_file_id, event_time, remind_at, reminded, is_done, created_at, repeat_daily"
    )

    async def get_plans(
        self,
        user_id: int,
        plan_date: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[DailyPlan]:
        """Fetch user plans filtered by exact date or date range."""
        query = f"SELECT {self._PLAN_COLUMNS} FROM daily_plans WHERE user_id = ?"
        params: list[object] = [user_id]
        if plan_date:
            query += " AND (plan_date = ? OR repeat_daily = 1)"
            params.append(plan_date)
        if start_date:
            query += " AND plan_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND plan_date <= ?"
            params.append(end_date)
        query += " ORDER BY plan_date ASC, is_done ASC, COALESCE(event_time, '99:99') ASC, id ASC"

        rows = await self._b.fetchall(query, params)
        return [self._row_to_plan(row) for row in rows]

    async def get_plan(self, user_id: int, plan_id: int) -> DailyPlan | None:
        """Fetch a single daily plan owned by the user."""
        row = await self._b.fetchone(
            f"SELECT {self._PLAN_COLUMNS} FROM daily_plans WHERE id = ? AND user_id = ?",
            (plan_id, user_id),
        )
        return self._row_to_plan(row) if row else None

    async def toggle_plan_done(self, user_id: int, plan_id: int) -> bool | None:
        """Toggle completion status; returns new is_done value or None if not found."""
        row = await self._b.fetchone(
            "SELECT is_done FROM daily_plans WHERE id = ? AND user_id = ?",
            (plan_id, user_id),
        )
        if not row:
            return None
        new_state = 0 if row[0] else 1
        await self._b.execute(
            "UPDATE daily_plans SET is_done = ? WHERE id = ? AND user_id = ?",
            (new_state, plan_id, user_id),
        )
        return bool(new_state)

    async def set_plan_done(self, user_id: int, plan_id: int, is_done: bool = True) -> bool:
        """Explicitly set completion status of a plan."""
        count = await self._b.execute(
            "UPDATE daily_plans SET is_done = ? WHERE id = ? AND user_id = ?",
            (1 if is_done else 0, plan_id, user_id),
        )
        return count > 0

    async def set_plan_reminder(
        self,
        user_id: int,
        plan_id: int,
        remind_at: str | None,
    ) -> bool:
        """Set or update a plan reminder timestamp and reset reminded flag."""
        count = await self._b.execute(
            "UPDATE daily_plans SET remind_at = ?, reminded = 0 WHERE id = ? AND user_id = ?",
            (remind_at, plan_id, user_id),
        )
        return count > 0

    async def delete_plan(self, user_id: int, plan_id: int) -> bool:
        """Delete a daily plan owned by the user."""
        count = await self._b.execute(
            "DELETE FROM daily_plans WHERE id = ? AND user_id = ?",
            (plan_id, user_id),
        )
        return count > 0

    async def clear_user_data(self, user_id: int) -> tuple[int, int]:
        """Delete all transactions and daily plans for the user; return deleted counts."""
        tx_count = await self._b.execute("DELETE FROM transactions WHERE user_id = ?", (user_id,))
        plan_count = await self._b.execute("DELETE FROM daily_plans WHERE user_id = ?", (user_id,))
        await self._b.execute("UPDATE users SET cycle_start = NULL WHERE user_id = ?", (user_id,))
        self._cycle_cache[user_id] = None
        return tx_count, plan_count

    async def clear_user_transactions(self, user_id: int) -> int:
        """Delete only transactions for the user (daily plans are preserved)."""
        tx_count = await self._b.execute("DELETE FROM transactions WHERE user_id = ?", (user_id,))
        await self._b.execute("UPDATE users SET cycle_start = NULL WHERE user_id = ?", (user_id,))
        self._cycle_cache[user_id] = None
        return tx_count

    async def clear_done_plans(self, user_id: int) -> int:
        """Delete completed daily plans for the user."""
        return await self._b.execute(
            "DELETE FROM daily_plans WHERE user_id = ? AND is_done = 1", (user_id,)
        )

    async def count_done_plans(self, user_id: int) -> int:
        row = await self._b.fetchone(
            "SELECT COUNT(*) FROM daily_plans WHERE user_id = ? AND is_done = 1", (user_id,)
        )
        return int(row[0]) if row and row[0] is not None else 0

    async def count_overdue_undone_plans(self, user_id: int, today_iso: str) -> int:
        row = await self._b.fetchone(
            "SELECT COUNT(*) FROM daily_plans WHERE user_id = ? AND is_done = 0 AND plan_date < ?",
            (user_id, today_iso),
        )
        return int(row[0]) if row and row[0] is not None else 0

    async def move_overdue_plans_to_date(self, user_id: int, today_iso: str) -> int:
        """Carry over unfinished plans from previous days to today."""
        return await self._b.execute(
            "UPDATE daily_plans SET plan_date = ? WHERE user_id = ? AND is_done = 0 AND plan_date < ?",
            (today_iso, user_id, today_iso),
        )

    async def update_plan_text(self, user_id: int, plan_id: int, text_content: str) -> bool:
        """Update the text content of an existing plan owned by the user."""
        count = await self._b.execute(
            "UPDATE daily_plans SET text_content = ? WHERE id = ? AND user_id = ?",
            (text_content, plan_id, user_id),
        )
        return count > 0

    async def get_due_reminders(self, now_iso_minute: str) -> list[DailyPlan]:
        """Fetch all un-reminded plans whose remind_at <= current minute."""
        rows = await self._b.fetchall(
            f"""
            SELECT {self._PLAN_COLUMNS}
            FROM daily_plans
            WHERE remind_at IS NOT NULL
              AND reminded = 0
              AND (is_done = 0 OR repeat_daily > 0)
              AND remind_at <= ?
            ORDER BY remind_at ASC
            """,
            (now_iso_minute,),
        )
        return [self._row_to_plan(row) for row in rows]

    async def reschedule_daily_plan(self, plan_id: int, plan_date: str, remind_at: str) -> None:
        """A repeating plan after its reminder: same time on the next day, not done yet."""
        await self._b.execute(
            "UPDATE daily_plans SET plan_date = ?, remind_at = ?, reminded = 0, is_done = 0 WHERE id = ?",
            (plan_date, remind_at, plan_id),
        )

    async def get_debt_transactions(
        self,
        user_id: int,
        categories: Sequence[str],
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[Transaction]:
        """Lend/borrow/return entries of the user, oldest first (for the debts list); all time by default."""
        marks = ", ".join("?" for _ in categories)
        query = (
            "SELECT id, user_id, tx_type, amount, category, note, created_at FROM transactions "
            f"WHERE user_id = ? AND category IN ({marks})"
        )
        params: list[object] = [user_id, *categories]
        if start_date:
            query += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            query += " AND created_at < ?"
            params.append(_next_day_iso(end_date))
        rows = await self._b.fetchall(query + " ORDER BY created_at ASC, id ASC", params)
        return [self._row_to_tx(row) for row in rows]

    async def mark_reminded(self, plan_id: int) -> None:
        """Mark a plan reminder as delivered."""
        await self._b.execute("UPDATE daily_plans SET reminded = 1 WHERE id = ?", (plan_id,))

    # ---------- Admin ----------

    async def get_user_stats(self, today_iso: str, week_ago_iso: str) -> dict[str, int]:
        """User counts for the admin panel in a single SQL query (dates as 'YYYY-MM-DD')."""
        row = await self._b.fetchone(
            """
            SELECT
                (SELECT COUNT(*) FROM users),
                (SELECT COUNT(*) FROM users WHERE created_at >= ?),
                (SELECT COUNT(*) FROM users WHERE created_at >= ?),
                (SELECT COUNT(*) FROM (
                    SELECT user_id FROM transactions WHERE created_at >= ?
                    UNION
                    SELECT user_id FROM daily_plans WHERE created_at >= ?
                ) AS active_users),
                (SELECT COUNT(*) FROM transactions),
                (SELECT COUNT(*) FROM daily_plans)
            """,
            (today_iso, week_ago_iso, week_ago_iso, week_ago_iso),
        )
        if not row:
            return {
                "total": 0,
                "new_today": 0,
                "new_week": 0,
                "active_week": 0,
                "transactions": 0,
                "plans": 0,
            }
        return {
            "total": int(row[0] or 0),
            "new_today": int(row[1] or 0),
            "new_week": int(row[2] or 0),
            "active_week": int(row[3] or 0),
            "transactions": int(row[4] or 0),
            "plans": int(row[5] or 0),
        }

    async def get_user_count(self) -> int:
        row = await self._b.fetchone("SELECT COUNT(*) FROM users")
        return int(row[0]) if row and row[0] is not None else 0

    async def get_all_user_ids(self) -> list[int]:
        rows = await self._b.fetchall("SELECT user_id FROM users ORDER BY created_at ASC")
        return [int(r[0]) for r in rows]

    async def get_user_brief(self, user_id: int) -> tuple[str, str] | None:
        row = await self._b.fetchone(
            "SELECT full_name, username FROM users WHERE user_id = ?", (user_id,)
        )
        return (str(row[0] or ""), str(row[1] or "")) if row else None

    @staticmethod
    def _row_to_tx(row: tuple) -> Transaction:
        return Transaction(
            id=int(row[0]),
            user_id=int(row[1]),
            tx_type=str(row[2]),
            amount=float(row[3]),
            category=str(row[4]),
            note=str(row[5] or ""),
            created_at=str(row[6]),
        )

    @staticmethod
    def _row_to_plan(row: tuple) -> DailyPlan:
        return DailyPlan(
            id=int(row[0]),
            user_id=int(row[1]),
            plan_date=str(row[2]),
            kind=str(row[3]),
            category=str(row[4] or DEFAULT_PLAN_CATEGORY),
            text_content=str(row[5] or ""),
            transcript=str(row[6] or ""),
            telegram_file_id=row[7],
            event_time=row[8],
            remind_at=row[9],
            reminded=bool(row[10]),
            is_done=bool(row[11]),
            created_at=str(row[12]),
            repeat_daily=int(row[13] or 0) if len(row) > 13 else 0,
        )

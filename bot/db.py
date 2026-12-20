from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import aiosqlite

DEFAULT_PLAN_CATEGORY = "📌 Shaxsiy / Boshqa"

_SQLITE_SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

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
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plans_user_date
    ON daily_plans (user_id, plan_date);

CREATE INDEX IF NOT EXISTS idx_plans_reminders
    ON daily_plans (reminded, remind_at);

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
    created_at TEXT NOT NULL
);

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
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plans_user_date
    ON {s}.daily_plans (user_id, plan_date);

CREATE INDEX IF NOT EXISTS idx_plans_reminders
    ON {s}.daily_plans (reminded, remind_at);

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


@dataclass(frozen=True)
class BalanceSummary:
    total_income: float
    total_expense: float
    balance: float
    income_by_category: list[tuple[str, float]]
    expense_by_category: list[tuple[str, float]]


class _SqliteBackend:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(_SQLITE_SCHEMA)
            # Migrate existing databases missing new daily_plans columns
            cursor = await db.execute("PRAGMA table_info(daily_plans)")
            cols = {row[1] for row in await cursor.fetchall()}
            if "category" not in cols:
                await db.execute(
                    "ALTER TABLE daily_plans ADD COLUMN category TEXT NOT NULL DEFAULT '📌 Shaxsiy / Boshqa'"
                )
            if "event_time" not in cols:
                await db.execute("ALTER TABLE daily_plans ADD COLUMN event_time TEXT")
            await db.commit()

    async def close(self) -> None:
        return None

    async def fetchall(self, query: str, params: Sequence[Any] = ()) -> list[tuple]:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(query, tuple(params))
            return [tuple(r) for r in await cursor.fetchall()]

    async def fetchone(self, query: str, params: Sequence[Any] = ()) -> tuple | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(query, tuple(params))
            row = await cursor.fetchone()
            return tuple(row) if row else None

    async def execute(self, query: str, params: Sequence[Any] = ()) -> int:
        """Run a write statement and return the affected row count."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(query, tuple(params))
            await db.commit()
            return cursor.rowcount

    async def insert(self, query: str, params: Sequence[Any] = ()) -> int:
        """Run an INSERT and return the new row ID."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(query, tuple(params))
            await db.commit()
            return int(cursor.lastrowid)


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
        existed = await self._b.fetchone("SELECT 1 FROM users WHERE user_id = ?", (user_id,))
        await self._b.execute(
            """
            INSERT INTO users (user_id, full_name, username, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                full_name = excluded.full_name,
                username = excluded.username
            """,
            (user_id, full_name, username, created_at),
        )
        return existed is None

    async def get_setting(self, key: str) -> str | None:
        row = await self._b.fetchone("SELECT value FROM bot_settings WHERE key = ?", (key,))
        return str(row[0]) if row else None

    async def set_setting(self, key: str, value: str) -> None:
        await self._b.execute(
            """
            INSERT INTO bot_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    async def get_all_users(self) -> list[tuple[int, str, str, str]]:
        """(user_id, full_name, username, created_at), oldest first."""
        rows = await self._b.fetchall(
            "SELECT user_id, full_name, username, created_at FROM users ORDER BY created_at ASC"
        )
        return [(int(r[0]), str(r[1] or ""), str(r[2] or ""), str(r[3])) for r in rows]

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
            query += " AND substr(created_at, 1, 10) >= ?"
            params.append(start_date)
        if end_date:
            query += " AND substr(created_at, 1, 10) <= ?"
            params.append(end_date)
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

    async def update_transaction_note(self, user_id: int, tx_id: int, note: str) -> bool:
        """Update the note of an existing transaction owned by the user."""
        count = await self._b.execute(
            "UPDATE transactions SET note = ? WHERE id = ? AND user_id = ?",
            (note, tx_id, user_id),
        )
        return count > 0

    async def flip_transaction_type(self, user_id: int, tx_id: int, new_category: str | None = None) -> str | None:
        """Flip a transaction between 'income' and 'expense' and return the new type."""
        row = await self._b.fetchone(
            "SELECT tx_type FROM transactions WHERE id = ? AND user_id = ?",
            (tx_id, user_id),
        )
        if not row:
            return None
        new_type = "expense" if row[0] == "income" else "income"
        if new_category is not None:
            await self._b.execute(
                "UPDATE transactions SET tx_type = ?, category = ? WHERE id = ? AND user_id = ?",
                (new_type, new_category, tx_id, user_id),
            )
        else:
            await self._b.execute(
                "UPDATE transactions SET tx_type = ? WHERE id = ? AND user_id = ?",
                (new_type, tx_id, user_id),
            )
        return new_type

    async def get_balance_summary(
        self,
        user_id: int,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> BalanceSummary:
        """Compute total income, expense, net balance, and category totals."""
        where = "WHERE user_id = ?"
        params: list[object] = [user_id]
        if start_date:
            where += " AND substr(created_at, 1, 10) >= ?"
            params.append(start_date)
        if end_date:
            where += " AND substr(created_at, 1, 10) <= ?"
            params.append(end_date)

        totals = await self._b.fetchone(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN tx_type = 'income' THEN amount ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN tx_type = 'expense' THEN amount ELSE 0 END), 0)
            FROM transactions
            {where}
            """,
            params,
        )
        total_income, total_expense = totals if totals else (0, 0)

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
        for tx_type, category, total in cat_rows:
            if tx_type == "income":
                income_cats.append((category, float(total)))
            else:
                expense_cats.append((category, float(total)))

        total_income_f = float(total_income)
        total_expense_f = float(total_expense)
        return BalanceSummary(
            total_income=total_income_f,
            total_expense=total_expense_f,
            balance=total_income_f - total_expense_f,
            income_by_category=income_cats,
            expense_by_category=expense_cats,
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
    ) -> int:
        """Create a daily plan (text, voice, or audio) and return its ID."""
        return await self._b.insert(
            """
            INSERT INTO daily_plans (
                user_id, plan_date, kind, category, text_content, transcript,
                telegram_file_id, event_time, remind_at, reminded, is_done, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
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
            ),
        )

    _PLAN_COLUMNS = (
        "id, user_id, plan_date, kind, category, text_content, transcript, "
        "telegram_file_id, event_time, remind_at, reminded, is_done, created_at"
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
            query += " AND plan_date = ?"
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
        return tx_count, plan_count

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
              AND is_done = 0
              AND remind_at <= ?
            ORDER BY remind_at ASC
            """,
            (now_iso_minute,),
        )
        return [self._row_to_plan(row) for row in rows]

    async def mark_reminded(self, plan_id: int) -> None:
        """Mark a plan reminder as delivered."""
        await self._b.execute("UPDATE daily_plans SET reminded = 1 WHERE id = ?", (plan_id,))

    # ---------- Admin ----------

    async def get_user_stats(self, today_iso: str, week_ago_iso: str) -> dict[str, int]:
        """User counts for the admin panel (dates as 'YYYY-MM-DD')."""

        async def _one(query: str, params: Sequence[Any] = ()) -> int:
            row = await self._b.fetchone(query, params)
            return int(row[0]) if row and row[0] is not None else 0

        return {
            "total": await _one("SELECT COUNT(*) FROM users"),
            "new_today": await _one("SELECT COUNT(*) FROM users WHERE created_at >= ?", (today_iso,)),
            "new_week": await _one("SELECT COUNT(*) FROM users WHERE created_at >= ?", (week_ago_iso,)),
            "active_week": await _one(
                """
                SELECT COUNT(*) FROM (
                    SELECT user_id FROM transactions WHERE created_at >= ?
                    UNION
                    SELECT user_id FROM daily_plans WHERE created_at >= ?
                ) AS active_users
                """,
                (week_ago_iso, week_ago_iso),
            ),
            "transactions": await _one("SELECT COUNT(*) FROM transactions"),
            "plans": await _one("SELECT COUNT(*) FROM daily_plans"),
        }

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
        )

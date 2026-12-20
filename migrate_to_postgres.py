"""Lokal data/bot.db (SQLite) dagi barcha ma'lumotlarni Supabase PostgreSQL'ga ko'chiradi.

Ishlatish (.env da DATABASE_URL bo'lishi kerak):
    .venv\\Scripts\\python.exe migrate_to_postgres.py

Bir marta ishga tushiring: jadvallar bo'sh bo'lmasa, takroriy yozuvlar bo'lmasligi uchun to'xtaydi.
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys

from bot.config import load_config
from bot.db import Database


async def main() -> None:
    config = load_config()
    if not config.database_url:
        sys.exit("DATABASE_URL .env faylida yo'q.")
    if not config.db_path.exists():
        sys.exit(f"{config.db_path} topilmadi, ko'chiriladigan narsa yo'q.")

    pg = Database(config.db_path, database_url=config.database_url, schema=config.db_schema)
    await pg.init()
    pool = pg._b.pool  # type: ignore[attr-defined]
    s = config.db_schema

    existing = await pool.fetchval(
        f"SELECT (SELECT count(*) FROM {s}.transactions) + (SELECT count(*) FROM {s}.daily_plans)"
    )
    if existing:
        await pg.close()
        sys.exit(f"PostgreSQL'da allaqachon {existing} ta yozuv bor, ko'chirish to'xtatildi.")

    src = sqlite3.connect(config.db_path)
    users = src.execute("SELECT user_id, full_name, username, created_at FROM users").fetchall()
    txs = src.execute(
        "SELECT id, user_id, tx_type, amount, category, note, created_at FROM transactions"
    ).fetchall()
    plans = src.execute(
        "SELECT id, user_id, plan_date, kind, category, text_content, transcript, telegram_file_id, "
        "event_time, remind_at, reminded, is_done, created_at FROM daily_plans"
    ).fetchall()
    src.close()

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.executemany(
                f"INSERT INTO {s}.users VALUES ($1, $2, $3, $4) ON CONFLICT (user_id) DO NOTHING",
                users,
            )
            await conn.executemany(
                f"INSERT INTO {s}.transactions VALUES ($1, $2, $3, $4, $5, $6, $7)",
                [(r[0], r[1], r[2], float(r[3]), r[4], r[5] or "", r[6]) for r in txs],
            )
            await conn.executemany(
                f"INSERT INTO {s}.daily_plans VALUES "
                "($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)",
                [
                    (r[0], r[1], r[2], r[3], r[4] or "📌 Shaxsiy / Boshqa", r[5] or "", r[6] or "",
                     r[7], r[8], r[9], int(r[10]), int(r[11]), r[12])
                    for r in plans
                ],
            )
            # Keep ID sequences ahead of the copied rows
            for table in ("transactions", "daily_plans"):
                await conn.execute(
                    f"SELECT setval(pg_get_serial_sequence('{s}.{table}', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM {s}.{table}), 0) + 1, false)"
                )

    await pg.close()
    print(f"Ko'chirildi: {len(users)} foydalanuvchi, {len(txs)} kirim-chiqim, {len(plans)} reja.")


if __name__ == "__main__":
    asyncio.run(main())

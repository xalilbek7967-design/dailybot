from __future__ import annotations

import pytest

from bot.db import _PostgresBackend


def test_placeholders_and_schema_prefix() -> None:
    b = _PostgresBackend("postgresql://x", "moliya")
    sql = b._sql(
        "INSERT INTO users (user_id, full_name) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET full_name = excluded.full_name"
    )
    assert "moliya.users" in sql
    assert "$1, $2" in sql
    assert "moliya.user_id" not in sql

    sql2 = b._sql("SELECT id FROM daily_plans WHERE user_id = ? AND plan_date >= ? LIMIT ?")
    assert sql2 == "SELECT id FROM moliya.daily_plans WHERE user_id = $1 AND plan_date >= $2 LIMIT $3"

    sql3 = b._sql("DELETE FROM transactions WHERE id = ?")
    assert sql3 == "DELETE FROM moliya.transactions WHERE id = $1"


def test_rejects_bad_schema_name() -> None:
    with pytest.raises(ValueError):
        _PostgresBackend("postgresql://x", "moliya; drop table x")

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


class GenerationLimitReached(RuntimeError):
    pass


class GenerationBudget:
    def __init__(self, database: Path, monthly_limit: int, timezone: ZoneInfo) -> None:
        self._database = database
        self._monthly_limit = monthly_limit
        self._timezone = timezone
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS image_generation_attempts (
                    month TEXT PRIMARY KEY,
                    attempts INTEGER NOT NULL
                )
                """
            )

    def reserve(self) -> None:
        month = datetime.now(self._timezone).strftime("%Y-%m")
        with sqlite3.connect(self._database, timeout=30) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT attempts FROM image_generation_attempts WHERE month = ?", (month,)
            ).fetchone()
            used = int(row[0]) if row else 0
            if used >= self._monthly_limit:
                connection.rollback()
                raise GenerationLimitReached(
                    f"Monthly image generation limit reached ({self._monthly_limit} attempts)"
                )
            connection.execute(
                """
                INSERT INTO image_generation_attempts(month, attempts) VALUES (?, 1)
                ON CONFLICT(month) DO UPDATE SET attempts = attempts + 1
                """,
                (month,),
            )
            connection.commit()

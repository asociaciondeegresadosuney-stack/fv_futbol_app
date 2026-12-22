from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator

DB_PATH = Path("data/fv_app.db")


def _database_url() -> str | None:
    try:
        import streamlit as st

        if "DATABASE_URL" in st.secrets and str(st.secrets["DATABASE_URL"]).strip():
            return str(st.secrets["DATABASE_URL"]).strip()
    except Exception:
        pass
    env_url = os.getenv("DATABASE_URL", "").strip()
    return env_url or None


def is_postgres() -> bool:
    url = _database_url()
    return bool(url and url.startswith(("postgres://", "postgresql://")))


def _sql(query: str) -> str:
    return query.replace("?", "%s") if is_postgres() else query


@contextmanager
def get_conn() -> Iterator[Any]:
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        url = _database_url()
        assert url is not None
        with psycopg.connect(url, row_factory=dict_row) as conn:
            yield conn
            conn.commit()
    else:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    with get_conn() as conn:
        if is_postgres():
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            applied = {
                r["version"]
                for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }

            if 1 not in applied:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS athletes (
                        athlete_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        position TEXT NOT NULL,
                        club_code TEXT NOT NULL DEFAULT 'DEFAULT',
                        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                    );

                    CREATE TABLE IF NOT EXISTS assessments (
                        id SERIAL PRIMARY KEY,
                        athlete_id TEXT NOT NULL REFERENCES athletes(athlete_id),
                        recorded_at TEXT NOT NULL,
                        benchmark_version TEXT NOT NULL,
                        status TEXT NOT NULL,
                        phenotype TEXT NOT NULL,
                        readiness_score DOUBLE PRECISION NOT NULL,
                        asymmetry_pct DOUBLE PRECISION,
                        prescription_json TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_assessments_athlete_date
                        ON assessments (athlete_id, recorded_at);
                    """
                )
                conn.execute("INSERT INTO schema_migrations (version) VALUES (1);")

            if 2 not in applied:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS clubs (
                        club_code TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        plan_tier TEXT NOT NULL DEFAULT 'PILOT',
                        max_athletes INTEGER NOT NULL DEFAULT 30,
                        active_until TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1
                    );

                    CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        email TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('ADMIN', 'COACH', 'VIEWER')),
                        club_code TEXT NOT NULL REFERENCES clubs(club_code),
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                    );

                    CREATE TABLE IF NOT EXISTS audit_log (
                        id SERIAL PRIMARY KEY,
                        actor_email TEXT NOT NULL,
                        club_code TEXT NOT NULL,
                        action TEXT NOT NULL,
                        target_id TEXT,
                        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                conn.execute("INSERT INTO schema_migrations (version) VALUES (2);")
        else:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            applied = {
                r["version"]
                for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }

            if 1 not in applied:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS athletes (
                        athlete_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        position TEXT NOT NULL,
                        club_code TEXT NOT NULL DEFAULT 'DEFAULT',
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP
                    );

                    CREATE TABLE IF NOT EXISTS assessments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        athlete_id TEXT NOT NULL,
                        recorded_at TEXT NOT NULL,
                        benchmark_version TEXT NOT NULL,
                        status TEXT NOT NULL,
                        phenotype TEXT NOT NULL,
                        readiness_score REAL NOT NULL,
                        asymmetry_pct REAL,
                        prescription_json TEXT NOT NULL,
                        FOREIGN KEY (athlete_id) REFERENCES athletes(athlete_id)
                    );

                    CREATE INDEX IF NOT EXISTS idx_assessments_athlete_date
                        ON assessments (athlete_id, recorded_at);
                    """
                )
                conn.execute("INSERT INTO schema_migrations (version) VALUES (1);")

            if 2 not in applied:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS clubs (
                        club_code TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        plan_tier TEXT NOT NULL DEFAULT 'PILOT',
                        max_athletes INTEGER NOT NULL DEFAULT 30,
                        active_until TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1
                    );

                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('ADMIN', 'COACH', 'VIEWER')),
                        club_code TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (club_code) REFERENCES clubs(club_code)
                    );

                    CREATE TABLE IF NOT EXISTS audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        actor_email TEXT NOT NULL,
                        club_code TEXT NOT NULL,
                        action TEXT NOT NULL,
                        target_id TEXT,
                        created_at TEXT DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                conn.execute("INSERT INTO schema_migrations (version) VALUES (2);")


def upsert_athlete(
    athlete_id: str,
    name: str,
    category: str,
    position: str,
    club_code: str = "DEFAULT",
) -> None:
    with get_conn() as conn:
        if is_postgres():
            conn.execute(
                """
                INSERT INTO athletes (athlete_id, name, category, position, club_code)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT(athlete_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    category = EXCLUDED.category,
                    position = EXCLUDED.position,
                    club_code = EXCLUDED.club_code
                """,
                (athlete_id, name, category, position, club_code),
            )
        else:
            conn.execute(
                """
                INSERT INTO athletes (athlete_id, name, category, position, club_code)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(athlete_id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    position = excluded.position,
                    club_code = excluded.club_code
                """,
                (athlete_id, name, category, position, club_code),
            )


def save_assessment(
    athlete_id: str,
    recorded_at: str,
    benchmark_version: str,
    prescription: dict[str, Any],
) -> None:
    decision = prescription["decision"]
    metrics = prescription.get("metrics_computed") or {}
    query = _sql(
        """
        INSERT INTO assessments (
            athlete_id, recorded_at, benchmark_version, status, phenotype,
            readiness_score, asymmetry_pct, prescription_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
    )
    with get_conn() as conn:
        conn.execute(
            query,
            (
                athlete_id,
                recorded_at,
                benchmark_version,
                decision["status"],
                decision["phenotype"],
                prescription["athlete"]["readiness_score"],
                metrics.get("asymmetry_pct"),
                json.dumps(prescription, ensure_ascii=False),
            ),
        )


def fetch_history(athlete_id: str, club_code: str | None = None) -> list[dict[str, Any]]:
    query = """
        SELECT a.recorded_at, a.benchmark_version, a.status, a.phenotype,
               a.readiness_score, a.asymmetry_pct, a.prescription_json,
               at.name, at.club_code
        FROM assessments a
        JOIN athletes at ON at.athlete_id = a.athlete_id
        WHERE a.athlete_id = ?
    """
    params: list[Any] = [athlete_id]
    if club_code and club_code != "ALL":
        query += " AND at.club_code = ?"
        params.append(club_code)
    query += " ORDER BY a.recorded_at ASC"

    with get_conn() as conn:
        rows = conn.execute(_sql(query), params).fetchall()
    return [dict(r) for r in rows]

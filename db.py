import json
from pathlib import Path
import sqlite3
from typing import Any

DB_PATH = Path("data/fv_app.db")


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        applied = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}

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


def upsert_athlete(athlete_id: str, name: str, category: str, position: str, club_code: str = "DEFAULT") -> None:
    with get_conn() as conn:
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
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO assessments (
                athlete_id, recorded_at, benchmark_version, status, phenotype,
                readiness_score, asymmetry_pct, prescription_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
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
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]

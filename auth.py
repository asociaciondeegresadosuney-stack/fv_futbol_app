from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import os
import sqlite3
from typing import Literal

from db import get_conn, is_postgres


def _sql(query: str) -> str:
    return query.replace("?", "%s") if is_postgres() else query
Role = Literal["ADMIN", "COACH", "VIEWER"]


@dataclass(frozen=True)
class SessionUser:
    email: str
    role: Role
    club_code: str
    club_name: str
    max_athletes: int
    active_until: str


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations).hex()
    return f"pbkdf2_sha256${iterations}${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_s, salt, expected = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        computed = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations
        ).hex()
        return hmac.compare_digest(computed, expected)
    except Exception:
        return False


def create_club_and_admin(
    club_code: str,
    club_name: str,
    admin_email: str,
    admin_password: str,
    max_athletes: int = 50,
    active_until: str = "2027-12-31",
) -> None:
    pw_hash = hash_password(admin_password)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO clubs (club_code, name, plan_tier, max_athletes, active_until, is_active)
            VALUES (?, ?, 'B2B_PRO', ?, ?, 1)
            """,
            (club_code, club_name, max_athletes, active_until),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO users (email, password_hash, role, club_code, is_active)
            VALUES (?, ?, 'ADMIN', ?, 1)
            """,
            (admin_email.strip().lower(), pw_hash, club_code),
        )


def authenticate(email: str, password: str) -> SessionUser | None:
    clean_email = email.strip().lower()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.email, u.password_hash, u.role, u.club_code, u.is_active AS user_active,
                   c.name AS club_name, c.max_athletes, c.active_until, c.is_active AS club_active
            FROM users u
            JOIN clubs c ON c.club_code = u.club_code
            WHERE u.email = ?
            """,
            (clean_email,),
        ).fetchone()

    if not row or not row["user_active"] or not row["club_active"]:
        return None
    if not verify_password(password, row["password_hash"]):
        return None

    today = datetime.now(timezone.utc).date().isoformat()
    if str(row["active_until"]) < today:
        return None

    return SessionUser(
        email=row["email"],
        role=row["role"],
        club_code=row["club_code"],
        club_name=row["club_name"],
        max_athletes=int(row["max_athletes"]),
        active_until=str(row["active_until"]),
    )


def log_audit(actor_email: str, club_code: str, action: str, target_id: str | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor_email, club_code, action, target_id) VALUES (?, ?, ?, ?)",
            (actor_email, club_code, action, target_id),
        )
def create_club(
    club_code: str,
    name: str,
    plan_tier: str = "B2B_BASE",
    max_athletes: int = 40,
    active_until: str = "2027-12-31",
) -> None:
    code = club_code.strip().upper()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO clubs (club_code, name, plan_tier, max_athletes, active_until, is_active)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (code, name.strip(), plan_tier.strip(), int(max_athletes), active_until.strip()),
        )


def renew_club_license(
    club_code: str,
    active_until: str,
    max_athletes: int,
    is_active: bool = True,
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE clubs
            SET active_until = ?, max_athletes = ?, is_active = ?
            WHERE club_code = ?
            """,
            (active_until.strip(), int(max_athletes), 1 if is_active else 0, club_code.strip().upper()),
        )


def create_club_user(
    email: str,
    password: str,
    role: Literal["ADMIN", "COACH", "VIEWER"],
    club_code: str,
) -> None:
    clean_email = email.strip().lower()
    pw_hash = hash_password(password)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (email, password_hash, role, club_code, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (clean_email, pw_hash, role, club_code.strip().upper()),
        )


def list_clubs() -> list[dict[str, object]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT club_code, name, plan_tier, max_athletes, active_until, is_active
            FROM clubs
            ORDER BY club_code ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def list_club_users(club_code: str | None = None) -> list[dict[str, object]]:
    query = """
        SELECT email, role, club_code, is_active, created_at
        FROM users
    """
    params: list[object] = []
    if club_code:
        query += " WHERE club_code = ?"
        params.append(club_code.strip().upper())
    query += " ORDER BY club_code ASC, email ASC"

    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]

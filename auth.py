from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib
import hmac
import os
from typing import Any, Literal

from db import get_conn, is_postgres

Role = Literal["ADMIN", "COACH", "VIEWER"]


@dataclass(frozen=True)
class SessionUser:
    email: str
    role: Role
    club_code: str
    club_name: str
    max_athletes: int
    active_until: str


def _sql(query: str) -> str:
    return query.replace("?", "%s") if is_postgres() else query


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    ).hex()
    return f"pbkdf2_sha256${iterations}${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_s, salt, expected = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
    except ValueError:
        return False

    computed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    ).hex()
    return hmac.compare_digest(computed, expected)


def create_club_and_admin(
    club_code: str,
    club_name: str,
    admin_email: str,
    admin_password: str,
    max_athletes: int = 500,
    active_until: str = "2030-12-31",
) -> None:
    code = club_code.strip().upper()
    email = admin_email.strip().lower()
    pw_hash = hash_password(admin_password)

    with get_conn() as conn:
        if is_postgres():
            conn.execute(
                """
                INSERT INTO clubs (club_code, name, plan_tier, max_athletes, active_until, is_active)
                VALUES (%s, %s, 'PLATFORM', %s, %s, 1)
                ON CONFLICT (club_code) DO NOTHING
                """,
                (code, club_name.strip(), int(max_athletes), active_until.strip()),
            )
            conn.execute(
                """
                INSERT INTO users (email, password_hash, role, club_code, is_active)
                VALUES (%s, %s, 'ADMIN', %s, 1)
                ON CONFLICT (email) DO NOTHING
                """,
                (email, pw_hash, code),
            )
        else:
            conn.execute(
                """
                INSERT OR IGNORE INTO clubs (club_code, name, plan_tier, max_athletes, active_until, is_active)
                VALUES (?, ?, 'PLATFORM', ?, ?, 1)
                """,
                (code, club_name.strip(), int(max_athletes), active_until.strip()),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO users (email, password_hash, role, club_code, is_active)
                VALUES (?, ?, 'ADMIN', ?, 1)
                """,
                (email, pw_hash, code),
            )


def authenticate(email: str, password: str) -> SessionUser | None:
    clean_email = email.strip().lower()
    if not clean_email or not password:
        return None

    query = _sql(
        """
        SELECT u.email, u.password_hash, u.role, u.club_code, u.is_active AS user_active,
               c.name AS club_name, c.max_athletes, c.active_until, c.is_active AS club_active
        FROM users u
        JOIN clubs c ON c.club_code = u.club_code
        WHERE LOWER(u.email) = ?
        """
    )

    with get_conn() as conn:
        row = conn.execute(query, (clean_email,)).fetchone()

    if row is None:
        return None
    if not row["user_active"] or not row["club_active"]:
        return None
    if not verify_password(password, row["password_hash"]):
        return None

    active_until_str = str(row["active_until"])[:10]
    try:
        if date.fromisoformat(active_until_str) < date.today():
            return None
    except ValueError:
        return None

    role_val = str(row["role"])
    if role_val not in ("ADMIN", "COACH", "VIEWER"):
        return None

    return SessionUser(
        email=str(row["email"]),
        role=role_val,  # type: ignore[arg-type]
        club_code=str(row["club_code"]),
        club_name=str(row["club_name"]),
        max_athletes=int(row["max_athletes"]),
        active_until=active_until_str,
    )


def log_audit(
    actor_email: str,
    club_code: str,
    action: str,
    target_id: str | None = None,
) -> None:
    query = _sql(
        """
        INSERT INTO audit_log (actor_email, club_code, action, target_id)
        VALUES (?, ?, ?, ?)
        """
    )
    with get_conn() as conn:
        conn.execute(query, (actor_email, club_code, action, target_id))


def create_club(
    club_code: str,
    name: str,
    plan_tier: str = "B2B_BASE",
    max_athletes: int = 40,
    active_until: str = "2027-12-31",
) -> None:
    query = _sql(
        """
        INSERT INTO clubs (club_code, name, plan_tier, max_athletes, active_until, is_active)
        VALUES (?, ?, ?, ?, ?, 1)
        """
    )
    with get_conn() as conn:
        conn.execute(
            query,
            (
                club_code.strip().upper(),
                name.strip(),
                plan_tier.strip(),
                int(max_athletes),
                active_until.strip(),
            ),
        )


def renew_club_license(
    club_code: str,
    active_until: str,
    max_athletes: int,
    is_active: bool = True,
) -> None:
    query = _sql(
        """
        UPDATE clubs
        SET active_until = ?, max_athletes = ?, is_active = ?
        WHERE club_code = ?
        """
    )
    with get_conn() as conn:
        conn.execute(
            query,
            (
                active_until.strip(),
                int(max_athletes),
                1 if is_active else 0,
                club_code.strip().upper(),
            ),
        )


def create_club_user(
    email: str,
    password: str,
    role: Role,
    club_code: str,
) -> None:
    query = _sql(
        """
        INSERT INTO users (email, password_hash, role, club_code, is_active)
        VALUES (?, ?, ?, ?, 1)
        """
    )
    with get_conn() as conn:
        conn.execute(
            query,
            (
                email.strip().lower(),
                hash_password(password),
                role,
                club_code.strip().upper(),
            ),
        )


def list_clubs() -> list[dict[str, Any]]:
    query = _sql(
        """
        SELECT club_code, name, plan_tier, max_athletes, active_until, is_active
        FROM clubs
        ORDER BY club_code ASC
        """
    )
    with get_conn() as conn:
        rows = conn.execute(query).fetchall()
    return [dict(r) for r in rows]


def list_club_users(club_code: str | None = None) -> list[dict[str, Any]]:
    base_query = """
        SELECT email, role, club_code, is_active, created_at
        FROM users
    """
    params: list[Any] = []
    if club_code:
        base_query += " WHERE club_code = ?"
        params.append(club_code.strip().upper())
    base_query += " ORDER BY club_code ASC, email ASC"

    with get_conn() as conn:
        rows = conn.execute(_sql(base_query), params).fetchall()
    return [dict(r) for r in rows]

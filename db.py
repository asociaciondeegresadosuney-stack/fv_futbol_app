# En db.py — dentro de init_db()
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

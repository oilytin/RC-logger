import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from app.config import APP_BASE_URL, DB_PATH


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def add_col(db, table: str, col_def: str):
    col_name = col_def.split()[0]
    cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]
    if col_name not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {col_def}")


def init_db():
    with get_db() as db:
        db.execute("PRAGMA journal_mode = WAL;")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member',
                created_at TEXT NOT NULL,
                last_active_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_sessions (
                session_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                device_label TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS device_pairs (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                used_at TEXT
            );

            CREATE TABLE IF NOT EXISTS invites (
                token_hash TEXT PRIMARY KEY,
                role TEXT NOT NULL DEFAULT 'member',
                label TEXT DEFAULT '',
                created_by TEXT,
                created_at TEXT NOT NULL,
                used_at TEXT
            );

            CREATE TABLE IF NOT EXISTS transmitters (
                id TEXT PRIMARY KEY,
                short_code TEXT NOT NULL,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                is_club_asset INTEGER NOT NULL DEFAULT 0,
                name TEXT NOT NULL,
                protocol TEXT DEFAULT '',
                photo_path TEXT,
                total_hours REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                UNIQUE(owner_id, short_code)
            );

            CREATE TABLE IF NOT EXISTS models (
                id TEXT PRIMARY KEY,
                short_code TEXT NOT NULL,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                is_club_asset INTEGER NOT NULL DEFAULT 0,
                name TEXT NOT NULL,
                model_type TEXT DEFAULT 'Fixed-Wing',
                default_transmitter_id TEXT,
                default_flight_mins INTEGER NOT NULL DEFAULT 7,
                photo_path TEXT,
                total_flights INTEGER NOT NULL DEFAULT 0,
                total_air_mins INTEGER NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                UNIQUE(owner_id, short_code)
            );

            CREATE TABLE IF NOT EXISTS batteries (
                id TEXT PRIMARY KEY,
                short_code TEXT NOT NULL,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                is_club_asset INTEGER NOT NULL DEFAULT 0,
                label TEXT NOT NULL,
                cell_count INTEGER NOT NULL DEFAULT 3,
                capacity_mah INTEGER NOT NULL DEFAULT 2200,
                status TEXT NOT NULL DEFAULT 'READY',
                cycle_count INTEGER NOT NULL DEFAULT 0,
                last_model_id TEXT,
                last_ir_mohms TEXT DEFAULT '',
                status_updated_at TEXT NOT NULL,
                photo_path TEXT,
                notes TEXT DEFAULT '',
                UNIQUE(owner_id, short_code)
            );

            CREATE TABLE IF NOT EXISTS locations (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                is_club_asset INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL,
                radius_meters INTEGER NOT NULL DEFAULT 400,
                site_type TEXT DEFAULT 'Outdoor',
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS logs (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                logged_by_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                battery_id TEXT,
                model_id TEXT,
                transmitter_id TEXT,
                location_name TEXT DEFAULT '',
                flight_mins INTEGER DEFAULT 0,
                end_voltage REAL,
                cell_ir_mohms TEXT DEFAULT '',
                photo_path TEXT,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS maintenance_rules (
                id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                asset_type TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                title TEXT NOT NULL,
                interval_flights INTEGER,
                interval_days INTEGER,
                last_done_at TEXT NOT NULL,
                last_done_flights INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS maintenance_logs (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                asset_type TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                rule_id TEXT,
                category TEXT NOT NULL DEFAULT 'General',
                summary TEXT NOT NULL,
                flights_at_event INTEGER NOT NULL DEFAULT 0,
                photo_path TEXT,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS support_requests (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                category TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            );
            """
        )

        add_col(db, "batteries", "chemistry TEXT DEFAULT 'LiPo'")
        add_col(db, "batteries", "parallel_count INTEGER NOT NULL DEFAULT 1")
        add_col(db, "batteries", "charge_c REAL")
        add_col(db, "batteries", "discharge_c INTEGER")
        add_col(db, "batteries", "weight_g INTEGER")
        add_col(db, "batteries", "pack_role TEXT NOT NULL DEFAULT 'flight'")
        add_col(db, "batteries", "max_flights_per_charge INTEGER NOT NULL DEFAULT 1")
        add_col(db, "batteries", "flights_since_charge INTEGER NOT NULL DEFAULT 0")
        add_col(db, "batteries", "last_mah_used INTEGER")
        add_col(db, "batteries", "last_mah_replaced INTEGER")

        add_col(db, "models", "power_source TEXT NOT NULL DEFAULT 'Electric'")
        add_col(db, "models", "min_cells INTEGER")
        add_col(db, "models", "max_cells INTEGER")
        add_col(db, "models", "packs_per_flight INTEGER NOT NULL DEFAULT 1")
        add_col(db, "models", "min_mah INTEGER")
        add_col(db, "models", "max_mah INTEGER")
        add_col(db, "models", "rx_battery_id TEXT")
        add_col(db, "models", "rx_battery_2_id TEXT")
        add_col(db, "models", "weight_kg REAL")
        add_col(db, "models", "official_id TEXT DEFAULT ''")
        add_col(db, "models", "preferred_battery_ids TEXT DEFAULT '[]'")

        add_col(db, "logs", "per_cell_voltage REAL")
        add_col(db, "logs", "mah_used INTEGER")
        add_col(db, "logs", "mah_replaced INTEGER")
        add_col(db, "logs", "capacity_pct INTEGER")
        add_col(db, "logs", "override_note TEXT DEFAULT ''")
        add_col(db, "logs", "weather_summary TEXT DEFAULT ''")

        add_col(db, "models", "active_fault TEXT DEFAULT ''")
        add_col(db, "batteries", "active_fault TEXT DEFAULT ''")
        add_col(db, "transmitters", "active_fault TEXT DEFAULT ''")
        add_col(db, "logs", "mah_estimated INTEGER NOT NULL DEFAULT 0")
        add_col(db, "invites", "user_id TEXT")

        db.execute("UPDATE batteries SET status = 'DISCHARGED' WHERE status = 'FLOWN'")

        admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
        if admin_count == 0:
            raw_token = secrets.token_urlsafe(24)
            db.execute(
                "INSERT INTO invites (token_hash, role, label, created_at) VALUES (?, 'admin', 'Initial Admin', ?)",
                (hash_token(raw_token), now_iso()),
            )
            print(f"\n=== ADMIN BOOTSTRAP LINK ===\n{APP_BASE_URL}/join/{raw_token}\n============================\n", flush=True)

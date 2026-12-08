import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal, Optional

import segno
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8095").rstrip("/")
CLUB_NAME = os.getenv("CLUB_NAME", "RC Flying Club")
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
PHOTOS_DIR = DATA_DIR / "photos"
DB_PATH = DATA_DIR / "rc_logger.db"

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PHOTOS_DIR.mkdir(parents=True, exist_ok=True)

CODE_RE = re.compile(r"^[BMT]\d{2,3}$", re.IGNORECASE)
MAX_IMPORT_BYTES = 5 * 1024 * 1024
WEATHER_CACHE_TTL = 1200
_WEATHER_CACHE: dict[str, tuple[float, str]] = {}


def _deg_to_compass(deg: float) -> str:
    dirs = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    return dirs[int((float(deg) % 360) / 22.5 + 0.5) % 16]


def fetch_site_weather(db: sqlite3.Connection, uid: str, location_name: str) -> str:
    loc_name = (location_name or "").strip()
    if not loc_name:
        return ""
    row = db.execute(
        """
        SELECT id, latitude, longitude FROM locations
        WHERE (owner_id = ? OR is_club_asset = 1) AND LOWER(name) = LOWER(?)
        LIMIT 1
        """,
        (uid, loc_name),
    ).fetchone()
    if not row or row["latitude"] is None or row["longitude"] is None:
        return ""
    cache_key = f"{round(float(row['latitude']), 4)},{round(float(row['longitude']), 4)}"
    now_ts = time.monotonic()
    cached = _WEATHER_CACHE.get(cache_key)
    if cached and (now_ts - cached[0]) < WEATHER_CACHE_TTL:
        return cached[1]
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={float(row['latitude'])}&longitude={float(row['longitude'])}"
            f"&current=temperature_2m,wind_speed_10m,wind_gusts_10m,wind_direction_10m&wind_speed_unit=mph"
        )
        with urllib.request.urlopen(url, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cur = data.get("current") or {}
        wind = cur.get("wind_speed_10m")
        gusts = cur.get("wind_gusts_10m")
        wdir = cur.get("wind_direction_10m")
        temp = cur.get("temperature_2m")
        parts = []
        if wind is not None:
            w_str = f"{round(float(wind))} mph"
            if gusts is not None:
                w_str += f" (G{round(float(gusts))})"
            if wdir is not None:
                deg_i = round(float(wdir)) % 360
                w_str += f" {_deg_to_compass(deg_i)} ({deg_i}°)"
            parts.append(w_str)
        elif wdir is not None:
            deg_i = round(float(wdir)) % 360
            parts.append(f"Wind {_deg_to_compass(deg_i)} ({deg_i}°)")
        if temp is not None:
            parts.append(f"{round(float(temp))}°C")
        summary = " · ".join(parts)
        if summary:
            _WEATHER_CACHE[cache_key] = (now_ts, summary)
        return summary
    except Exception:
        return ""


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


app = FastAPI(title=f"{CLUB_NAME} RC Logger")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@app.on_event("startup")
def on_startup():
    init_db()


def set_session_cookie(response: Response, raw_session: str):
    response.set_cookie(
        key="rc_session",
        value=raw_session,
        max_age=365 * 24 * 3600,
        httponly=True,
        secure=APP_BASE_URL.startswith("https://"),
        samesite="lax",
    )


def get_current_user(request: Request):
    raw_session = request.cookies.get("rc_session")
    if not raw_session:
        raise HTTPException(status_code=401, detail="Not signed in")
    s_hash = hash_token(raw_session)
    with get_db() as db:
        row = db.execute(
            """
            SELECT u.* FROM users u
            JOIN user_sessions s ON s.user_id = u.id
            WHERE s.session_hash = ?
            """,
            (s_hash,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid session")
        db.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now_iso(), row["id"]))
        user = dict(row)
        user["current_session_hash"] = s_hash
        return user


def require_admin(user=Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


# --- Payloads ---
class JoinPayload(BaseModel):
    display_name: str = ""


class SupportPayload(BaseModel):
    category: Literal["Privacy / Data Request", "Complaint", "Feedback / Bug"]
    message: str


class RoleUpdatePayload(BaseModel):
    role: Literal["member", "admin"]


class LogPayload(BaseModel):
    event_type: str
    battery_ids: List[str] = []
    rx_battery_ids: List[str] = []
    model_id: Optional[str] = None
    transmitter_id: Optional[str] = None
    location_name: str = ""
    flight_mins: int = 0
    end_voltage: Optional[float] = None
    mah_used: Optional[int] = None
    mah_estimated: Optional[bool] = False
    mah_replaced: Optional[int] = None
    cell_ir_mohms: Optional[str | float] = ""
    weather_summary: str = ""
    override_mode: Optional[str] = None
    override_note: str = ""
    photo_path: Optional[str] = None
    notes: str = ""
    timestamp: Optional[str] = None


class TelemetryUpdatePayload(BaseModel):
    end_voltage: Optional[float] = None
    mah_used: Optional[int] = None
    notes: Optional[str] = None


class BatteryPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    label: str
    chemistry: str = "LiPo"
    cell_count: int = 3
    parallel_count: int = 1
    capacity_mah: int = 2200
    charge_c: Optional[float] = None
    discharge_c: Optional[int] = None
    weight_g: Optional[int] = None
    pack_role: str = "flight"
    max_flights_per_charge: int = 1
    flights_since_charge: int = 0
    status: str = "READY"
    cycle_count: int = 0
    last_model_id: Optional[str] = None
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class ModelPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    name: str
    model_type: str = "Fixed-Wing"
    power_source: str = "Electric"
    min_cells: Optional[int] = None
    max_cells: Optional[int] = None
    packs_per_flight: int = 1
    min_mah: Optional[int] = None
    max_mah: Optional[int] = None
    rx_battery_id: Optional[str] = None
    rx_battery_2_id: Optional[str] = None
    preferred_battery_ids: List[str] = Field(default_factory=list)
    default_transmitter_id: Optional[str] = None
    default_flight_mins: int = 7
    weight_kg: Optional[float] = None
    official_id: str = ""
    total_flights: int = 0
    total_air_mins: int = 0
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class PreferredBatteryPayload(BaseModel):
    battery_id: str


class TransmitterPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    name: str
    protocol: str = ""
    total_hours: float = 0.0
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class LocationPayload(BaseModel):
    name: str
    latitude: float
    longitude: float
    radius_meters: int = 400
    site_type: str = "Outdoor"
    is_club_asset: bool = True
    notes: str = ""


class MaintenanceRulePayload(BaseModel):
    asset_type: str
    asset_id: str
    title: str
    interval_flights: Optional[int] = None
    interval_days: Optional[int] = None


class MaintenanceLogPayload(BaseModel):
    asset_type: str
    asset_id: str
    rule_id: Optional[str] = None
    category: str = "General"
    summary: str
    photo_path: Optional[str] = None
    notes: str = ""


class InvitePayload(BaseModel):
    label: str = ""
    role: str = "member"


# --- Strict Pydantic Schemas for Safe JSON Backup Restoration ---
class ImportTx(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="T01", max_length=10)
    name: str = Field(min_length=1, max_length=100)
    protocol: str = Field(default="", max_length=60)
    total_hours: float = Field(default=0.0, ge=0, le=100000)
    notes: str = Field(default="", max_length=1000)


class ImportBattery(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="B01", max_length=10)
    label: str = Field(min_length=1, max_length=120)
    chemistry: str = Field(default="LiPo", max_length=20)
    cell_count: int = Field(default=3, ge=1, le=24)
    parallel_count: int = Field(default=1, ge=1, le=16)
    capacity_mah: int = Field(default=2200, ge=50, le=100000)
    charge_c: Optional[float] = Field(default=None, ge=0, le=50)
    discharge_c: Optional[int] = Field(default=None, ge=0, le=500)
    weight_g: Optional[int] = Field(default=None, ge=0, le=50000)
    pack_role: Literal["flight", "rx", "tx"] = "flight"
    max_flights_per_charge: int = Field(default=1, ge=1, le=100)
    flights_since_charge: int = Field(default=0, ge=0, le=500)
    status: Literal["READY", "FLOWN", "DISCHARGED", "STORAGE"] = "READY"
    cycle_count: int = Field(default=0, ge=0, le=10000)
    last_model_id: Optional[str] = Field(default=None, max_length=64)
    last_ir_mohms: str = Field(default="", max_length=120)
    last_mah_used: Optional[int] = Field(default=None, ge=0, le=100000)
    last_mah_replaced: Optional[int] = Field(default=None, ge=0, le=100000)
    status_updated_at: Optional[str] = Field(default=None, max_length=40)
    notes: str = Field(default="", max_length=1000)


class ImportModel(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="M01", max_length=10)
    name: str = Field(min_length=1, max_length=120)
    model_type: str = Field(default="Fixed-Wing", max_length=60)
    power_source: str = Field(default="Electric", max_length=40)
    min_cells: Optional[int] = Field(default=None, ge=1, le=24)
    max_cells: Optional[int] = Field(default=None, ge=1, le=24)
    packs_per_flight: int = Field(default=1, ge=1, le=2)
    min_mah: Optional[int] = Field(default=None, ge=50, le=100000)
    max_mah: Optional[int] = Field(default=None, ge=50, le=100000)
    rx_battery_id: Optional[str] = Field(default=None, max_length=64)
    rx_battery_2_id: Optional[str] = Field(default=None, max_length=64)
    preferred_battery_ids: List[str] = Field(default_factory=list, max_length=200)
    default_transmitter_id: Optional[str] = Field(default=None, max_length=64)
    default_flight_mins: int = Field(default=7, ge=1, le=600)
    weight_kg: Optional[float] = Field(default=None, ge=0, le=500)
    official_id: str = Field(default="", max_length=60)
    total_flights: int = Field(default=0, ge=0, le=100000)
    total_air_mins: int = Field(default=0, ge=0, le=1000000)
    notes: str = Field(default="", max_length=1000)


class ImportLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_meters: int = Field(default=400, ge=50, le=10000)
    site_type: str = Field(default="Outdoor", max_length=40)
    notes: str = Field(default="", max_length=500)


class ImportLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    timestamp: str = Field(min_length=10, max_length=40)
    event_type: Literal["FLIGHT", "CHARGE", "STORAGE", "DISCHARGE", "IR_CHECK"]
    battery_id: Optional[str] = Field(default=None, max_length=64)
    model_id: Optional[str] = Field(default=None, max_length=64)
    transmitter_id: Optional[str] = Field(default=None, max_length=64)
    location_name: str = Field(default="", max_length=100)
    flight_mins: int = Field(default=0, ge=0, le=600)
    end_voltage: Optional[float] = Field(default=None, ge=0, le=200)
    per_cell_voltage: Optional[float] = Field(default=None, ge=0, le=10)
    mah_used: Optional[int] = Field(default=None, ge=0, le=100000)
    mah_replaced: Optional[int] = Field(default=None, ge=0, le=100000)
    capacity_pct: Optional[int] = Field(default=None, ge=0, le=500)
    cell_ir_mohms: str = Field(default="", max_length=120)
    override_note: str = Field(default="", max_length=200)
    weather_summary: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)


class ImportMaintRule(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    asset_type: Literal["model", "battery", "transmitter"]
    asset_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=150)
    interval_flights: Optional[int] = Field(default=None, ge=1, le=10000)
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    last_done_at: Optional[str] = Field(default=None, max_length=40)
    last_done_flights: int = Field(default=0, ge=0, le=100000)


class ImportMaintLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    timestamp: str = Field(min_length=10, max_length=40)
    asset_type: Literal["model", "battery", "transmitter"]
    asset_id: str = Field(min_length=1, max_length=64)
    rule_id: Optional[str] = Field(default=None, max_length=64)
    category: str = Field(default="General", max_length=60)
    summary: str = Field(min_length=1, max_length=300)
    flights_at_event: int = Field(default=0, ge=0, le=100000)
    notes: str = Field(default="", max_length=1000)


class AccountBackupBundle(BaseModel):
    model_config = ConfigDict(extra="ignore")
    transmitters: List[ImportTx] = Field(default_factory=list, max_length=200)
    batteries: List[ImportBattery] = Field(default_factory=list, max_length=500)
    models: List[ImportModel] = Field(default_factory=list, max_length=300)
    locations: List[ImportLocation] = Field(default_factory=list, max_length=100)
    logs: List[ImportLog] = Field(default_factory=list, max_length=10000)
    maintenance_rules: List[ImportMaintRule] = Field(default_factory=list, max_length=500)
    maintenance_logs: List[ImportMaintLog] = Field(default_factory=list, max_length=2000)


def allocate_short_code(prefix: str, desired: str, used: set[str]) -> str:
    clean = desired.strip().upper()
    if re.match(rf"^{prefix}\d{{2,3}}$", clean) and clean not in used:
        used.add(clean)
        return clean
    for i in range(1, 1000):
        candidate = f"{prefix}{i:02d}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise HTTPException(status_code=400, detail=f"No free {prefix} short codes available")


def restore_backup_for_user(db, target_user_id: str, raw_bytes: bytes) -> dict:
    try:
        parsed_json = json.loads(raw_bytes.decode("utf-8"))
        bundle = AccountBackupBundle.model_validate(parsed_json)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON file: {exc}")
    except ValidationError as exc:
        first_err = exc.errors()[0] if exc.errors() else {"loc": (), "msg": "Invalid structure"}
        loc_str = ".".join(str(x) for x in first_err.get("loc", ()))
        raise HTTPException(status_code=400, detail=f"Backup validation failed at '{loc_str}': {first_err.get('msg')}")

    used_tx = {r[0] for r in db.execute("SELECT short_code FROM transmitters WHERE owner_id = ?", (target_user_id,)).fetchall()}
    used_bat = {r[0] for r in db.execute("SELECT short_code FROM batteries WHERE owner_id = ?", (target_user_id,)).fetchall()}
    used_mod = {r[0] for r in db.execute("SELECT short_code FROM models WHERE owner_id = ?", (target_user_id,)).fetchall()}
    existing_sites = {r[0].lower() for r in db.execute("SELECT name FROM locations WHERE owner_id = ? OR is_club_asset = 1", (target_user_id,)).fetchall()}

    tx_map: dict[str, str] = {}
    bat_map: dict[str, str] = {}
    mod_map: dict[str, str] = {}
    rule_map: dict[str, str] = {}
    code_renames: list[str] = []

    for t in bundle.transmitters:
        new_id = f"tx_{uuid.uuid4().hex[:10]}"
        code = allocate_short_code("T", t.short_code, used_tx)
        if code != t.short_code.strip().upper():
            code_renames.append(f"{t.short_code}->{code}")
        if t.id:
            tx_map[t.id] = new_id
        db.execute(
            """
            INSERT INTO transmitters (id, short_code, owner_id, is_club_asset, name, protocol, photo_path, total_hours, notes)
            VALUES (?, ?, ?, 0, ?, ?, NULL, ?, ?)
            """,
            (new_id, code, target_user_id, t.name.strip(), t.protocol.strip(), t.total_hours, t.notes.strip()),
        )

    pending_bat_model_links: list[tuple[str, str]] = []
    for b in bundle.batteries:
        new_id = f"bat_{uuid.uuid4().hex[:10]}"
        code = allocate_short_code("B", b.short_code, used_bat)
        if code != b.short_code.strip().upper():
            code_renames.append(f"{b.short_code}->{code}")
        if b.id:
            bat_map[b.id] = new_id
        if b.last_model_id:
            pending_bat_model_links.append((new_id, b.last_model_id))
        db.execute(
            """
            INSERT INTO batteries (id, short_code, owner_id, is_club_asset, label, chemistry, cell_count, parallel_count,
                                   capacity_mah, charge_c, discharge_c, weight_g, pack_role, max_flights_per_charge,
                                   flights_since_charge, status, cycle_count, last_model_id, last_ir_mohms,
                                   last_mah_used, last_mah_replaced, status_updated_at, photo_path, notes)
            VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, NULL, ?)
            """,
            (
                new_id, code, target_user_id, b.label.strip(), b.chemistry.strip(), b.cell_count, b.parallel_count,
                b.capacity_mah, b.charge_c, b.discharge_c, b.weight_g, b.pack_role, b.max_flights_per_charge,
                b.flights_since_charge, b.status, b.cycle_count, b.last_ir_mohms.strip(),
                b.last_mah_used, b.last_mah_replaced, b.status_updated_at or now_iso(), b.notes.strip(),
            ),
        )

    for m in bundle.models:
        new_id = f"mod_{uuid.uuid4().hex[:10]}"
        code = allocate_short_code("M", m.short_code, used_mod)
        if code != m.short_code.strip().upper():
            code_renames.append(f"{m.short_code}->{code}")
        if m.id:
            mod_map[m.id] = new_id
        db.execute(
            """
            INSERT INTO models (id, short_code, owner_id, is_club_asset, name, model_type, power_source,
                                min_cells, max_cells, packs_per_flight, min_mah, max_mah, rx_battery_id, rx_battery_2_id,
                                preferred_battery_ids, default_transmitter_id, default_flight_mins, weight_kg, official_id,
                                total_flights, total_air_mins, photo_path, notes)
            VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                new_id, code, target_user_id, m.name.strip(), m.model_type.strip(), m.power_source.strip(),
                m.min_cells, m.max_cells, m.packs_per_flight, m.min_mah, m.max_mah,
                bat_map.get(m.rx_battery_id or ""), bat_map.get(m.rx_battery_2_id or ""),
                json.dumps([bat_map[bid] for bid in m.preferred_battery_ids if bid in bat_map]),
                tx_map.get(m.default_transmitter_id or ""), m.default_flight_mins, m.weight_kg,
                m.official_id.strip(), m.total_flights, m.total_air_mins, m.notes.strip(),
            ),
        )

    for new_bat_id, old_mod_id in pending_bat_model_links:
        mapped_mod = mod_map.get(old_mod_id)
        if mapped_mod:
            db.execute("UPDATE batteries SET last_model_id = ? WHERE id = ?", (mapped_mod, new_bat_id))

    imported_sites = 0
    for loc in bundle.locations:
        if loc.name.strip().lower() in existing_sites:
            continue
        existing_sites.add(loc.name.strip().lower())
        imported_sites += 1
        db.execute(
            """
            INSERT INTO locations (id, owner_id, is_club_asset, name, latitude, longitude, radius_meters, site_type, notes)
            VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (f"loc_{uuid.uuid4().hex[:10]}", target_user_id, loc.name.strip(), loc.latitude, loc.longitude, loc.radius_meters, loc.site_type.strip(), loc.notes.strip()),
        )

    for l in bundle.logs:
        db.execute(
            """
            INSERT INTO logs (id, timestamp, logged_by_user_id, event_type, battery_id, model_id,
                              transmitter_id, location_name, flight_mins, end_voltage, per_cell_voltage,
                              mah_used, mah_replaced, capacity_pct, cell_ir_mohms, override_note, weather_summary, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                f"log_{uuid.uuid4().hex[:12]}", l.timestamp, target_user_id, l.event_type,
                bat_map.get(l.battery_id or ""), mod_map.get(l.model_id or ""), tx_map.get(l.transmitter_id or ""),
                l.location_name.strip(), l.flight_mins, l.end_voltage, l.per_cell_voltage,
                l.mah_used, l.mah_replaced, l.capacity_pct, l.cell_ir_mohms.strip(),
                l.override_note.strip(), l.weather_summary.strip(), l.notes.strip(),
            ),
        )

    asset_lookup = {"model": mod_map, "battery": bat_map, "transmitter": tx_map}
    imported_rules = 0
    for r in bundle.maintenance_rules:
        mapped_asset = asset_lookup[r.asset_type].get(r.asset_id)
        if not mapped_asset:
            continue
        new_rule_id = f"mrl_{uuid.uuid4().hex[:10]}"
        if r.id:
            rule_map[r.id] = new_rule_id
        imported_rules += 1
        db.execute(
            """
            INSERT INTO maintenance_rules (id, owner_id, asset_type, asset_id, title, interval_flights, interval_days, last_done_at, last_done_flights)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_rule_id, target_user_id, r.asset_type, mapped_asset, r.title.strip(), r.interval_flights, r.interval_days, r.last_done_at or now_iso(), r.last_done_flights),
        )

    imported_mlogs = 0
    for ml in bundle.maintenance_logs:
        mapped_asset = asset_lookup[ml.asset_type].get(ml.asset_id)
        if not mapped_asset:
            continue
        imported_mlogs += 1
        db.execute(
            """
            INSERT INTO maintenance_logs (id, timestamp, owner_id, asset_type, asset_id, rule_id, category, summary, flights_at_event, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (f"mlg_{uuid.uuid4().hex[:10]}", ml.timestamp, target_user_id, ml.asset_type, mapped_asset, rule_map.get(ml.rule_id or ""), ml.category.strip(), ml.summary.strip(), ml.flights_at_event, ml.notes.strip()),
        )

    return {
        "models": len(bundle.models),
        "batteries": len(bundle.batteries),
        "transmitters": len(bundle.transmitters),
        "logs": len(bundle.logs),
        "sites": imported_sites,
        "maintenance_rules": imported_rules,
        "maintenance_logs": imported_mlogs,
        "code_renames": code_renames,
    }


def erase_user_and_photos(db, uid: str):
    photo_rows = db.execute(
        """
        SELECT photo_path FROM batteries WHERE owner_id = ? AND photo_path IS NOT NULL
        UNION SELECT photo_path FROM models WHERE owner_id = ? AND photo_path IS NOT NULL
        UNION SELECT photo_path FROM transmitters WHERE owner_id = ? AND photo_path IS NOT NULL
        UNION SELECT photo_path FROM logs WHERE logged_by_user_id = ? AND photo_path IS NOT NULL
        UNION SELECT photo_path FROM maintenance_logs WHERE owner_id = ? AND photo_path IS NOT NULL
        """,
        (uid, uid, uid, uid, uid),
    ).fetchall()
    for pr in photo_rows:
        (PHOTOS_DIR / Path(pr["photo_path"]).name).unlink(missing_ok=True)
    db.execute("DELETE FROM users WHERE id = ?", (uid,))


# --- Auth, Multi-Device Pairing & Privacy ---
@app.post("/api/join/{token}")
def redeem_invite(token: str, payload: JoinPayload, request: Request, response: Response):
    t_hash = hash_token(token.strip())
    with get_db() as db:
        inv = db.execute("SELECT * FROM invites WHERE token_hash = ? AND used_at IS NULL", (t_hash,)).fetchone()
        if not inv:
            raise HTTPException(status_code=400, detail="Invite link is invalid or already used")
        raw_session = secrets.token_urlsafe(32)
        ts = now_iso()
        ua = request.headers.get("user-agent", "Primary Device")[:60]
        if inv["user_id"]:
            existing = db.execute("SELECT id FROM users WHERE id = ?", (inv["user_id"],)).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Target member account no longer exists")
            user_id = existing["id"]
            db.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (ts, user_id))
        else:
            name = payload.display_name.strip()
            if not name or len(name) > 50:
                raise HTTPException(status_code=400, detail="Enter a display name (1-50 chars)")
            user_id = f"usr_{uuid.uuid4().hex[:12]}"
            db.execute(
                "INSERT INTO users (id, display_name, role, created_at, last_active_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, name, inv["role"], ts, ts),
            )
        db.execute(
            "INSERT INTO user_sessions (session_hash, user_id, device_label, created_at) VALUES (?, ?, ?, ?)",
            (hash_token(raw_session), user_id, ua, ts),
        )
        db.execute("UPDATE invites SET used_at = ? WHERE token_hash = ?", (ts, t_hash))

    set_session_cookie(response, raw_session)
    return {"ok": True}


@app.post("/api/pair-device")
def create_device_pair(user=Depends(get_current_user)):
    raw_token = secrets.token_urlsafe(20)
    expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).replace(microsecond=0).isoformat()
    with get_db() as db:
        db.execute(
            "INSERT INTO device_pairs (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (hash_token(raw_token), user["id"], expires),
        )
    return {"pair_url": f"{APP_BASE_URL}/pair/{raw_token}"}


@app.post("/api/pair/{token}")
def redeem_device_pair(token: str, request: Request, response: Response):
    t_hash = hash_token(token.strip())
    ts = now_iso()
    with get_db() as db:
        pair = db.execute(
            "SELECT * FROM device_pairs WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (t_hash, ts),
        ).fetchone()
        if not pair:
            raise HTTPException(status_code=400, detail="Pairing link expired or already used")
        raw_session = secrets.token_urlsafe(32)
        ua = request.headers.get("user-agent", "Paired Device")[:60]
        db.execute(
            "INSERT INTO user_sessions (session_hash, user_id, device_label, created_at) VALUES (?, ?, ?, ?)",
            (hash_token(raw_session), pair["user_id"], ua, ts),
        )
        db.execute("UPDATE device_pairs SET used_at = ? WHERE token_hash = ?", (ts, t_hash))

    set_session_cookie(response, raw_session)
    return {"ok": True}


@app.delete("/api/sessions/{session_prefix}")
def revoke_session(session_prefix: str, user=Depends(get_current_user)):
    if len(session_prefix) < 12:
        raise HTTPException(status_code=400, detail="Invalid session identifier")
    with get_db() as db:
        db.execute(
            "DELETE FROM user_sessions WHERE user_id = ? AND session_hash LIKE ? AND session_hash != ?",
            (user["id"], f"{session_prefix}%", user["current_session_hash"]),
        )
    return {"ok": True}


@app.post("/api/invites")
def create_invite(payload: InvitePayload, admin=Depends(require_admin)):
    role = "admin" if payload.role == "admin" else "member"
    raw_token = secrets.token_urlsafe(20)
    with get_db() as db:
        db.execute(
            "INSERT INTO invites (token_hash, role, label, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (hash_token(raw_token), role, payload.label.strip(), admin["id"], now_iso()),
        )
    return {"invite_url": f"{APP_BASE_URL}/join/{raw_token}"}


@app.get("/api/invites")
def list_invites(admin=Depends(require_admin)):
    """Return all unused member invites ordered newest first."""
    with get_db() as db:
        rows = db.execute(
            "SELECT token_hash, role, label, created_at FROM invites WHERE used_at IS NULL ORDER BY created_at DESC"
        ).fetchall()
    return {"invites": [dict(r) for r in rows]}


@app.post("/api/invites/{token_hash}/reissue")
def reissue_invite(token_hash: str, admin=Depends(require_admin)):
    """Generate a fresh token for a pending unused invite and update its hash and timestamp."""
    raw_token = secrets.token_urlsafe(20)
    with get_db() as db:
        cur = db.execute(
            "UPDATE invites SET token_hash = ?, created_at = ? WHERE token_hash = ? AND used_at IS NULL",
            (hash_token(raw_token), now_iso(), token_hash),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pending invite not found")
    return {"invite_url": f"{APP_BASE_URL}/join/{raw_token}"}


@app.delete("/api/invites/{token_hash}")
def cancel_invite(token_hash: str, admin=Depends(require_admin)):
    """Delete an unused pending invite by token_hash."""
    with get_db() as db:
        cur = db.execute("DELETE FROM invites WHERE token_hash = ? AND used_at IS NULL", (token_hash,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pending invite not found")
    return {"ok": True}


# --- Admin User Management & Safe Backup Restore ---
@app.get("/api/admin/users")
def list_users(admin=Depends(require_admin)):
    now = datetime.now(timezone.utc)
    with get_db() as db:
        rows = db.execute(
            """
            SELECT u.*,
                   (SELECT COUNT(*) FROM models m WHERE m.owner_id = u.id) AS model_count,
                   (SELECT COUNT(*) FROM batteries b WHERE b.owner_id = u.id) AS battery_count,
                   (SELECT COUNT(*) FROM logs l WHERE l.logged_by_user_id = u.id) AS log_count,
                   (SELECT COUNT(*) FROM user_sessions s WHERE s.user_id = u.id) AS session_count
            FROM users u
            ORDER BY u.last_active_at DESC
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            last_dt = datetime.fromisoformat(d["last_active_at"])
            d["inactive_days"] = max(0, (now - last_dt).days)
            d["is_self"] = d["id"] == admin["id"]
            out.append(d)
    return {"users": out}


@app.patch("/api/admin/users/{target_id}/role")
def update_user_role(target_id: str, payload: RoleUpdatePayload, admin=Depends(require_admin)):
    with get_db() as db:
        target = db.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        if target["role"] == "admin" and payload.role == "member":
            admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot demote the last remaining administrator")
        db.execute("UPDATE users SET role = ? WHERE id = ?", (payload.role, target_id))
    return {"ok": True}


@app.post("/api/admin/users/{target_id}/sessions/revoke-all")
def admin_revoke_user_sessions(target_id: str, admin=Depends(require_admin)):
    with get_db() as db:
        if target_id == admin["id"]:
            db.execute("DELETE FROM user_sessions WHERE user_id = ? AND session_hash != ?", (target_id, admin["current_session_hash"]))
        else:
            db.execute("DELETE FROM user_sessions WHERE user_id = ?", (target_id,))
    return {"ok": True}


@app.delete("/api/admin/users/{target_id}")
def admin_delete_user(target_id: str, admin=Depends(require_admin)):
    if target_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Use 'Delete Account' under Data & Privacy to erase your own account")
    with get_db() as db:
        target = db.execute("SELECT id FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        erase_user_and_photos(db, target_id)
    return {"ok": True}


@app.post("/api/admin/users/{target_id}/reissue-link")
def admin_reissue_user_link(target_id: str, admin=Depends(require_admin)):
    """Create a single-use recovery/login link bound directly to an existing member account."""
    raw_token = secrets.token_urlsafe(20)
    with get_db() as db:
        target = db.execute("SELECT id, display_name, role FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        db.execute(
            "INSERT INTO invites (token_hash, role, label, created_by, created_at, user_id) VALUES (?, ?, ?, ?, ?, ?)",
            (hash_token(raw_token), target["role"], f"Recovery: {target['display_name']}", admin["id"], now_iso(), target_id),
        )
    return {"invite_url": f"{APP_BASE_URL}/join/{raw_token}"}


@app.post("/api/support")
def submit_support_request(payload: SupportPayload, user=Depends(get_current_user)):
    msg = payload.message.strip()
    if len(msg) < 10 or len(msg) > 2000:
        raise HTTPException(status_code=400, detail="Message must be between 10 and 2000 characters")
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=60)).replace(microsecond=0).isoformat()
    with get_db() as db:
        recent_count = db.execute(
            "SELECT COUNT(*) FROM support_requests WHERE user_id = ? AND created_at > ?",
            (user["id"], cutoff),
        ).fetchone()[0]
        if recent_count >= 3:
            raise HTTPException(status_code=429, detail="Rate limit exceeded: max 3 requests in 60 minutes")
        db.execute(
            "INSERT INTO support_requests (id, user_id, category, message, status, created_at) VALUES (?, ?, ?, ?, 'open', ?)",
            (f"sup_{uuid.uuid4().hex[:12]}", user["id"], payload.category, msg, now_iso()),
        )
    return {"ok": True}


@app.get("/api/admin/support")
def admin_list_support_requests(admin=Depends(require_admin)):
    with get_db() as db:
        rows = db.execute(
            """
            SELECT s.*, u.display_name AS user_name
            FROM support_requests s
            LEFT JOIN users u ON s.user_id = u.id
            ORDER BY s.created_at DESC
            """
        ).fetchall()
    return {"requests": [dict(r) for r in rows]}


@app.post("/api/admin/support/{request_id}/resolve")
def admin_resolve_support_request(request_id: str, admin=Depends(require_admin)):
    with get_db() as db:
        cur = db.execute("UPDATE support_requests SET status = 'resolved' WHERE id = ?", (request_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Support request not found")
    return {"ok": True}


@app.post("/api/import/json")
async def self_import_backup(file: UploadFile = File(...), user=Depends(get_current_user)):
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Backup file exceeds 5 MB limit")
    with get_db() as db:
        summary = restore_backup_for_user(db, user["id"], raw)
    return {"ok": True, "summary": summary}


@app.post("/api/admin/users/{target_id}/import")
async def admin_import_backup_for_user(target_id: str, file: UploadFile = File(...), admin=Depends(require_admin)):
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Backup file exceeds 5 MB limit")
    with get_db() as db:
        target = db.execute("SELECT id FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        summary = restore_backup_for_user(db, target_id, raw)
    return {"ok": True, "summary": summary}


@app.get("/about", response_class=HTMLResponse)
@app.get("/privacy", response_class=HTMLResponse)
def about_and_privacy_page():
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>About &amp; Privacy — {CLUB_NAME} RC Logger</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
</head><body><main class="container">
<h1>{CLUB_NAME} RC Logger</h1>
<p>Self-hosted Progressive Web App for the {CLUB_NAME} community to track RC models, batteries, transmitters, flight logs, maintenance intervals, and flying site weather snapshots.</p>

<h2>Open-Source &amp; Data Credits</h2>
<ul>
<li><strong>Frontend:</strong> <a href="https://alpinejs.dev/" target="_blank" rel="noopener">Alpine.js</a>, <a href="https://picocss.com/" target="_blank" rel="noopener">Pico CSS</a>, and <a href="https://github.com/cozmo/jsQR" target="_blank" rel="noopener">jsQR</a>.</li>
<li><strong>Backend &amp; PDFs:</strong> <a href="https://fastapi.tiangolo.com/" target="_blank" rel="noopener">FastAPI</a>, <a href="https://www.sqlite.org/" target="_blank" rel="noopener">SQLite</a>, <a href="https://www.reportlab.com/" target="_blank" rel="noopener">ReportLab</a>, and <a href="https://segno.readthedocs.io/" target="_blank" rel="noopener">Segno</a>.</li>
<li><strong>Weather Snapshots:</strong> <a href="https://open-meteo.com/" target="_blank" rel="noopener">Open-Meteo</a> (optional best-effort wind &amp; temperature lookup for saved flying sites).</li>
</ul>

<h2>Privacy Notice (UK GDPR)</h2>
<p><strong>Data Controller &amp; Contact:</strong> Operated at <code>{APP_BASE_URL}</code>. Logged-in members can submit privacy queries, data requests, or complaints via the in-app <strong>Privacy, Support &amp; Feedback</strong> form under <strong>Logs &amp; Account &rarr; Export &amp; Privacy</strong>. Unauthenticated visitors should speak to a <strong>Club App Administrator / Committee Member</strong> at the flying field. Requests are acknowledged within 30 days. You also have the right to lodge a complaint with the UK Information Commissioner's Office (ICO) at <a href="https://ico.org.uk" target="_blank" rel="noopener">https://ico.org.uk</a>.</p>
<h3>Minimum Data Collected</h3>
<ul>
<li><strong>Display Name / Callsign &amp; Session Cookie:</strong> Identifies your hangar and shared club logs without storing email addresses or passwords.</li>
<li><strong>Equipment &amp; Flight Logs:</strong> Models, batteries, transmitters, maintenance records, and flying site names. GPS distance checks run locally on your phone; raw GPS coordinates are not uploaded during flight logging.</li>
<li><strong>Equipment Photos:</strong> Resized on your device before upload, stripping camera EXIF/GPS metadata.</li>
</ul>
<h3>Retention &amp; Your Rights</h3>
<p>Accounts inactive for more than 24 months are deleted during annual housekeeping. Signed-in members can export all their data (CSV/JSON), restore a previous JSON export, or permanently erase their account, logs, and photos at any time from the <strong>Logs &amp; Account</strong> tab.</p>
<p><a href="/" role="button">← Back to Logger</a></p>
</main></body></html>"""


# --- State & Logging ---
def compute_due_rules(db, user_id: str):
    rules = db.execute(
        """
        SELECT r.*, m.name AS model_name, m.total_flights AS model_flights,
               t.name AS tx_name, b.label AS bat_label, b.cycle_count AS bat_cycles
        FROM maintenance_rules r
        LEFT JOIN models m ON r.asset_type = 'model' AND r.asset_id = m.id
        LEFT JOIN transmitters t ON r.asset_type = 'transmitter' AND r.asset_id = t.id
        LEFT JOIN batteries b ON r.asset_type = 'battery' AND r.asset_id = b.id
        WHERE r.owner_id = ?
        """,
        (user_id,),
    ).fetchall()
    now = datetime.now(timezone.utc)
    out = []
    for r in rules:
        d = dict(r)
        asset_name = d["model_name"] or d["tx_name"] or d["bat_label"] or d["asset_id"]
        current_count = d["model_flights"] if d["asset_type"] == "model" else (d["bat_cycles"] or 0)
        due = False
        reason = []
        if d["interval_flights"] and (current_count - d["last_done_flights"]) >= d["interval_flights"]:
            due = True
            reason.append(f"{current_count - d['last_done_flights']} flights since last check")
        if d["interval_days"]:
            last_dt = datetime.fromisoformat(d["last_done_at"])
            days = (now - last_dt).days
            if days >= d["interval_days"]:
                due = True
                reason.append(f"{days} days elapsed")
        d["asset_name"] = asset_name
        d["is_due"] = due
        d["due_reason"] = ", ".join(reason)
        out.append(d)
    return out


def _parse_id_list(raw: Optional[str]) -> List[str]:
    """Parse a JSON-encoded list of entity IDs, returning [] on empty or invalid input."""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


@app.get("/api/weather")
def get_weather_preview(location_name: str = "", user=Depends(get_current_user)):
    """Return cached or live site weather summary, never raising on offline/timeout."""
    try:
        with get_db() as db:
            summary = fetch_site_weather(db, user["id"], location_name)
        return {"weather_summary": summary or ""}
    except Exception:
        return {"weather_summary": ""}


@app.get("/api/state")
def get_state(user=Depends(get_current_user)):
    uid = user["id"]
    with get_db() as db:
        models = []
        for r in db.execute(
            "SELECT * FROM models WHERE owner_id = ? OR is_club_asset = 1 ORDER BY short_code", (uid,)
        ).fetchall():
            d = dict(r)
            d["preferred_battery_ids"] = _parse_id_list(d.get("preferred_battery_ids"))
            models.append(d)
        batteries = [dict(r) for r in db.execute(
            "SELECT * FROM batteries WHERE owner_id = ? OR is_club_asset = 1 ORDER BY short_code", (uid,)
        ).fetchall()]
        transmitters = [dict(r) for r in db.execute(
            "SELECT * FROM transmitters WHERE owner_id = ? OR is_club_asset = 1 ORDER BY short_code", (uid,)
        ).fetchall()]
        locations = [dict(r) for r in db.execute(
            "SELECT * FROM locations WHERE owner_id = ? OR is_club_asset = 1 ORDER BY name", (uid,)
        ).fetchall()]
        logs = [dict(r) for r in db.execute(
            """
            SELECT l.*, u.display_name AS pilot_name, m.name AS model_name, b.short_code AS bat_code, b.cell_count AS bat_cells, b.capacity_mah AS bat_mah
            FROM logs l
            LEFT JOIN users u ON l.logged_by_user_id = u.id
            LEFT JOIN models m ON l.model_id = m.id
            LEFT JOIN batteries b ON l.battery_id = b.id
            WHERE l.logged_by_user_id = ? OR m.is_club_asset = 1 OR b.is_club_asset = 1
            ORDER BY l.timestamp DESC LIMIT 50
            """,
            (uid,),
        ).fetchall()]
        sessions = [
            {
                "prefix": r["session_hash"][:16],
                "device_label": r["device_label"],
                "created_at": r["created_at"],
                "is_current": r["session_hash"] == user["current_session_hash"],
            }
            for r in db.execute("SELECT * FROM user_sessions WHERE user_id = ? ORDER BY created_at DESC", (uid,)).fetchall()
        ]
        maint_rules = compute_due_rules(db, uid)
        maint_logs = [dict(r) for r in db.execute(
            "SELECT * FROM maintenance_logs WHERE owner_id = ? ORDER BY timestamp DESC LIMIT 30", (uid,)
        ).fetchall()]

    return {
        "club_name": CLUB_NAME,
        "user": {"id": user["id"], "display_name": user["display_name"], "role": user["role"]},
        "sessions": sessions,
        "models": models,
        "batteries": batteries,
        "transmitters": transmitters,
        "locations": locations,
        "logs": logs,
        "maintenance_rules": maint_rules,
        "maintenance_logs": maint_logs,
    }


def _parse_ir_mean(raw: Optional[str]) -> Optional[float]:
    """Parse one or more numeric cell IR readings (mΩ) and return their mean."""
    if not raw:
        return None
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(raw))]
    return round(sum(nums) / len(nums), 2) if nums else None


def _parse_wind_gust(raw: Optional[str]) -> tuple[Optional[float], Optional[float]]:
    """Extract wind and gust speeds (mph) from a weather_summary string like '12 mph (G18)'."""
    if not raw:
        return None, None
    w_m = re.search(r"(\d+(?:\.\d+)?)\s*mph", raw, re.IGNORECASE)
    g_m = re.search(r"\(G(\d+(?:\.\d+)?)\)", raw, re.IGNORECASE)
    return (float(w_m.group(1)) if w_m else None, float(g_m.group(1)) if g_m else None)


@app.get("/api/analytics")
def get_analytics(user=Depends(get_current_user)):
    """Return pilot logbook summary, per-battery/model bench analytics, and admin club insights."""
    uid = user["id"]
    now = datetime.now(timezone.utc)
    cutoff_30 = (now - timedelta(days=30)).isoformat()
    cutoff_90 = (now - timedelta(days=90)).isoformat()

    with get_db() as db:
        # 1. Pilot Logbook Summary
        flight_rows = db.execute(
            """
            SELECT l.timestamp, l.flight_mins, COALESCE(NULLIF(TRIM(m.model_type), ''), 'Unlisted') AS model_type
            FROM logs l
            LEFT JOIN models m ON l.model_id = m.id
            WHERE l.logged_by_user_id = ? AND l.event_type = 'FLIGHT'
            """,
            (uid,),
        ).fetchall()

        total_flights = len(flight_rows)
        total_minutes = sum(int(r["flight_mins"] or 0) for r in flight_rows)
        flights_30d = 0
        minutes_30d = 0
        flights_90d = 0
        minutes_90d = 0
        by_type_map: dict[str, dict] = {}

        for r in flight_rows:
            mins = int(r["flight_mins"] or 0)
            ts = r["timestamp"] or ""
            if ts >= cutoff_30:
                flights_30d += 1
                minutes_30d += mins
            if ts >= cutoff_90:
                flights_90d += 1
                minutes_90d += mins
            mt = r["model_type"]
            if mt not in by_type_map:
                by_type_map[mt] = {"model_type": mt, "flights": 0, "minutes": 0}
            by_type_map[mt]["flights"] += 1
            by_type_map[mt]["minutes"] += mins

        by_model_type = sorted(by_type_map.values(), key=lambda x: x["flights"], reverse=True)

        # 2. Per-Battery Trend Series & Health
        bat_rows = db.execute(
            "SELECT * FROM batteries WHERE owner_id = ? OR is_club_asset = 1 ORDER BY short_code",
            (uid,),
        ).fetchall()
        bat_cap_map = {b["id"]: int(b["capacity_mah"] or 0) for b in bat_rows}
        battery_analytics = []

        for b in bat_rows:
            b_logs = db.execute(
                """
                SELECT event_type, flight_mins, mah_used, mah_replaced, cell_ir_mohms
                FROM logs
                WHERE battery_id = ? AND (logged_by_user_id = ? OR ? = 1)
                ORDER BY timestamp ASC
                """,
                (b["id"], uid, int(b["is_club_asset"] or 0)),
            ).fetchall()

            ir_series: list[float] = []
            cap_pct_series: list[float] = []
            burn_rates: list[float] = []
            cap = int(b["capacity_mah"] or 0)

            for r in b_logs:
                ir_val = _parse_ir_mean(r["cell_ir_mohms"])
                if ir_val is not None:
                    ir_series.append(ir_val)

                ref_mah = r["mah_used"] if r["event_type"] == "FLIGHT" else r["mah_replaced"]
                if ref_mah is None:
                    ref_mah = r["mah_used"] or r["mah_replaced"]
                if cap > 0 and ref_mah and ref_mah > 0:
                    cap_pct_series.append(round((ref_mah / cap) * 100.0, 1))

                if r["event_type"] == "FLIGHT" and (r["flight_mins"] or 0) > 0:
                    f_mah = r["mah_used"] or r["mah_replaced"]
                    if f_mah and f_mah > 0:
                        burn_rates.append(f_mah / float(r["flight_mins"]))

            battery_analytics.append({
                "id": b["id"],
                "short_code": b["short_code"],
                "label": b["label"],
                "cell_count": b["cell_count"],
                "capacity_mah": cap,
                "cycle_count": int(b["cycle_count"] or 0),
                "ir_series": ir_series[-10:],
                "cap_pct_series": cap_pct_series[-10:],
                "avg_mah_per_min": round(sum(burn_rates) / len(burn_rates), 1) if burn_rates else None,
            })

        # 3. Per-Model Burn Rate, 80% Safe Timer & Wind Envelope
        mod_rows = db.execute(
            "SELECT * FROM models WHERE owner_id = ? OR is_club_asset = 1 ORDER BY short_code",
            (uid,),
        ).fetchall()
        model_analytics = []

        for m in mod_rows:
            m_logs = db.execute(
                """
                SELECT battery_id, flight_mins, mah_used, mah_replaced, weather_summary
                FROM logs
                WHERE model_id = ? AND event_type = 'FLIGHT'
                ORDER BY timestamp ASC
                """,
                (m["id"],),
            ).fetchall()

            m_burn_rates: list[float] = []
            winds: list[float] = []
            gusts: list[float] = []
            last_bat_id: Optional[str] = None

            for r in m_logs:
                if r["battery_id"]:
                    last_bat_id = r["battery_id"]
                if (r["flight_mins"] or 0) > 0:
                    f_mah = r["mah_used"] or r["mah_replaced"]
                    if f_mah and f_mah > 0:
                        m_burn_rates.append(f_mah / float(r["flight_mins"]))
                w_val, g_val = _parse_wind_gust(r["weather_summary"])
                if w_val is not None:
                    winds.append(w_val)
                if g_val is not None:
                    gusts.append(g_val)

            avg_burn = round(sum(m_burn_rates) / len(m_burn_rates), 1) if m_burn_rates else None
            pref_ids = _parse_id_list(m["preferred_battery_ids"])
            primary_cap = next(
                (bat_cap_map[bid] for bid in pref_ids if bat_cap_map.get(bid)),
                bat_cap_map.get(last_bat_id or "", 0) or None,
            )
            rec_timer = (
                int((primary_cap * 0.8) / avg_burn)
                if (primary_cap and avg_burn and avg_burn > 0)
                else None
            )

            model_analytics.append({
                "id": m["id"],
                "short_code": m["short_code"],
                "name": m["name"],
                "power_source": m["power_source"],
                "total_flights": int(m["total_flights"] or 0),
                "avg_mah_per_min": avg_burn,
                "recommended_timer_mins": rec_timer,
                "max_wind_mph": max(winds) if winds else None,
                "max_gust_mph": max(gusts) if gusts else None,
            })

        # 4. Club & Safety Officer Insights (Admin Only, Anonymised)
        club_insights = None
        if user["role"] == "admin":
            fault_rows = db.execute(
                """
                SELECT asset_type, summary, COUNT(*) AS count
                FROM maintenance_logs
                WHERE category = 'Fault'
                GROUP BY asset_type, summary
                ORDER BY count DESC
                LIMIT 10
                """
            ).fetchall()
            active_fault_counts = {
                "models": db.execute("SELECT COUNT(*) FROM models WHERE COALESCE(active_fault, '') != ''").fetchone()[0],
                "batteries": db.execute("SELECT COUNT(*) FROM batteries WHERE COALESCE(active_fault, '') != ''").fetchone()[0],
                "transmitters": db.execute("SELECT COUNT(*) FROM transmitters WHERE COALESCE(active_fault, '') != ''").fetchone()[0],
            }
            site_rows = db.execute(
                """
                SELECT COALESCE(NULLIF(TRIM(location_name), ''), 'Unlisted') AS site_name,
                       COUNT(*) AS flights,
                       COALESCE(SUM(flight_mins), 0) AS minutes
                FROM logs
                WHERE event_type = 'FLIGHT'
                GROUP BY site_name
                ORDER BY flights DESC
                LIMIT 15
                """
            ).fetchall()
            trainer_row = db.execute(
                """
                SELECT COUNT(*) AS model_count,
                       COALESCE(SUM(total_flights), 0) AS total_flights,
                       COALESCE(SUM(total_air_mins), 0) AS total_mins,
                       COALESCE(SUM(CASE WHEN COALESCE(active_fault, '') != '' THEN 1 ELSE 0 END), 0) AS active_fault_count
                FROM models
                WHERE model_type = 'Trainer'
                """
            ).fetchone()

            club_insights = {
                "fault_trends": [dict(r) for r in fault_rows],
                "active_fault_counts": active_fault_counts,
                "site_utilisation": [
                    {
                        "site_name": r["site_name"],
                        "flights": int(r["flights"]),
                        "hours": round(int(r["minutes"]) / 60.0, 1),
                    }
                    for r in site_rows
                ],
                "trainer_summary": {
                    "model_count": int(trainer_row["model_count"] or 0),
                    "total_flights": int(trainer_row["total_flights"] or 0),
                    "total_hours": round(int(trainer_row["total_mins"] or 0) / 60.0, 1),
                    "active_fault_count": int(trainer_row["active_fault_count"] or 0),
                },
            }

    return {
        "logbook": {
            "total_flights": total_flights,
            "total_minutes": total_minutes,
            "total_hours": round(total_minutes / 60.0, 1),
            "flights_30d": flights_30d,
            "minutes_30d": minutes_30d,
            "flights_90d": flights_90d,
            "minutes_90d": minutes_90d,
            "by_model_type": by_model_type,
        },
        "batteries": battery_analytics,
        "models": model_analytics,
        "club_insights": club_insights,
    }


@app.post("/api/log")
def create_log(payload: LogPayload, user=Depends(get_current_user)):
    ev = payload.event_type.upper()
    if ev not in {"FLIGHT", "CHARGE", "STORAGE", "DISCHARGE", "IR_CHECK", "MAINTENANCE", "FAULT", "REPAIR"}:
        raise HTTPException(status_code=400, detail="Invalid event_type")
    ts = payload.timestamp or now_iso()
    uid = user["id"]
    bat_ids = payload.battery_ids or [None]
    created_log_ids = []
    alerts = []

    with get_db() as db:
        weather_summary = (fetch_site_weather(db, uid, payload.location_name) or payload.weather_summary.strip()) if ev == "FLIGHT" else ""
        cell_ir_str = str(payload.cell_ir_mohms).strip() if payload.cell_ir_mohms is not None else ""
        is_mah_est = 1 if (ev == "FLIGHT" and payload.mah_estimated and payload.mah_used is not None) else 0
        bat_rows = {
            bid: db.execute("SELECT * FROM batteries WHERE id = ?", (bid,)).fetchone()
            for bid in bat_ids if bid
        }
        total_cap = sum((r["capacity_mah"] or 0) for r in bat_rows.values() if r)
        is_multi_replace = ev in ("CHARGE", "STORAGE") and payload.mah_replaced is not None and len(bat_ids) > 1

        for bid in bat_ids:
            bat_row = bat_rows.get(bid) if bid else None
            pack_mah_replaced = payload.mah_replaced
            if is_multi_replace and payload.mah_replaced is not None:
                if total_cap > 0 and bat_row and bat_row["capacity_mah"]:
                    pack_mah_replaced = round(payload.mah_replaced * (bat_row["capacity_mah"] / total_cap))
                else:
                    pack_mah_replaced = round(payload.mah_replaced / len(bat_ids))

            per_cell = None
            cap_pct = None
            if bat_row:
                if payload.end_voltage and bat_row["cell_count"]:
                    per_cell = round(payload.end_voltage / bat_row["cell_count"], 2)
                ref_mah = payload.mah_used if ev == "FLIGHT" else pack_mah_replaced
                if ref_mah and bat_row["capacity_mah"]:
                    cap_pct = round((ref_mah / bat_row["capacity_mah"]) * 100)

            log_id = f"log_{uuid.uuid4().hex[:12]}"
            created_log_ids.append(log_id)
            db.execute(
                """
                INSERT INTO logs (id, timestamp, logged_by_user_id, event_type, battery_id, model_id,
                                  transmitter_id, location_name, flight_mins, end_voltage, per_cell_voltage,
                                  mah_used, mah_estimated, mah_replaced, capacity_pct, cell_ir_mohms, override_note, weather_summary, photo_path, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    log_id, ts, uid, ev, bid, payload.model_id, payload.transmitter_id,
                    payload.location_name.strip(), payload.flight_mins if ev == "FLIGHT" else 0,
                    payload.end_voltage, per_cell, payload.mah_used, is_mah_est, pack_mah_replaced, cap_pct,
                    cell_ir_str, payload.override_note.strip(), weather_summary, payload.photo_path, payload.notes.strip(),
                ),
            )

            if bat_row:
                role = bat_row["pack_role"] or "flight"
                if ev == "FLIGHT":
                    if payload.override_mode == "missed_charge":
                        db.execute("UPDATE batteries SET cycle_count = cycle_count + 1 WHERE id = ?", (bid,))
                    if role in ("rx", "tx"):
                        new_sorties = (bat_row["flights_since_charge"] or 0) + 1
                        db.execute(
                            """
                            UPDATE batteries SET flights_since_charge = ?, last_model_id = COALESCE(?, last_model_id),
                                   last_mah_used = COALESCE(?, last_mah_used), status_updated_at = ? WHERE id = ?
                            """,
                            (new_sorties, payload.model_id, payload.mah_used, ts, bid),
                        )
                        limit = bat_row["max_flights_per_charge"] or 4
                        if new_sorties >= limit:
                            alerts.append(f"Rx/Tx Pack {bat_row['short_code']} ({bat_row['label']}) has reached {new_sorties}/{limit} flights — recharge due!")
                    else:
                        db.execute(
                            """
                            UPDATE batteries SET status = 'DISCHARGED', flights_since_charge = 0,
                                   last_model_id = COALESCE(?, last_model_id),
                                   last_mah_used = COALESCE(?, last_mah_used), status_updated_at = ? WHERE id = ?
                            """,
                            (payload.model_id, payload.mah_used, ts, bid),
                        )
                elif ev == "CHARGE":
                    cycle_inc = 0 if payload.override_mode == "topup" else 1
                    db.execute(
                        """
                        UPDATE batteries SET status = 'READY', cycle_count = cycle_count + ?, flights_since_charge = 0,
                               last_ir_mohms = COALESCE(NULLIF(?, ''), last_ir_mohms),
                               last_mah_replaced = COALESCE(?, last_mah_replaced), status_updated_at = ? WHERE id = ?
                        """,
                        (cycle_inc, cell_ir_str, pack_mah_replaced, ts, bid),
                    )
                    if pack_mah_replaced:
                        last_f = db.execute(
                            "SELECT id FROM logs WHERE battery_id = ? AND event_type = 'FLIGHT' AND mah_used IS NULL ORDER BY timestamp DESC LIMIT 1",
                            (bid,),
                        ).fetchone()
                        if last_f:
                            db.execute(
                                "UPDATE logs SET mah_used = ?, capacity_pct = ? WHERE id = ?",
                                (pack_mah_replaced, cap_pct, last_f["id"]),
                            )
                elif ev == "STORAGE":
                    db.execute(
                        """
                        UPDATE batteries SET status = 'STORAGE', flights_since_charge = 0,
                               last_ir_mohms = COALESCE(NULLIF(?, ''), last_ir_mohms),
                               last_mah_replaced = COALESCE(?, last_mah_replaced), status_updated_at = ? WHERE id = ?
                        """,
                        (cell_ir_str, pack_mah_replaced, ts, bid),
                    )
                elif ev == "DISCHARGE":
                    db.execute(
                        "UPDATE batteries SET status = 'DISCHARGED', status_updated_at = ? WHERE id = ?",
                        (ts, bid),
                    )
                elif ev == "IR_CHECK" and cell_ir_str:
                    db.execute("UPDATE batteries SET last_ir_mohms = ? WHERE id = ?", (cell_ir_str, bid))

        if ev == "FLIGHT":
            for rx_id in set(payload.rx_battery_ids):
                if rx_id in bat_ids:
                    continue
                rx_row = db.execute("SELECT * FROM batteries WHERE id = ?", (rx_id,)).fetchone()
                if rx_row:
                    new_sorties = (rx_row["flights_since_charge"] or 0) + 1
                    db.execute(
                        "UPDATE batteries SET flights_since_charge = ?, last_model_id = COALESCE(?, last_model_id), status_updated_at = ? WHERE id = ?",
                        (new_sorties, payload.model_id, ts, rx_id),
                    )
                    limit = rx_row["max_flights_per_charge"] or 4
                    if new_sorties >= limit:
                        alerts.append(f"Rx Pack {rx_row['short_code']} ({rx_row['label']}) has reached {new_sorties}/{limit} flights — recharge due!")

            if payload.model_id:
                mins = max(1, payload.flight_mins)
                db.execute(
                    "UPDATE models SET total_flights = total_flights + 1, total_air_mins = total_air_mins + ? WHERE id = ?",
                    (mins, payload.model_id),
                )
                if payload.transmitter_id:
                    db.execute(
                        "UPDATE transmitters SET total_hours = ROUND(total_hours + ?, 2) WHERE id = ?",
                        (mins / 60.0, payload.transmitter_id),
                    )
                for r in compute_due_rules(db, uid):
                    if r["is_due"] and r["asset_id"] == payload.model_id:
                        alerts.append(f"Maintenance Due on {r['asset_name']}: {r['title']} ({r['due_reason']})")

    return {"ok": True, "log_ids": created_log_ids, "alerts": alerts}


@app.patch("/api/logs/{log_id}/telemetry")
def update_log_telemetry(log_id: str, payload: TelemetryUpdatePayload, user=Depends(get_current_user)):
    with get_db() as db:
        row = db.execute("SELECT * FROM logs WHERE id = ? AND logged_by_user_id = ?", (log_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Log entry not found")
        bat = db.execute("SELECT * FROM batteries WHERE id = ?", (row["battery_id"],)).fetchone() if row["battery_id"] else None
        per_cell = round(payload.end_voltage / bat["cell_count"], 2) if (payload.end_voltage and bat and bat["cell_count"]) else None
        cap_pct = round((payload.mah_used / bat["capacity_mah"]) * 100) if (payload.mah_used and bat and bat["capacity_mah"]) else None
        db.execute(
            """
            UPDATE logs SET end_voltage = COALESCE(?, end_voltage),
                            per_cell_voltage = COALESCE(?, per_cell_voltage),
                            mah_used = COALESCE(?, mah_used),
                            capacity_pct = COALESCE(?, capacity_pct),
                            notes = COALESCE(NULLIF(?, ''), notes)
            WHERE id = ?
            """,
            (payload.end_voltage, per_cell, payload.mah_used, cap_pct, (payload.notes or "").strip(), log_id),
        )
        if bat and payload.mah_used:
            db.execute("UPDATE batteries SET last_mah_used = ? WHERE id = ?", (payload.mah_used, bat["id"]))
    return {"ok": True, "per_cell_voltage": per_cell, "capacity_pct": cap_pct}


# --- Assets & Maintenance ---
@app.post("/api/assets/batteries")
def save_battery(payload: BatteryPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^B\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Battery code must look like B01")
    bid = payload.id or f"bat_{uuid.uuid4().hex[:10]}"
    role = payload.pack_role if payload.pack_role in ("flight", "rx", "tx") else "flight"
    max_f = payload.max_flights_per_charge if role in ("rx", "tx") else 1
    sorties = max(0, payload.flights_since_charge or 0) if role in ("rx", "tx") else 0
    with get_db() as db:
        db.execute(
            """
            INSERT INTO batteries (id, short_code, owner_id, is_club_asset, label, chemistry, cell_count, parallel_count,
                                   capacity_mah, charge_c, discharge_c, weight_g, pack_role, max_flights_per_charge,
                                   flights_since_charge, status, cycle_count, last_model_id, status_updated_at, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                short_code=excluded.short_code, is_club_asset=excluded.is_club_asset, label=excluded.label,
                chemistry=excluded.chemistry, cell_count=excluded.cell_count, parallel_count=excluded.parallel_count,
                capacity_mah=excluded.capacity_mah, charge_c=excluded.charge_c, discharge_c=excluded.discharge_c,
                weight_g=excluded.weight_g, pack_role=excluded.pack_role, max_flights_per_charge=excluded.max_flights_per_charge,
                flights_since_charge=excluded.flights_since_charge, status=excluded.status, cycle_count=excluded.cycle_count,
                last_model_id=excluded.last_model_id, photo_path=COALESCE(excluded.photo_path, batteries.photo_path), notes=excluded.notes
            """,
            (
                bid, code, user["id"], int(payload.is_club_asset and user["role"] == "admin"),
                payload.label.strip(), payload.chemistry.strip(), payload.cell_count, payload.parallel_count,
                payload.capacity_mah, payload.charge_c, payload.discharge_c, payload.weight_g,
                role, max_f, sorties, payload.status.upper(), payload.cycle_count, payload.last_model_id or None,
                now_iso(), payload.photo_path, payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": bid}


@app.post("/api/assets/models")
def save_model(payload: ModelPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^M\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Model code must look like M01")
    mid = payload.id or f"mod_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        db.execute(
            """
            INSERT INTO models (id, short_code, owner_id, is_club_asset, name, model_type, power_source,
                                min_cells, max_cells, packs_per_flight, min_mah, max_mah, rx_battery_id, rx_battery_2_id,
                                preferred_battery_ids, default_transmitter_id, default_flight_mins, weight_kg, official_id,
                                total_flights, total_air_mins, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                short_code=excluded.short_code, is_club_asset=excluded.is_club_asset, name=excluded.name,
                model_type=excluded.model_type, power_source=excluded.power_source, min_cells=excluded.min_cells,
                max_cells=excluded.max_cells, packs_per_flight=excluded.packs_per_flight, min_mah=excluded.min_mah,
                max_mah=excluded.max_mah, rx_battery_id=excluded.rx_battery_id, rx_battery_2_id=excluded.rx_battery_2_id,
                preferred_battery_ids=excluded.preferred_battery_ids,
                default_transmitter_id=excluded.default_transmitter_id, default_flight_mins=excluded.default_flight_mins,
                weight_kg=excluded.weight_kg, official_id=excluded.official_id, total_flights=excluded.total_flights,
                total_air_mins=excluded.total_air_mins, photo_path=COALESCE(excluded.photo_path, models.photo_path),
                notes=excluded.notes
            """,
            (
                mid, code, user["id"], int(payload.is_club_asset and user["role"] == "admin"),
                payload.name.strip(), payload.model_type.strip(), payload.power_source.strip(),
                payload.min_cells, payload.max_cells, max(1, min(2, payload.packs_per_flight)),
                payload.min_mah, payload.max_mah, payload.rx_battery_id or None, payload.rx_battery_2_id or None,
                json.dumps(payload.preferred_battery_ids or []),
                payload.default_transmitter_id or None, payload.default_flight_mins, payload.weight_kg,
                payload.official_id.strip(), payload.total_flights, payload.total_air_mins,
                payload.photo_path, payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": mid}


@app.post("/api/assets/models/{model_id}/preferred-batteries")
def add_preferred_battery(model_id: str, payload: PreferredBatteryPayload, user=Depends(get_current_user)):
    """Append a battery ID to a model's preferred_battery_ids list."""
    with get_db() as db:
        model_row = db.execute(
            "SELECT id, preferred_battery_ids FROM models WHERE id = ? AND (owner_id = ? OR is_club_asset = 1)",
            (model_id, user["id"]),
        ).fetchone()
        if not model_row:
            raise HTTPException(status_code=404, detail="Model not found")
        bat_row = db.execute(
            "SELECT id FROM batteries WHERE id = ? AND (owner_id = ? OR is_club_asset = 1)",
            (payload.battery_id, user["id"]),
        ).fetchone()
        if not bat_row:
            raise HTTPException(status_code=404, detail="Battery not found")
        prefs = _parse_id_list(model_row["preferred_battery_ids"])
        if payload.battery_id not in prefs:
            prefs.append(payload.battery_id)
            db.execute(
                "UPDATE models SET preferred_battery_ids = ? WHERE id = ?",
                (json.dumps(prefs), model_id),
            )
    return {"ok": True, "preferred_battery_ids": prefs}


@app.post("/api/assets/transmitters")
def save_transmitter(payload: TransmitterPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^T\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Transmitter code must look like T01")
    tid = payload.id or f"tx_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        db.execute(
            """
            INSERT INTO transmitters (id, short_code, owner_id, is_club_asset, name, protocol, total_hours, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                short_code=excluded.short_code, is_club_asset=excluded.is_club_asset, name=excluded.name,
                protocol=excluded.protocol, total_hours=excluded.total_hours,
                photo_path=COALESCE(excluded.photo_path, transmitters.photo_path), notes=excluded.notes
            """,
            (
                tid, code, user["id"], int(payload.is_club_asset and user["role"] == "admin"),
                payload.name.strip(), payload.protocol.strip(), payload.total_hours,
                payload.photo_path, payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": tid}


@app.post("/api/assets/locations")
def save_location(payload: LocationPayload, user=Depends(get_current_user)):
    lid = f"loc_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        db.execute(
            """
            INSERT INTO locations (id, owner_id, is_club_asset, name, latitude, longitude, radius_meters, site_type, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lid, user["id"], int(payload.is_club_asset and user["role"] == "admin"),
                payload.name.strip(), payload.latitude, payload.longitude,
                payload.radius_meters, payload.site_type.strip(), payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": lid}


@app.post("/api/maintenance/rules")
def add_maintenance_rule(payload: MaintenanceRulePayload, user=Depends(get_current_user)):
    rid = f"mrl_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        cur_flights = 0
        if payload.asset_type == "model":
            row = db.execute("SELECT total_flights FROM models WHERE id = ?", (payload.asset_id,)).fetchone()
            cur_flights = row["total_flights"] if row else 0
        db.execute(
            """
            INSERT INTO maintenance_rules (id, owner_id, asset_type, asset_id, title, interval_flights, interval_days, last_done_at, last_done_flights)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rid, user["id"], payload.asset_type, payload.asset_id, payload.title.strip(), payload.interval_flights, payload.interval_days, now_iso(), cur_flights),
        )
    return {"ok": True, "id": rid}


@app.post("/api/maintenance/rules/{rule_id}/done")
def complete_maintenance_rule(rule_id: str, user=Depends(get_current_user)):
    with get_db() as db:
        rule = db.execute("SELECT * FROM maintenance_rules WHERE id = ? AND owner_id = ?", (rule_id, user["id"])).fetchone()
        if not rule:
            raise HTTPException(status_code=404, detail="Rule not found")
        cur_flights = 0
        if rule["asset_type"] == "model":
            row = db.execute("SELECT total_flights FROM models WHERE id = ?", (rule["asset_id"],)).fetchone()
            cur_flights = row["total_flights"] if row else 0
        ts = now_iso()
        db.execute("UPDATE maintenance_rules SET last_done_at = ?, last_done_flights = ? WHERE id = ?", (ts, cur_flights, rule_id))
        db.execute(
            """
            INSERT INTO maintenance_logs (id, timestamp, owner_id, asset_type, asset_id, rule_id, category, summary, flights_at_event)
            VALUES (?, ?, ?, ?, ?, ?, 'Scheduled Check', ?, ?)
            """,
            (f"mlg_{uuid.uuid4().hex[:10]}", ts, user["id"], rule["asset_type"], rule["asset_id"], rule_id, f"Completed: {rule['title']}", cur_flights),
        )
    return {"ok": True}


_ASSET_META = {
    "model": ("models", "model_id"),
    "battery": ("batteries", "battery_id"),
    "transmitter": ("transmitters", "transmitter_id"),
}


def _insert_asset_activity_log(db, user_id: str, ts: str, event_type: str, asset_type: str, asset_id: str, notes: str):
    """Mirror a maintenance, fault, or repair event into the main activity logs table."""
    meta = _ASSET_META.get(asset_type)
    fk_col = meta[1] if meta else None
    model_id = asset_id if fk_col == "model_id" else None
    battery_id = asset_id if fk_col == "battery_id" else None
    transmitter_id = asset_id if fk_col == "transmitter_id" else None
    db.execute(
        """
        INSERT INTO logs (id, timestamp, logged_by_user_id, event_type, battery_id, model_id, transmitter_id, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (f"log_{uuid.uuid4().hex[:12]}", ts, user_id, event_type, battery_id, model_id, transmitter_id, notes),
    )


@app.post("/api/maintenance/logs")
def add_maintenance_log(payload: MaintenanceLogPayload, user=Depends(get_current_user)):
    ts = now_iso()
    summary = payload.summary.strip()
    is_fault = payload.category.strip().lower() == "fault"
    with get_db() as db:
        cur_flights = 0
        if payload.asset_type == "model":
            row = db.execute("SELECT total_flights FROM models WHERE id = ?", (payload.asset_id,)).fetchone()
            cur_flights = row["total_flights"] if row else 0
        db.execute(
            """
            INSERT INTO maintenance_logs (id, timestamp, owner_id, asset_type, asset_id, rule_id, category, summary, flights_at_event, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"mlg_{uuid.uuid4().hex[:10]}", ts, user["id"], payload.asset_type, payload.asset_id,
                payload.rule_id, payload.category, summary, cur_flights, payload.photo_path, payload.notes.strip(),
            ),
        )
        _insert_asset_activity_log(db, user["id"], ts, "FAULT" if is_fault else "MAINTENANCE", payload.asset_type, payload.asset_id, summary)
        if is_fault and payload.asset_type in _ASSET_META:
            table_name = _ASSET_META[payload.asset_type][0]
            db.execute(f"UPDATE {table_name} SET active_fault = ? WHERE id = ?", (summary, payload.asset_id))
    return {"ok": True}


@app.post("/api/assets/{asset_type}/{asset_id}/clear-fault")
def clear_asset_fault(asset_type: str, asset_id: str, user=Depends(get_current_user)):
    """Clear active_fault on an asset and record a REPAIR entry in both maintenance_logs and logs."""
    if asset_type not in _ASSET_META:
        raise HTTPException(status_code=400, detail="Invalid asset_type")
    table_name = _ASSET_META[asset_type][0]
    ts = now_iso()
    repair_note = "Fault marked repaired"
    with get_db() as db:
        cur = db.execute(
            f"UPDATE {table_name} SET active_fault = '' WHERE id = ? AND (owner_id = ? OR is_club_asset = 1)",
            (asset_id, user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Asset not found")
        cur_flights = 0
        if asset_type == "model":
            row = db.execute("SELECT total_flights FROM models WHERE id = ?", (asset_id,)).fetchone()
            cur_flights = row["total_flights"] if row else 0
        db.execute(
            """
            INSERT INTO maintenance_logs (id, timestamp, owner_id, asset_type, asset_id, category, summary, flights_at_event, notes)
            VALUES (?, ?, ?, ?, ?, 'Repair', ?, ?, '')
            """,
            (f"mlg_{uuid.uuid4().hex[:10]}", ts, user["id"], asset_type, asset_id, repair_note, cur_flights),
        )
        _insert_asset_activity_log(db, user["id"], ts, "REPAIR", asset_type, asset_id, repair_note)
    return {"ok": True}


# --- Photos, QR Sticker Sheet & GDPR Export / Deletion ---
@app.post("/api/upload-photo")
async def upload_photo(file: UploadFile = File(...), user=Depends(get_current_user)):
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Compressed photo must be under 2 MB")
    filename = f"{uuid.uuid4().hex}.jpg"
    (PHOTOS_DIR / filename).write_bytes(data)
    return {"photo_path": f"/photos/{filename}"}


@app.get("/photos/{filename}")
def serve_photo(filename: str, user=Depends(get_current_user)):
    target = PHOTOS_DIR / Path(filename).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(target, media_type="image/jpeg")


def _code_range(prefix: str, start: int, end: int) -> List[str]:
    s = max(1, min(start, 999))
    e = max(0, min(end, 999))
    if e < s:
        return []
    return [f"{prefix}{i:02d}" for i in range(s, e + 1)]


@app.get("/api/stickers.pdf")
def generate_stickers_pdf(
    bat_start: int = 1,
    bat_end: int = 50,
    mod_start: int = 1,
    mod_end: int = 30,
    tx_start: int = 1,
    tx_end: int = 10,
    user=Depends(get_current_user),
):
    codes = (
        _code_range("B", bat_start, bat_end)
        + _code_range("M", mod_start, mod_end)
        + _code_range("T", tx_start, tx_end)
    )
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    page_w, page_h = A4
    qr_size, cell_w, cell_h, margin_x, margin_y = 15 * mm, 24 * mm, 23 * mm, 12 * mm, 14 * mm
    cols = int((page_w - 2 * margin_x) // cell_w)
    rows = int((page_h - 2 * margin_y) // cell_h)
    base_upper = APP_BASE_URL.upper()

    for idx, code in enumerate(codes):
        pos = idx % (cols * rows)
        if idx > 0 and pos == 0:
            c.showPage()
        col, row = pos % cols, pos // cols
        x = margin_x + col * cell_w
        y = page_h - margin_y - (row + 1) * cell_h

        c.setStrokeColorRGB(0.82, 0.82, 0.82)
        c.setLineWidth(0.3)
        c.rect(x + 1 * mm, y + 1 * mm, cell_w - 2 * mm, cell_h - 2 * mm)

        qr = segno.make(f"{base_upper}/{code}", mode="alphanumeric", error="M")
        png_buf = io.BytesIO()
        qr.save(png_buf, kind="png", scale=6, border=4)
        png_buf.seek(0)

        c.drawImage(ImageReader(png_buf), x + (cell_w - qr_size) / 2, y + 6 * mm, width=qr_size, height=qr_size)
        c.setFillColorRGB(0.1, 0.1, 0.1)
        c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(x + cell_w / 2, y + 2.5 * mm, code)

    c.save()
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="rc-qr-stickers-15mm.pdf"'})


@app.get("/api/export/csv")
def export_csv(user=Depends(get_current_user)):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Timestamp", "Event", "Battery", "Model", "Transmitter", "Location", "Weather", "Mins", "EndVoltage", "PerCellV", "mAhUsed", "mAhReplaced", "CapacityPct", "CellIR_mOhms", "OverrideNote", "Notes"])
    with get_db() as db:
        rows = db.execute(
            """
            SELECT l.*, b.short_code AS bat_code, m.name AS model_name, t.name AS tx_name
            FROM logs l
            LEFT JOIN batteries b ON l.battery_id = b.id
            LEFT JOIN models m ON l.model_id = m.id
            LEFT JOIN transmitters t ON l.transmitter_id = t.id
            WHERE l.logged_by_user_id = ?
            ORDER BY l.timestamp DESC
            """,
            (user["id"],),
        ).fetchall()
        for r in rows:
            writer.writerow([
                r["timestamp"], r["event_type"], r["bat_code"] or "", r["model_name"] or "", r["tx_name"] or "",
                r["location_name"], r["weather_summary"] or "", r["flight_mins"], r["end_voltage"] or "", r["per_cell_voltage"] or "",
                r["mah_used"] or "", r["mah_replaced"] or "", r["capacity_pct"] or "",
                r["cell_ir_mohms"], r["override_note"] or "", r["notes"],
            ])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="rc-flight-logs.csv"'})


@app.get("/api/export/json")
def export_json(user=Depends(get_current_user)):
    return JSONResponse(content=get_state(user), headers={"Content-Disposition": 'attachment; filename="rc-account-export.json"'})


@app.delete("/api/account")
def delete_account(response: Response, user=Depends(get_current_user)):
    with get_db() as db:
        erase_user_and_photos(db, user["id"])
    response.delete_cookie("rc_session")
    return {"ok": True}


# --- PWA Icons, Manifest & Template Routes ---
@app.get("/icon-{size}.png")
@app.get("/icon-maskable-{size}.png")
def app_icon(request: Request, size: int):
    if size not in (192, 512):
        raise HTTPException(status_code=404, detail="Invalid icon size")
    maskable = "maskable" in request.url.path
    logo_file = STATIC_DIR / "logo.png"
    if logo_file.is_file():
        src = Image.open(logo_file).convert("RGBA")
        if maskable:
            corner = src.getpixel((0, 0))
            bg = corner if corner[3] > 200 else (15, 23, 42, 255)
            img = Image.new("RGBA", (size, size), bg)
            inner = int(size * 0.76)
            resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
            offset = (size - inner) // 2
            img.paste(resized, (offset, offset), resized)
        else:
            img = src.resize((size, size), Image.Resampling.LANCZOS)
    else:
        img = Image.new("RGBA", (size, size), (2, 132, 199, 255))
        draw = ImageDraw.Draw(img)
        s = 0.78 if maskable else 1.0
        pad = (1.0 - s) * 0.5
        pts = [(0.50, 0.18), (0.82, 0.74), (0.50, 0.60), (0.18, 0.74)]
        draw.polygon([(size * (pad + x * s), size * (pad + y * s)) for x, y in pts], fill=(255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@app.get("/manifest.json")
def manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@app.head("/")
@app.get("/", response_class=HTMLResponse)
@app.get("/join/{token}", response_class=HTMLResponse)
@app.get("/pair/{token}", response_class=HTMLResponse)
def render_app(request: Request, token: Optional[str] = None):
    return templates.TemplateResponse(request, "base.html", {"club_name": CLUB_NAME})


@app.get("/{code}", response_class=HTMLResponse)
def render_qr_deeplink(request: Request, code: str):
    if not CODE_RE.match(code):
        raise HTTPException(status_code=404, detail="Not found")
    return templates.TemplateResponse(request, "base.html", {"club_name": CLUB_NAME})

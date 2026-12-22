import io
import json
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional

import segno
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.auth import get_current_user
from app.config import APP_BASE_URL
from app.db import get_db, now_iso
from app.schemas import (
    BatteryPayload,
    LocationPayload,
    LocationUpdatePayload,
    MaintenanceLogPayload,
    MaintenanceRulePayload,
    ModelPayload,
    PreferredBatteryPayload,
    RetireAssetPayload,
    TransmitterPayload,
)

router = APIRouter()

_ASSET_META = {
    "model": ("models", "model_id"),
    "battery": ("batteries", "battery_id"),
    "transmitter": ("transmitters", "transmitter_id"),
}

_FLEET_ASSET_ALIASES = {
    "model": ("models", "model_id", "model"),
    "models": ("models", "model_id", "model"),
    "battery": ("batteries", "battery_id", "battery"),
    "batteries": ("batteries", "battery_id", "battery"),
    "transmitter": ("transmitters", "transmitter_id", "transmitter"),
    "transmitters": ("transmitters", "transmitter_id", "transmitter"),
}


def _fmt_num(val: float) -> str:
    txt = f"{val:.1f}"
    return txt[:-2] if txt.endswith(".0") else txt


def _asset_counters(db, asset_type: str, asset_id: str) -> tuple[int, float]:
    if asset_type == "model":
        row = db.execute("SELECT total_flights, total_air_mins FROM models WHERE id = ?", (asset_id,)).fetchone()
        if row:
            return int(row["total_flights"] or 0), round(float(row["total_air_mins"] or 0) / 60.0, 2)
    elif asset_type == "battery":
        row = db.execute("SELECT cycle_count FROM batteries WHERE id = ?", (asset_id,)).fetchone()
        if row:
            return int(row["cycle_count"] or 0), 0.0
    elif asset_type == "transmitter":
        row = db.execute("SELECT total_hours FROM transmitters WHERE id = ?", (asset_id,)).fetchone()
        if row:
            return 0, round(float(row["total_hours"] or 0.0), 2)
    return 0, 0.0


def compute_due_rules(db, user_id: str, is_staff: bool = False):
    owner_clause = (
        "(r.owner_id = ? OR COALESCE(m.is_club_asset, t.is_club_asset, b.is_club_asset, 0) = 1)"
        if is_staff
        else "r.owner_id = ? AND COALESCE(m.is_club_asset, t.is_club_asset, b.is_club_asset, 0) = 0"
    )
    rules = db.execute(
        f"""
        SELECT r.*, m.name AS model_name, m.short_code AS model_code,
               m.total_flights AS model_flights, m.total_air_mins AS model_air_mins,
               t.name AS tx_name, t.short_code AS tx_code, t.total_hours AS tx_hours,
               b.label AS bat_label, b.short_code AS bat_code, b.cycle_count AS bat_cycles
        FROM maintenance_rules r
        LEFT JOIN models m ON r.asset_type = 'model' AND r.asset_id = m.id
        LEFT JOIN transmitters t ON r.asset_type = 'transmitter' AND r.asset_id = t.id
        LEFT JOIN batteries b ON r.asset_type = 'battery' AND r.asset_id = b.id
        WHERE {owner_clause} AND COALESCE(m.archived, t.archived, b.archived, 0) = 0
        ORDER BY r.title ASC
        """,
        (user_id,),
    ).fetchall()
    now = datetime.now(timezone.utc)
    out = []
    for r in rules:
        d = dict(r)
        asset_name = d["model_name"] or d["tx_name"] or d["bat_label"] or d["asset_id"]
        asset_code = d["model_code"] or d["tx_code"] or d["bat_code"] or ""
        if d["asset_type"] == "model":
            current_count = int(d["model_flights"] or 0)
            current_hours = round(float(d["model_air_mins"] or 0) / 60.0, 2)
        elif d["asset_type"] == "battery":
            current_count = int(d["bat_cycles"] or 0)
            current_hours = 0.0
        elif d["asset_type"] == "transmitter":
            current_count = 0
            current_hours = round(float(d["tx_hours"] or 0.0), 2)
        else:
            current_count = 0
            current_hours = 0.0

        elapsed_flights = max(0, current_count - int(d.get("last_done_flights") or 0))
        elapsed_hours = round(max(0.0, current_hours - float(d.get("last_done_hours") or 0.0)), 1)
        try:
            last_dt = datetime.fromisoformat(d["last_done_at"])
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            elapsed_days = max(0, (now - last_dt).days)
        except Exception:
            elapsed_days = 0

        due = False
        reason = []
        candidates: list[tuple[float, str]] = []

        if d.get("interval_flights") and d["interval_flights"] > 0:
            unit = "cycles" if d["asset_type"] == "battery" else "flights"
            target_f = int(d["interval_flights"])
            ratio = elapsed_flights / target_f
            lbl = f"{elapsed_flights} / {target_f} {unit}"
            candidates.append((ratio, lbl))
            if elapsed_flights >= target_f:
                due = True
                reason.append(lbl)

        if d.get("interval_hours") and float(d["interval_hours"]) > 0:
            target_h = float(d["interval_hours"])
            ratio = elapsed_hours / target_h
            lbl = f"{_fmt_num(elapsed_hours)} / {_fmt_num(target_h)} hrs"
            candidates.append((ratio, lbl))
            if elapsed_hours >= target_h:
                due = True
                reason.append(lbl)

        if d.get("interval_days") and d["interval_days"] > 0:
            target_d = int(d["interval_days"])
            ratio = elapsed_days / target_d
            lbl = f"{elapsed_days} / {target_d} days"
            candidates.append((ratio, lbl))
            if elapsed_days >= target_d:
                due = True
                reason.append(lbl)

        best_ratio, best_label = max(candidates, key=lambda item: item[0]) if candidates else (0.0, "")
        d["asset_name"] = asset_name
        d["asset_code"] = asset_code
        d["elapsed_flights"] = elapsed_flights
        d["elapsed_hours"] = elapsed_hours
        d["elapsed_days"] = elapsed_days
        d["progress_ratio"] = round(best_ratio, 3)
        d["progress_label"] = best_label
        d["is_due"] = due
        d["is_near_due"] = (not due) and (best_ratio >= 0.8)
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


def _code_range(prefix: str, start: int, end: int) -> List[str]:
    s = max(1, min(start, 999))
    e = max(0, min(end, 999))
    if e < s:
        return []
    return [f"{prefix}{i:02d}" for i in range(s, e + 1)]


def _resolve_club_asset_flag(db, table_name: str, asset_id: Optional[str], requested_flag: bool, user: dict) -> int:
    """Resolve is_club_asset safely on create/update while enforcing ownership and staff rules."""
    existing = None
    if asset_id:
        existing = db.execute(f"SELECT owner_id, is_club_asset FROM {table_name} WHERE id = ?", (asset_id,)).fetchone()
        if existing:
            if existing["is_club_asset"] == 1:
                if user["role"] not in ("instructor", "admin"):
                    raise HTTPException(status_code=403, detail="Instructor or admin access required to edit club assets")
            elif existing["owner_id"] != user["id"] and user["role"] != "admin":
                raise HTTPException(status_code=403, detail="Not permitted to edit another member's asset")
    if user["role"] == "admin":
        return int(bool(requested_flag))
    return int(existing["is_club_asset"]) if existing else 0


def _check_reserved_club_range(code: str, is_club: int):
    """Enforce that QR codes 900-999 are reserved exclusively for club assets."""
    num = int(code[1:])
    if 900 <= num <= 999 and not is_club:
        raise HTTPException(
            status_code=400,
            detail="Codes 900–999 are reserved for club assets (use 01–899 for personal items).",
        )
    if not (900 <= num <= 999) and is_club:
        raise HTTPException(
            status_code=400,
            detail="Club assets must use codes in the 900–999 range (e.g. B901, M901, T901).",
        )


@router.post("/api/assets/batteries")
def save_battery(payload: BatteryPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^B\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Battery code must look like B01")
    bid = payload.id or f"bat_{uuid.uuid4().hex[:10]}"
    role = payload.pack_role if payload.pack_role in ("flight", "rx", "tx") else "flight"
    max_f = payload.max_flights_per_charge if role in ("rx", "tx") else 1
    sorties = max(0, payload.flights_since_charge or 0) if role in ("rx", "tx") else 0
    with get_db() as db:
        is_club = _resolve_club_asset_flag(db, "batteries", payload.id, payload.is_club_asset, user)
        _check_reserved_club_range(code, is_club)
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
                bid, code, user["id"], is_club,
                payload.label.strip(), payload.chemistry.strip(), payload.cell_count, payload.parallel_count,
                payload.capacity_mah, payload.charge_c, payload.discharge_c, payload.weight_g,
                role, max_f, sorties, payload.status.upper(), payload.cycle_count, payload.last_model_id or None,
                now_iso(), payload.photo_path, payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": bid}


@router.post("/api/assets/models")
def save_model(payload: ModelPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^M\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Model code must look like M01")
    mid = payload.id or f"mod_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        is_club = _resolve_club_asset_flag(db, "models", payload.id, payload.is_club_asset, user)
        _check_reserved_club_range(code, is_club)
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
                mid, code, user["id"], is_club,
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


@router.post("/api/assets/models/{model_id}/preferred-batteries")
def add_preferred_battery(model_id: str, payload: PreferredBatteryPayload, user=Depends(get_current_user)):
    """Append a battery ID to a model's preferred_battery_ids list."""
    is_staff = user["role"] in ("instructor", "admin")
    hw_filter = "owner_id = ? OR is_club_asset = 1" if is_staff else "owner_id = ? AND is_club_asset = 0"
    with get_db() as db:
        model_row = db.execute(
            f"SELECT id, preferred_battery_ids FROM models WHERE id = ? AND ({hw_filter})",
            (model_id, user["id"]),
        ).fetchone()
        if not model_row:
            raise HTTPException(status_code=404, detail="Model not found")
        bat_row = db.execute(
            f"SELECT id FROM batteries WHERE id = ? AND ({hw_filter})",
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


@router.post("/api/assets/transmitters")
def save_transmitter(payload: TransmitterPayload, user=Depends(get_current_user)):
    code = payload.short_code.strip().upper()
    if not re.match(r"^T\d{2,3}$", code):
        raise HTTPException(status_code=400, detail="Transmitter code must look like T01")
    tid = payload.id or f"tx_{uuid.uuid4().hex[:10]}"
    with get_db() as db:
        is_club = _resolve_club_asset_flag(db, "transmitters", payload.id, payload.is_club_asset, user)
        _check_reserved_club_range(code, is_club)
        db.execute(
            """
            INSERT INTO transmitters (id, short_code, owner_id, is_club_asset, name, protocol, total_hours, photo_path, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                short_code=excluded.short_code, is_club_asset=excluded.is_club_asset, name=excluded.name,
                protocol=excluded.protocol, total_hours=excluded.total_hours,
                photo_path=NULLIF(COALESCE(excluded.photo_path, transmitters.photo_path), ''), notes=excluded.notes
            """,
            (
                tid, code, user["id"], is_club,
                payload.name.strip(), payload.protocol.strip(), payload.total_hours,
                (payload.photo_path or None) if not payload.id else payload.photo_path, payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": tid}


@router.post("/api/assets/locations")
def save_location(payload: LocationPayload, user=Depends(get_current_user)):
    lid = f"loc_{uuid.uuid4().hex[:10]}"
    is_club = 1 if (bool(payload.is_club_asset) and user["role"] == "admin") else 0
    with get_db() as db:
        db.execute(
            """
            INSERT INTO locations (id, owner_id, is_club_asset, name, latitude, longitude, radius_meters, site_type, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lid, user["id"], is_club,
                payload.name.strip(), payload.latitude, payload.longitude,
                payload.radius_meters, payload.site_type.strip(), payload.notes.strip(),
            ),
        )
    return {"ok": True, "id": lid}


@router.post("/api/maintenance/rules")
def add_maintenance_rule(payload: MaintenanceRulePayload, user=Depends(get_current_user)):
    if payload.asset_type not in _ASSET_META:
        raise HTTPException(status_code=400, detail="Invalid asset_type")
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Check title is required")
    if not any([payload.interval_flights, payload.interval_hours, payload.interval_days]):
        raise HTTPException(status_code=400, detail="Set at least one interval (flights/cycles, hours, or days)")
    rid = f"mrl_{uuid.uuid4().hex[:10]}"
    table_name = _ASSET_META[payload.asset_type][0]
    with get_db() as db:
        asset = db.execute(f"SELECT id, owner_id, is_club_asset FROM {table_name} WHERE id = ?", (payload.asset_id,)).fetchone()
        _require_fleet_asset_access(asset, user, "configure maintenance for")
        cur_flights, cur_hours = _asset_counters(db, payload.asset_type, payload.asset_id)
        db.execute(
            """
            INSERT INTO maintenance_rules (id, owner_id, asset_type, asset_id, title, interval_flights, interval_hours, interval_days, last_done_at, last_done_flights, last_done_hours)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rid, user["id"], payload.asset_type, payload.asset_id, title, payload.interval_flights, payload.interval_hours, payload.interval_days, now_iso(), cur_flights, cur_hours),
        )
    return {"ok": True, "id": rid}


def _require_rule_access(db, rule_id: str, user: dict, action: str):
    rule = db.execute("SELECT * FROM maintenance_rules WHERE id = ?", (rule_id,)).fetchone()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    if rule["owner_id"] == user["id"]:
        return rule
    if rule["asset_type"] in _ASSET_META:
        table_name = _ASSET_META[rule["asset_type"]][0]
        asset = db.execute(f"SELECT id, owner_id, is_club_asset FROM {table_name} WHERE id = ?", (rule["asset_id"],)).fetchone()
        if asset and asset["is_club_asset"] == 1 and user["role"] in ("instructor", "admin"):
            return rule
    raise HTTPException(status_code=404, detail=f"Rule not found to {action}")


@router.post("/api/maintenance/rules/{rule_id}/done")
def complete_maintenance_rule(rule_id: str, user=Depends(get_current_user)):
    with get_db() as db:
        rule = _require_rule_access(db, rule_id, user, "complete")
        cur_flights, cur_hours = _asset_counters(db, rule["asset_type"], rule["asset_id"])
        ts = now_iso()
        db.execute(
            "UPDATE maintenance_rules SET last_done_at = ?, last_done_flights = ?, last_done_hours = ? WHERE id = ?",
            (ts, cur_flights, cur_hours, rule_id),
        )
        summary = f"Completed: {rule['title']}"
        db.execute(
            """
            INSERT INTO maintenance_logs (id, timestamp, owner_id, asset_type, asset_id, rule_id, category, summary, flights_at_event)
            VALUES (?, ?, ?, ?, ?, ?, 'Scheduled Check', ?, ?)
            """,
            (f"mlg_{uuid.uuid4().hex[:10]}", ts, user["id"], rule["asset_type"], rule["asset_id"], rule_id, summary, cur_flights),
        )
        _insert_asset_activity_log(db, user["id"], ts, "MAINTENANCE", rule["asset_type"], rule["asset_id"], summary)
    return {"ok": True}


@router.delete("/api/maintenance/rules/{rule_id}")
def delete_maintenance_rule(rule_id: str, user=Depends(get_current_user)):
    with get_db() as db:
        _require_rule_access(db, rule_id, user, "delete")
        db.execute("DELETE FROM maintenance_rules WHERE id = ?", (rule_id,))
    return {"ok": True}


@router.post("/api/maintenance/logs")
def add_maintenance_log(payload: MaintenanceLogPayload, user=Depends(get_current_user)):
    ts = now_iso()
    summary = payload.summary.strip()
    is_fault = payload.category.strip().lower() == "fault"
    with get_db() as db:
        cur_flights, _ = _asset_counters(db, payload.asset_type, payload.asset_id)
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


@router.post("/api/assets/{asset_type}/{asset_id}/clear-fault")
def clear_asset_fault(asset_type: str, asset_id: str, user=Depends(get_current_user)):
    """Clear active_fault on an asset and record a REPAIR entry in both maintenance_logs and logs."""
    if asset_type not in _ASSET_META:
        raise HTTPException(status_code=400, detail="Invalid asset_type")
    table_name = _ASSET_META[asset_type][0]
    ts = now_iso()
    repair_note = "Fault marked repaired"
    with get_db() as db:
        asset = db.execute(
            f"SELECT id, owner_id, is_club_asset FROM {table_name} WHERE id = ?",
            (asset_id,),
        ).fetchone()
        if not asset:
            raise HTTPException(status_code=404, detail="Asset not found")
        if asset["is_club_asset"] == 1:
            if user["role"] not in ("instructor", "admin"):
                raise HTTPException(status_code=403, detail="Instructor or admin access required to clear faults on club assets")
        elif asset["owner_id"] != user["id"]:
            raise HTTPException(status_code=404, detail="Asset not found")

        db.execute(f"UPDATE {table_name} SET active_fault = '' WHERE id = ?", (asset_id,))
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


def _require_fleet_asset_access(asset, user: dict, action: str):
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset["is_club_asset"] == 1:
        if user["role"] not in ("instructor", "admin"):
            raise HTTPException(status_code=403, detail=f"Instructor or admin access required to {action} club assets")
    elif asset["owner_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(status_code=403, detail=f"Not permitted to {action} another member's asset")


def _require_location_access(loc, user: dict, action: str):
    if not loc:
        raise HTTPException(status_code=404, detail="Flying site not found")
    if loc["is_club_asset"] == 1:
        if user["role"] not in ("instructor", "admin"):
            raise HTTPException(status_code=403, detail=f"Instructor or admin access required to {action} club sites")
    elif loc["owner_id"] != user["id"]:
        raise HTTPException(status_code=403, detail=f"Not permitted to {action} another member's flying site")


@router.delete("/api/fleet/{asset_type}/{asset_id}")
def retire_or_delete_fleet_asset(
    asset_type: str,
    asset_id: str,
    retire_reason: str = Query(default=""),
    payload: Optional[RetireAssetPayload] = Body(default=None),
    user=Depends(get_current_user),
):
    """Soft-archive a fleet item if it has existing log history; hard-delete only when unused."""
    meta = _FLEET_ASSET_ALIASES.get(asset_type.strip().lower())
    if not meta:
        raise HTTPException(status_code=400, detail="Invalid asset_type")
    table_name, fk_col, canonical_type = meta
    reason = ((payload.retire_reason if payload else "") or retire_reason or "").strip()[:200]

    with get_db() as db:
        asset = db.execute(
            f"SELECT id, owner_id, is_club_asset FROM {table_name} WHERE id = ?",
            (asset_id,),
        ).fetchone()
        _require_fleet_asset_access(asset, user, "retire")

        has_logs = db.execute(
            f"SELECT 1 FROM logs WHERE {fk_col} = ? LIMIT 1",
            (asset_id,),
        ).fetchone()
        if has_logs:
            db.execute(
                f"UPDATE {table_name} SET archived = 1, archived_at = ?, retire_reason = ? WHERE id = ?",
                (now_iso(), reason, asset_id),
            )
            return {"ok": True, "archived": True}

        db.execute(
            "DELETE FROM maintenance_rules WHERE asset_type = ? AND asset_id = ?",
            (canonical_type, asset_id),
        )
        if canonical_type == "battery":
            db.execute("UPDATE models SET rx_battery_id = NULL WHERE rx_battery_id = ?", (asset_id,))
            db.execute("UPDATE models SET rx_battery_2_id = NULL WHERE rx_battery_2_id = ?", (asset_id,))
        elif canonical_type == "transmitter":
            db.execute("UPDATE models SET default_transmitter_id = NULL WHERE default_transmitter_id = ?", (asset_id,))
        elif canonical_type == "model":
            db.execute("UPDATE batteries SET last_model_id = NULL WHERE last_model_id = ?", (asset_id,))
        db.execute(f"DELETE FROM {table_name} WHERE id = ?", (asset_id,))
    return {"ok": True, "archived": False, "deleted": True}


@router.post("/api/fleet/{asset_type}/{asset_id}/restore")
def restore_fleet_asset(asset_type: str, asset_id: str, user=Depends(get_current_user)):
    """Restore an archived fleet item back to active status."""
    meta = _FLEET_ASSET_ALIASES.get(asset_type.strip().lower())
    if not meta:
        raise HTTPException(status_code=400, detail="Invalid asset_type")
    table_name = meta[0]
    with get_db() as db:
        asset = db.execute(
            f"SELECT id, owner_id, is_club_asset FROM {table_name} WHERE id = ?",
            (asset_id,),
        ).fetchone()
        _require_fleet_asset_access(asset, user, "restore")
        db.execute(
            f"UPDATE {table_name} SET archived = 0, archived_at = NULL, retire_reason = '' WHERE id = ?",
            (asset_id,),
        )
    return {"ok": True, "archived": False}


@router.put("/api/locations/{loc_id}")
def update_location(loc_id: str, payload: LocationUpdatePayload, user=Depends(get_current_user)):
    """Update flying site name, coordinates, and geofence radius."""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Flying site name is required")
    lat = payload.lat if payload.lat is not None else payload.latitude
    lon = payload.lon if payload.lon is not None else payload.longitude
    radius_m = payload.radius_m if payload.radius_m is not None else payload.radius_meters

    with get_db() as db:
        loc = db.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
        _require_location_access(loc, user, "edit")
        next_lat = float(lat) if lat is not None else float(loc["latitude"])
        next_lon = float(lon) if lon is not None else float(loc["longitude"])
        next_radius = int(radius_m) if radius_m is not None else int(loc["radius_meters"])
        next_site_type = payload.site_type.strip() if payload.site_type is not None else (loc["site_type"] or "Outdoor")
        next_notes = payload.notes.strip() if payload.notes is not None else (loc["notes"] or "")
        next_is_club = (
            int(bool(payload.is_club_asset))
            if (user["role"] == "admin" and payload.is_club_asset is not None)
            else int(loc["is_club_asset"] or 0)
        )
        db.execute(
            """
            UPDATE locations
            SET name = ?, latitude = ?, longitude = ?, radius_meters = ?, site_type = ?, notes = ?, is_club_asset = ?
            WHERE id = ?
            """,
            (name, next_lat, next_lon, next_radius, next_site_type, next_notes, next_is_club, loc_id),
        )
        updated = db.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
    return {"ok": True, "location": dict(updated)}


@router.delete("/api/locations/{loc_id}")
def archive_or_delete_location(loc_id: str, user=Depends(get_current_user)):
    """Soft-archive a flying site if referenced by logs, or hard-delete if unused."""
    with get_db() as db:
        loc = db.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
        _require_location_access(loc, user, "archive")
        used = db.execute(
            "SELECT 1 FROM logs WHERE LOWER(TRIM(location_name)) = LOWER(TRIM(?)) LIMIT 1",
            (loc["name"],),
        ).fetchone()
        if used:
            db.execute("UPDATE locations SET archived = 1 WHERE id = ?", (loc_id,))
            return {"ok": True, "archived": True}
        db.execute("DELETE FROM locations WHERE id = ?", (loc_id,))
    return {"ok": True, "archived": False, "deleted": True}


@router.post("/api/locations/{loc_id}/restore")
def restore_location(loc_id: str, user=Depends(get_current_user)):
    """Restore an archived flying site back to active status."""
    with get_db() as db:
        loc = db.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
        _require_location_access(loc, user, "restore")
        db.execute("UPDATE locations SET archived = 0 WHERE id = ?", (loc_id,))
    return {"ok": True, "archived": False}


@router.get("/api/stickers.pdf")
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

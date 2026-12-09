import io
import json
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional

import segno
from fastapi import APIRouter, Depends, HTTPException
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
    MaintenanceLogPayload,
    MaintenanceRulePayload,
    ModelPayload,
    PreferredBatteryPayload,
    TransmitterPayload,
)

router = APIRouter()

_ASSET_META = {
    "model": ("models", "model_id"),
    "battery": ("batteries", "battery_id"),
    "transmitter": ("transmitters", "transmitter_id"),
}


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


@router.post("/api/assets/models")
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


@router.post("/api/assets/models/{model_id}/preferred-batteries")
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


@router.post("/api/assets/transmitters")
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


@router.post("/api/assets/locations")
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


@router.post("/api/maintenance/rules")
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


@router.post("/api/maintenance/rules/{rule_id}/done")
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


@router.post("/api/maintenance/logs")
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


@router.post("/api/assets/{asset_type}/{asset_id}/clear-fault")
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

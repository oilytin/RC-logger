import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.auth import get_current_user
from app.config import CLUB_NAME
from app.db import get_db, now_iso
from app.routers.fleet import _parse_id_list, compute_due_rules
from app.schemas import LogPayload, TelemetryUpdatePayload
from app.services.weather import fetch_site_weather

router = APIRouter()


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


@router.get("/api/weather")
def get_weather_preview(location_name: str = "", user=Depends(get_current_user)):
    """Return cached or live site weather summary, never raising on offline/timeout."""
    try:
        with get_db() as db:
            summary = fetch_site_weather(db, user["id"], location_name)
        return {"weather_summary": summary or ""}
    except Exception:
        return {"weather_summary": ""}


@router.get("/api/state")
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


@router.get("/api/analytics")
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


@router.post("/api/log")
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


@router.patch("/api/logs/{log_id}/telemetry")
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

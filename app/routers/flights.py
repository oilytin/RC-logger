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


_OCV_CURVES: dict[str, tuple[tuple[float, int], ...]] = {
    "LIPO": ((4.20, 100), (3.95, 70), (3.85, 50), (3.80, 35), (3.73, 20), (3.50, 0)),
    "LIHV": ((4.35, 100), (4.10, 75), (3.95, 55), (3.85, 40), (3.75, 20), (3.50, 0)),
    "LI-ION": ((4.20, 100), (3.90, 70), (3.70, 50), (3.50, 25), (3.20, 0)),
    "LIFE": ((3.60, 100), (3.35, 75), (3.30, 50), (3.20, 20), (3.00, 0)),
}


def _interpolate_ocv_soc(chemistry: Optional[str], per_cell_v: float) -> Optional[int]:
    """Estimate resting remaining SoC % from per-cell voltage using chemistry-aware OCV curves."""
    key = (chemistry or "LiPo").strip().upper()
    if key == "NIMH":
        return None
    curve = _OCV_CURVES.get(key, _OCV_CURVES["LIPO"])
    if per_cell_v >= curve[0][0]:
        return 100
    if per_cell_v <= curve[-1][0]:
        return 0
    for (v_hi, s_hi), (v_lo, s_lo) in zip(curve, curve[1:]):
        if v_lo <= per_cell_v <= v_hi:
            return round(s_lo + ((per_cell_v - v_lo) / (v_hi - v_lo)) * (s_hi - s_lo))
    return None


def _resolve_flight_telemetry(
    bat_row,
    end_voltage: Optional[float],
    final_soc_pct: Optional[int],
    mah_used: Optional[int],
    mah_estimated: bool = False,
) -> tuple[Optional[float], Optional[int], Optional[int], int]:
    """Resolve flight (per_cell, capacity_pct, mah_used, mah_estimated) via the 3-tier priority hierarchy:
    (a) both final_soc_pct and mah_used -> preserve both as-is;
    (b) only mah_used -> store mah_used and derive remaining capacity_pct from capacity_mah;
    (c) only final_soc_pct -> store capacity_pct and estimate mah_used from capacity_mah;
    (d) neither -> estimate remaining capacity_pct and mah_used from end_voltage OCV curve.
    """
    per_cell: Optional[float] = None
    cap_pct: Optional[int] = None
    pack_mah_used: Optional[int] = mah_used
    pack_mah_est = 0

    cell_count = int(bat_row["cell_count"] or 0) if bat_row else 0
    cap = int(bat_row["capacity_mah"] or 0) if bat_row else 0
    chemistry = bat_row["chemistry"] if bat_row else "LiPo"

    if end_voltage is not None and end_voltage > 0 and cell_count > 0:
        per_cell = round(end_voltage / cell_count, 2)

    if final_soc_pct is not None and mah_used is not None:
        cap_pct = final_soc_pct
        pack_mah_used = mah_used
        pack_mah_est = 0
    elif mah_used is not None:
        pack_mah_used = mah_used
        pack_mah_est = 1 if mah_estimated else 0
        if cap > 0:
            cap_pct = max(0, min(100, round(100 - (mah_used / cap) * 100)))
    elif final_soc_pct is not None:
        cap_pct = final_soc_pct
        if cap > 0:
            pack_mah_used = round(cap * (100 - final_soc_pct) / 100)
            pack_mah_est = 1
    elif per_cell is not None:
        soc = _interpolate_ocv_soc(chemistry, per_cell)
        if soc is not None:
            cap_pct = soc
            if cap > 0:
                pack_mah_used = round(cap * (100 - soc) / 100)
                pack_mah_est = 1

    return per_cell, cap_pct, pack_mah_used, pack_mah_est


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
    is_staff = user["role"] in ("instructor", "admin")
    in_training = bool(user.get("in_training"))
    hw_filter = "owner_id = ? OR is_club_asset = 1" if is_staff else "owner_id = ? AND is_club_asset = 0"
    with get_db() as db:
        models = []
        for r in db.execute(
            f"SELECT * FROM models WHERE {hw_filter} ORDER BY short_code", (uid,)
        ).fetchall():
            d = dict(r)
            d["preferred_battery_ids"] = _parse_id_list(d.get("preferred_battery_ids"))
            models.append(d)
        batteries = [dict(r) for r in db.execute(
            f"SELECT * FROM batteries WHERE {hw_filter} ORDER BY short_code", (uid,)
        ).fetchall()]
        transmitters = [dict(r) for r in db.execute(
            f"SELECT * FROM transmitters WHERE {hw_filter} ORDER BY short_code", (uid,)
        ).fetchall()]
        locations = [dict(r) for r in db.execute(
            "SELECT * FROM locations WHERE owner_id = ? OR is_club_asset = 1 ORDER BY name", (uid,)
        ).fetchall()]
        log_where = (
            "l.logged_by_user_id = ? OR l.trainee_id = ? OR m.is_club_asset = 1 OR b.is_club_asset = 1 OR t.is_club_asset = 1"
            if is_staff
            else "l.logged_by_user_id = ? OR l.trainee_id = ?"
        )
        logs = [dict(r) for r in db.execute(
            f"""
            SELECT l.*, u.display_name AS pilot_name,
                   ui.display_name AS instructor_name,
                   ut.display_name AS trainee_name,
                   m.short_code AS model_code, m.name AS model_name,
                   b.short_code AS bat_code, b.cell_count AS bat_cells, b.capacity_mah AS bat_mah,
                   t.short_code AS tx_code, t.name AS tx_name
            FROM logs l
            LEFT JOIN users u ON l.logged_by_user_id = u.id
            LEFT JOIN users ui ON l.instructor_id = ui.id
            LEFT JOIN users ut ON l.trainee_id = ut.id
            LEFT JOIN models m ON l.model_id = m.id
            LEFT JOIN batteries b ON l.battery_id = b.id
            LEFT JOIN transmitters t ON l.transmitter_id = t.id
            WHERE {log_where}
            ORDER BY l.timestamp DESC LIMIT 50
            """,
            (uid, uid),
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
        maint_rules = compute_due_rules(db, uid, is_staff=is_staff)
        mlog_where = (
            "ml.owner_id = ? OR COALESCE(m.is_club_asset, b.is_club_asset, t.is_club_asset, 0) = 1"
            if is_staff
            else "ml.owner_id = ?"
        )
        maint_logs = [dict(r) for r in db.execute(
            f"""
            SELECT ml.*
            FROM maintenance_logs ml
            LEFT JOIN models m ON ml.asset_type = 'model' AND ml.asset_id = m.id
            LEFT JOIN batteries b ON ml.asset_type = 'battery' AND ml.asset_id = b.id
            LEFT JOIN transmitters t ON ml.asset_type = 'transmitter' AND ml.asset_id = t.id
            WHERE {mlog_where}
            ORDER BY ml.timestamp DESC LIMIT 200
            """,
            (uid,),
        ).fetchall()]
        instructors = (
            [
                {"id": r["id"], "display_name": r["display_name"]}
                for r in db.execute(
                    "SELECT id, display_name FROM users WHERE role IN ('instructor', 'admin') ORDER BY display_name"
                ).fetchall()
            ]
            if (is_staff or in_training)
            else []
        )

    return {
        "club_name": CLUB_NAME,
        "user": {
            "id": user["id"],
            "display_name": user["display_name"],
            "role": user["role"],
            "in_training": in_training,
        },
        "instructors": instructors,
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
    is_staff = user["role"] in ("instructor", "admin")
    in_training = bool(user.get("in_training"))
    hw_filter = "owner_id = ? OR is_club_asset = 1" if is_staff else "owner_id = ? AND is_club_asset = 0"
    now = datetime.now(timezone.utc)
    cutoff_30 = (now - timedelta(days=30)).isoformat()
    cutoff_90 = (now - timedelta(days=90)).isoformat()

    with get_db() as db:
        # 1. Pilot Logbook Summary (includes dual flights logged with the pilot as trainee)
        flight_rows = db.execute(
            """
            SELECT l.timestamp, l.flight_mins, COALESCE(NULLIF(TRIM(m.model_type), ''), 'Unlisted') AS model_type
            FROM logs l
            LEFT JOIN models m ON l.model_id = m.id
            WHERE (l.logged_by_user_id = ? OR l.trainee_id = ?) AND l.event_type = 'FLIGHT'
            """,
            (uid, uid),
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
            f"SELECT * FROM batteries WHERE {hw_filter} ORDER BY short_code",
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
                "archived": int(b["archived"] or 0),
                "archived_at": b["archived_at"],
                "retire_reason": b["retire_reason"] or "",
                "ir_series": ir_series[-10:],
                "cap_pct_series": cap_pct_series[-10:],
                "avg_mah_per_min": round(sum(burn_rates) / len(burn_rates), 1) if burn_rates else None,
            })

        # 3. Per-Model Burn Rate, 80% Safe Timer & Wind Envelope
        mod_rows = db.execute(
            f"SELECT * FROM models WHERE {hw_filter} ORDER BY short_code",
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
                "archived": int(m["archived"] or 0),
                "archived_at": m["archived_at"],
                "retire_reason": m["retire_reason"] or "",
                "avg_mah_per_min": avg_burn,
                "recommended_timer_mins": rec_timer,
                "max_wind_mph": max(winds) if winds else None,
                "max_gust_mph": max(gusts) if gusts else None,
            })

        # 4. Club & Safety Officer Insights + Club Assets Overview (Admin Only)
        club_insights = None
        club_assets = None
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
                "models": db.execute("SELECT COUNT(*) FROM models WHERE archived = 0 AND COALESCE(active_fault, '') != ''").fetchone()[0],
                "batteries": db.execute("SELECT COUNT(*) FROM batteries WHERE archived = 0 AND COALESCE(active_fault, '') != ''").fetchone()[0],
                "transmitters": db.execute("SELECT COUNT(*) FROM transmitters WHERE archived = 0 AND COALESCE(active_fault, '') != ''").fetchone()[0],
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
                WHERE archived = 0 AND model_type = 'Trainer' AND is_club_asset = 1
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

            # Strictly club-owned, non-archived assets with maintenance/service counters
            staff_rules = compute_due_rules(db, user["id"], is_staff=True)
            top_rule_by_asset: dict[tuple[str, str], dict] = {}
            for rule in staff_rules:
                key = (rule["asset_type"], rule["asset_id"])
                prev = top_rule_by_asset.get(key)
                rank = (1 if rule.get("is_due") else 0, float(rule.get("progress_ratio") or 0.0))
                prev_rank = (1 if prev.get("is_due") else 0, float(prev.get("progress_ratio") or 0.0)) if prev else (-1, -1.0)
                if rank > prev_rank:
                    top_rule_by_asset[key] = rule

            def _svc_meta(a_type: str, a_id: str) -> dict:
                r = top_rule_by_asset.get((a_type, a_id))
                if not r:
                    return {
                        "service_label": "",
                        "service_title": "",
                        "service_due": False,
                        "service_near_due": False,
                    }
                return {
                    "service_label": r.get("progress_label") or "",
                    "service_title": r.get("title") or "",
                    "service_due": bool(r.get("is_due")),
                    "service_near_due": bool(r.get("is_near_due")),
                }

            club_model_rows = db.execute(
                """
                SELECT id, short_code, name, model_type, power_source, min_cells, max_cells,
                       total_flights, total_air_mins, active_fault
                FROM models
                WHERE is_club_asset = 1 AND archived = 0
                ORDER BY CASE WHEN COALESCE(active_fault, '') != '' THEN 0 ELSE 1 END, short_code ASC
                """
            ).fetchall()
            club_models = [
                {
                    "id": r["id"],
                    "short_code": r["short_code"],
                    "name": r["name"],
                    "model_type": r["model_type"] or "Fixed-Wing",
                    "power_source": r["power_source"] or "Electric",
                    "min_cells": r["min_cells"],
                    "max_cells": r["max_cells"],
                    "total_flights": int(r["total_flights"] or 0),
                    "total_hours": round(int(r["total_air_mins"] or 0) / 60.0, 1),
                    "active_fault": (r["active_fault"] or "").strip(),
                    **_svc_meta("model", r["id"]),
                }
                for r in club_model_rows
            ]

            club_bat_rows = db.execute(
                """
                SELECT id, short_code, label, chemistry, cell_count, parallel_count, capacity_mah,
                       pack_role, status, cycle_count, flights_since_charge, max_flights_per_charge,
                       status_updated_at, active_fault
                FROM batteries
                WHERE is_club_asset = 1 AND archived = 0
                ORDER BY CASE WHEN COALESCE(active_fault, '') != '' THEN 0 ELSE 1 END, short_code ASC
                """
            ).fetchall()
            club_batteries = []
            for r in club_bat_rows:
                chem_u = (r["chemistry"] or "LiPo").strip().upper()
                over_48h = False
                if r["status"] == "READY" and chem_u != "NIMH" and r["status_updated_at"]:
                    try:
                        st_dt = datetime.fromisoformat(r["status_updated_at"])
                        if st_dt.tzinfo is None:
                            st_dt = st_dt.replace(tzinfo=timezone.utc)
                        over_48h = (now - st_dt).total_seconds() >= 48 * 3600
                    except ValueError:
                        over_48h = False
                p_role = r["pack_role"] or "flight"
                sorties = int(r["flights_since_charge"] or 0)
                max_f = int(r["max_flights_per_charge"] or (4 if p_role in ("rx", "tx") else 1))
                club_batteries.append({
                    "id": r["id"],
                    "short_code": r["short_code"],
                    "label": r["label"],
                    "chemistry": r["chemistry"] or "LiPo",
                    "cell_count": int(r["cell_count"] or 0),
                    "parallel_count": int(r["parallel_count"] or 1),
                    "capacity_mah": int(r["capacity_mah"] or 0),
                    "pack_role": p_role,
                    "status": r["status"] or "READY",
                    "cycle_count": int(r["cycle_count"] or 0),
                    "flights_since_charge": sorties,
                    "max_flights_per_charge": max_f,
                    "over_48h_full": over_48h,
                    "rx_due": p_role in ("rx", "tx") and sorties >= max_f,
                    "active_fault": (r["active_fault"] or "").strip(),
                    **_svc_meta("battery", r["id"]),
                })

            club_tx_rows = db.execute(
                """
                SELECT id, short_code, name, protocol, total_hours, active_fault
                FROM transmitters
                WHERE is_club_asset = 1 AND archived = 0
                ORDER BY CASE WHEN COALESCE(active_fault, '') != '' THEN 0 ELSE 1 END, short_code ASC
                """
            ).fetchall()
            club_transmitters = [
                {
                    "id": r["id"],
                    "short_code": r["short_code"],
                    "name": r["name"],
                    "protocol": r["protocol"] or "",
                    "total_hours": round(float(r["total_hours"] or 0.0), 1),
                    "active_fault": (r["active_fault"] or "").strip(),
                    **_svc_meta("transmitter", r["id"]),
                }
                for r in club_tx_rows
            ]

            club_fault_total = (
                sum(1 for x in club_models if x["active_fault"])
                + sum(1 for x in club_batteries if x["active_fault"])
                + sum(1 for x in club_transmitters if x["active_fault"])
            )
            club_assets = {
                "summary": {
                    "models": len(club_models),
                    "batteries": len(club_batteries),
                    "transmitters": len(club_transmitters),
                    "total": len(club_models) + len(club_batteries) + len(club_transmitters),
                    "active_fault_count": club_fault_total,
                },
                "models": club_models,
                "batteries": club_batteries,
                "transmitters": club_transmitters,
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
        "club_assets": club_assets,
    }


@router.post("/api/log")
def create_log(payload: LogPayload, user=Depends(get_current_user)):
    ev = payload.event_type.upper()
    if ev not in {"FLIGHT", "CHARGE", "STORAGE", "DISCHARGE", "IR_CHECK", "MAINTENANCE", "FAULT", "REPAIR"}:
        raise HTTPException(status_code=400, detail="Invalid event_type")
    ts = payload.timestamp or now_iso()
    uid = user["id"]
    is_staff = user["role"] in ("instructor", "admin")
    in_training = bool(user.get("in_training"))
    bat_ids = payload.battery_ids or [None]
    created_log_ids = []
    alerts = []

    with get_db() as db:
        is_dual_val = 0
        instructor_id_val = None
        trainee_id_val = None
        trainee_label_val = ""
        training_session_id_val = None
        if ev == "FLIGHT" and payload.is_dual and (is_staff or in_training):
            is_dual_val = 1
            training_session_id_val = (payload.training_session_id or "").strip() or None
            if is_staff:
                instructor_id_val = uid
                trainee_id_val = (payload.trainee_id or "").strip() or None
                trainee_label_val = (payload.trainee_label or "").strip()
                if trainee_id_val:
                    t_row = db.execute(
                        "SELECT id, display_name, in_training FROM users WHERE id = ?",
                        (trainee_id_val,),
                    ).fetchone()
                    if not t_row or not t_row["in_training"]:
                        raise HTTPException(status_code=400, detail="Selected trainee has not opted in to training")
                    if not trainee_label_val:
                        trainee_label_val = t_row["display_name"]
            else:
                trainee_id_val = uid
                trainee_label_val = user["display_name"]
                instructor_id_val = (payload.instructor_id or "").strip() or None
                if instructor_id_val:
                    i_row = db.execute(
                        "SELECT id, role FROM users WHERE id = ?",
                        (instructor_id_val,),
                    ).fetchone()
                    if not i_row or i_row["role"] not in ("instructor", "admin"):
                        raise HTTPException(status_code=400, detail="Selected instructor is not valid")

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
            pack_mah_used = payload.mah_used
            pack_mah_est = is_mah_est
            if ev == "FLIGHT":
                per_cell, cap_pct, pack_mah_used, pack_mah_est = _resolve_flight_telemetry(
                    bat_row,
                    payload.end_voltage,
                    payload.final_soc_pct,
                    payload.mah_used,
                    bool(payload.mah_estimated),
                )
            elif bat_row:
                if payload.end_voltage and bat_row["cell_count"]:
                    per_cell = round(payload.end_voltage / bat_row["cell_count"], 2)
                if pack_mah_replaced is not None and bat_row["capacity_mah"] and bat_row["capacity_mah"] > 0:
                    cap_pct = round((pack_mah_replaced / bat_row["capacity_mah"]) * 100)

            log_id = f"log_{uuid.uuid4().hex[:12]}"
            created_log_ids.append(log_id)
            db.execute(
                """
                INSERT INTO logs (id, timestamp, logged_by_user_id, event_type, battery_id, model_id,
                                  transmitter_id, location_name, flight_mins, end_voltage, per_cell_voltage,
                                  mah_used, mah_estimated, mah_replaced, capacity_pct, cell_ir_mohms,
                                  override_note, weather_summary, photo_path, notes,
                                  is_dual, instructor_id, trainee_id, trainee_label, training_session_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    log_id, ts, uid, ev, bid, payload.model_id, payload.transmitter_id,
                    payload.location_name.strip(), payload.flight_mins if ev == "FLIGHT" else 0,
                    payload.end_voltage, per_cell, pack_mah_used, pack_mah_est, pack_mah_replaced, cap_pct,
                    cell_ir_str, payload.override_note.strip(), weather_summary, payload.photo_path, payload.notes.strip(),
                    is_dual_val, instructor_id_val, trainee_id_val, trainee_label_val, training_session_id_val,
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
                            (new_sorties, payload.model_id, pack_mah_used, ts, bid),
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
                            (payload.model_id, pack_mah_used, ts, bid),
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
                            backfill_cap_pct = (
                                max(0, min(100, round(100 - (pack_mah_replaced / bat_row["capacity_mah"]) * 100)))
                                if bat_row["capacity_mah"] and bat_row["capacity_mah"] > 0
                                else None
                            )
                            db.execute(
                                "UPDATE logs SET mah_used = ?, capacity_pct = ? WHERE id = ?",
                                (pack_mah_replaced, backfill_cap_pct, last_f["id"]),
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

        touched_asset_ids = {x for x in [payload.model_id, payload.transmitter_id, *bat_ids] if x}
        if touched_asset_ids and ev in ("FLIGHT", "CHARGE"):
            for r in compute_due_rules(db, uid, is_staff=is_staff):
                if r["is_due"] and r["asset_id"] in touched_asset_ids:
                    alerts.append(f"Maintenance Due on {r['asset_name']}: {r['title']} ({r['due_reason']})")

    return {"ok": True, "log_ids": created_log_ids, "alerts": alerts}


@router.patch("/api/logs/{log_id}/telemetry")
def update_log_telemetry(log_id: str, payload: TelemetryUpdatePayload, user=Depends(get_current_user)):
    with get_db() as db:
        row = db.execute("SELECT * FROM logs WHERE id = ? AND logged_by_user_id = ?", (log_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Log entry not found")
        bat = db.execute("SELECT * FROM batteries WHERE id = ?", (row["battery_id"],)).fetchone() if row["battery_id"] else None
        per_cell, cap_pct, mah_used_val, mah_est_val = _resolve_flight_telemetry(
            bat,
            payload.end_voltage,
            payload.final_soc_pct,
            payload.mah_used,
            False,
        )
        db.execute(
            """
            UPDATE logs SET end_voltage = COALESCE(?, end_voltage),
                            per_cell_voltage = COALESCE(?, per_cell_voltage),
                            mah_used = COALESCE(?, mah_used),
                            mah_estimated = CASE WHEN ? IS NOT NULL THEN ? ELSE mah_estimated END,
                            capacity_pct = COALESCE(?, capacity_pct),
                            notes = COALESCE(NULLIF(?, ''), notes)
            WHERE id = ?
            """,
            (payload.end_voltage, per_cell, mah_used_val, mah_used_val, mah_est_val, cap_pct, (payload.notes or "").strip(), log_id),
        )
        if bat and mah_used_val is not None:
            db.execute("UPDATE batteries SET last_mah_used = ? WHERE id = ?", (mah_used_val, bat["id"]))
    return {"ok": True, "per_cell_voltage": per_cell, "capacity_pct": cap_pct}

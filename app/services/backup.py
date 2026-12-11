import json
import re
import uuid
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from app.config import PHOTOS_DIR
from app.db import now_iso
from app.schemas import AccountBackupBundle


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
            INSERT INTO maintenance_rules (id, owner_id, asset_type, asset_id, title, interval_flights, interval_hours, interval_days, last_done_at, last_done_flights, last_done_hours)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_rule_id, target_user_id, r.asset_type, mapped_asset, r.title.strip(), r.interval_flights, r.interval_hours, r.interval_days, r.last_done_at or now_iso(), r.last_done_flights, r.last_done_hours),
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

#!/usr/bin/env python3
"""One-off maintenance script to remove specific assets and linked history for user "Tony O".

Target scope (strictly scoped to Tony O's user_id):
  - Batteries:   B01, B02, B03
  - Models:      M01, M02
  - Transmitter: T01
  - Linked rows: logs (flights, charge/storage/cycle/telemetry/fault/repair events),
                 maintenance_rules, maintenance_logs, plus clearing dangling references
                 on Tony O's remaining fleet assets.

Defaults to --dry-run (opens the DB read-only). Pass --apply to commit changes inside a
single SQLite transaction.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable, Sequence

TARGET_DISPLAY_NAME = "Tony O"
TARGET_BATTERIES = ("B01", "B02", "B03")
TARGET_MODELS = ("M01", "M02")
TARGET_TRANSMITTERS = ("T01",)


def _default_db_path() -> Path:
    local_db = Path(__file__).resolve().parent / "data" / "rc_logger.db"
    if local_db.exists():
        return local_db
    return Path("/data/rc_logger.db")


def _placeholders(items: Sequence[str]) -> str:
    return ", ".join("?" for _ in items)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _parse_id_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


def _print_backup_reminder(db_path: Path) -> None:
    print("=" * 72)
    print("BACKUP REMINDER (run BEFORE executing with --apply):")
    print(
        f"  sqlite3 '{db_path}' \".backup '{db_path}.bak-$(date +%Y%m%d-%H%M%S)'\""
    )
    print("  # Or stop the container first and copy the DB + WAL/SHM files:")
    print(f"  cp -a '{db_path}'* /tmp/")
    print("=" * 72)


def _find_user(
    conn: sqlite3.Connection, display_name: str, user_id: str | None
) -> sqlite3.Row:
    if user_id:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            sys.exit(f"ERROR: No user found with id={user_id!r}.")
        return row

    rows = conn.execute(
        "SELECT * FROM users WHERE LOWER(TRIM(display_name)) = LOWER(TRIM(?))",
        (display_name,),
    ).fetchall()
    if len(rows) == 1:
        return rows[0]

    if len(rows) > 1:
        print(f"ERROR: Multiple users matched display_name={display_name!r}:")
        for r in rows:
            print(f"  id={r['id']}  display_name={r['display_name']!r}  role={r['role']}")
        sys.exit("Re-run with --user-id <id> to disambiguate.")

    like_rows = conn.execute(
        "SELECT id, display_name, role FROM users WHERE LOWER(display_name) LIKE LOWER(?)",
        (f"%{display_name.strip()}%",),
    ).fetchall()
    print(f"ERROR: No exact user matched display_name={display_name!r}.")
    if like_rows:
        print("Similar users in database:")
        for r in like_rows:
            print(f"  id={r['id']}  display_name={r['display_name']!r}  role={r['role']}")
        print("Re-run with --user '<exact name>' or --user-id <id>.")
    sys.exit(1)


def _build_asset_link_clause(
    bat_ids: Sequence[str],
    mod_ids: Sequence[str],
    tx_ids: Sequence[str],
) -> tuple[str, list[str]]:
    clauses: list[str] = []
    params: list[str] = []
    if bat_ids:
        clauses.append(f"battery_id IN ({_placeholders(bat_ids)})")
        params.extend(bat_ids)
    if mod_ids:
        clauses.append(f"model_id IN ({_placeholders(mod_ids)})")
        params.extend(mod_ids)
    if tx_ids:
        clauses.append(f"transmitter_id IN ({_placeholders(tx_ids)})")
        params.extend(tx_ids)
    if not clauses:
        return "0 = 1", []
    return "(" + " OR ".join(clauses) + ")", params


def _build_maint_clause(
    bat_ids: Sequence[str],
    mod_ids: Sequence[str],
    tx_ids: Sequence[str],
) -> tuple[str, list[str]]:
    clauses: list[str] = []
    params: list[str] = []
    if bat_ids:
        clauses.append(f"(asset_type = 'battery' AND asset_id IN ({_placeholders(bat_ids)}))")
        params.extend(bat_ids)
    if mod_ids:
        clauses.append(f"(asset_type = 'model' AND asset_id IN ({_placeholders(mod_ids)}))")
        params.extend(mod_ids)
    if tx_ids:
        clauses.append(f"(asset_type = 'transmitter' AND asset_id IN ({_placeholders(tx_ids)}))")
        params.extend(tx_ids)
    if not clauses:
        return "0 = 1", []
    return "(" + " OR ".join(clauses) + ")", params


def _collect_plan(conn: sqlite3.Connection, user: sqlite3.Row) -> dict:
    uid = user["id"]
    log_cols = _table_columns(conn, "logs")
    has_training = _table_exists(conn, "training_sessions")

    batteries = conn.execute(
        f"""
        SELECT * FROM batteries
        WHERE owner_id = ? AND UPPER(short_code) IN ({_placeholders(TARGET_BATTERIES)})
        ORDER BY short_code
        """,
        (uid, *TARGET_BATTERIES),
    ).fetchall()

    models = conn.execute(
        f"""
        SELECT * FROM models
        WHERE owner_id = ? AND UPPER(short_code) IN ({_placeholders(TARGET_MODELS)})
        ORDER BY short_code
        """,
        (uid, *TARGET_MODELS),
    ).fetchall()

    transmitters = conn.execute(
        f"""
        SELECT * FROM transmitters
        WHERE owner_id = ? AND UPPER(short_code) IN ({_placeholders(TARGET_TRANSMITTERS)})
        ORDER BY short_code
        """,
        (uid, *TARGET_TRANSMITTERS),
    ).fetchall()

    bat_ids = [r["id"] for r in batteries]
    mod_ids = [r["id"] for r in models]
    tx_ids = [r["id"] for r in transmitters]

    log_link_sql, log_link_params = _build_asset_link_clause(bat_ids, mod_ids, tx_ids)
    maint_sql, maint_params = _build_maint_clause(bat_ids, mod_ids, tx_ids)

    # Logs strictly scoped to Tony O (logged_by_user_id = uid)
    own_logs = conn.execute(
        f"SELECT * FROM logs WHERE logged_by_user_id = ? AND {log_link_sql} ORDER BY timestamp DESC",
        (uid, *log_link_params),
    ).fetchall()

    # Check if any OTHER user has logs pointing to these asset IDs
    other_user_logs = conn.execute(
        f"""
        SELECT l.id, l.timestamp, l.logged_by_user_id, u.display_name AS logged_by_name,
               l.event_type, l.battery_id, l.model_id, l.transmitter_id
        FROM logs l
        LEFT JOIN users u ON u.id = l.logged_by_user_id
        WHERE l.logged_by_user_id != ? AND {log_link_sql}
        ORDER BY l.timestamp DESC
        """,
        (uid, *log_link_params),
    ).fetchall()

    # Maintenance rules & logs strictly scoped to Tony O (owner_id = uid)
    own_maint_rules = conn.execute(
        f"SELECT * FROM maintenance_rules WHERE owner_id = ? AND {maint_sql}",
        (uid, *maint_params),
    ).fetchall()
    own_rule_ids = [r["id"] for r in own_maint_rules]

    if own_rule_ids:
        own_maint_logs = conn.execute(
            f"""
            SELECT * FROM maintenance_logs
            WHERE owner_id = ? AND ({maint_sql} OR rule_id IN ({_placeholders(own_rule_ids)}))
            ORDER BY timestamp DESC
            """,
            (uid, *maint_params, *own_rule_ids),
        ).fetchall()
    else:
        own_maint_logs = conn.execute(
            f"SELECT * FROM maintenance_logs WHERE owner_id = ? AND {maint_sql} ORDER BY timestamp DESC",
            (uid, *maint_params),
        ).fetchall()

    other_maint_rules = conn.execute(
        f"SELECT id, owner_id, asset_type, asset_id, title FROM maintenance_rules WHERE owner_id != ? AND {maint_sql}",
        (uid, *maint_params),
    ).fetchall()
    other_maint_logs = conn.execute(
        f"SELECT id, owner_id, asset_type, asset_id, summary FROM maintenance_logs WHERE owner_id != ? AND {maint_sql}",
        (uid, *maint_params),
    ).fetchall()

    # Dangling asset-reference cleanups on Tony O's REMAINING models & batteries
    remaining_models = conn.execute(
        f"""
        SELECT id, short_code, name, rx_battery_id, rx_battery_2_id,
               default_transmitter_id, preferred_battery_ids
        FROM models
        WHERE owner_id = ?
        """
        + (f" AND id NOT IN ({_placeholders(mod_ids)})" if mod_ids else ""),
        (uid, *mod_ids),
    ).fetchall()

    model_ref_updates: list[dict] = []
    bat_id_set = set(bat_ids)
    tx_id_set = set(tx_ids)
    for rm in remaining_models:
        rx1 = rm["rx_battery_id"]
        rx2 = rm["rx_battery_2_id"]
        dtx = rm["default_transmitter_id"]
        prefs = _parse_id_list(rm["preferred_battery_ids"])
        new_prefs = [pid for pid in prefs if pid not in bat_id_set]

        changes: list[str] = []
        new_rx1 = None if rx1 in bat_id_set else rx1
        if new_rx1 != rx1:
            changes.append("rx_battery_id -> NULL")
        new_rx2 = None if rx2 in bat_id_set else rx2
        if new_rx2 != rx2:
            changes.append("rx_battery_2_id -> NULL")
        new_dtx = None if dtx in tx_id_set else dtx
        if new_dtx != dtx:
            changes.append("default_transmitter_id -> NULL")
        if new_prefs != prefs:
            changes.append(f"preferred_battery_ids removed {len(prefs) - len(new_prefs)} id(s)")
        if changes:
            model_ref_updates.append(
                {
                    "id": rm["id"],
                    "short_code": rm["short_code"],
                    "name": rm["name"],
                    "rx_battery_id": new_rx1,
                    "rx_battery_2_id": new_rx2,
                    "default_transmitter_id": new_dtx,
                    "preferred_battery_ids": json.dumps(new_prefs),
                    "changes": changes,
                }
            )

    remaining_bat_updates: list[sqlite3.Row] = []
    if mod_ids:
        remaining_bat_updates = conn.execute(
            f"""
            SELECT id, short_code, label, last_model_id
            FROM batteries
            WHERE owner_id = ?
              AND last_model_id IN ({_placeholders(mod_ids)})
            """
            + (f" AND id NOT IN ({_placeholders(bat_ids)})" if bat_ids else ""),
            (uid, *mod_ids, *bat_ids),
        ).fetchall()

    # Check OTHER users' models/batteries referencing these assets (e.g. if a club asset)
    other_model_refs = conn.execute(
        """
        SELECT id, owner_id, short_code, name, rx_battery_id, rx_battery_2_id,
               default_transmitter_id, preferred_battery_ids
        FROM models
        WHERE owner_id != ?
        """,
        (uid,),
    ).fetchall()
    other_user_asset_refs: list[str] = []
    for om in other_model_refs:
        if om["rx_battery_id"] in bat_id_set or om["rx_battery_2_id"] in bat_id_set:
            other_user_asset_refs.append(f"models.{om['short_code']} (owner={om['owner_id']}) rx_battery_id")
        if om["default_transmitter_id"] in tx_id_set:
            other_user_asset_refs.append(f"models.{om['short_code']} (owner={om['owner_id']}) default_transmitter_id")
        if any(pid in bat_id_set for pid in _parse_id_list(om["preferred_battery_ids"])):
            other_user_asset_refs.append(f"models.{om['short_code']} (owner={om['owner_id']}) preferred_battery_ids")

    if mod_ids:
        other_bat_refs = conn.execute(
            f"""
            SELECT id, owner_id, short_code FROM batteries
            WHERE owner_id != ? AND last_model_id IN ({_placeholders(mod_ids)})
            """,
            (uid, *mod_ids),
        ).fetchall()
        for ob in other_bat_refs:
            other_user_asset_refs.append(f"batteries.{ob['short_code']} (owner={ob['owner_id']}) last_model_id")

    # Training & dual-flight impact audit
    dual_or_training_logs = []
    if {"is_dual", "trainee_id", "instructor_id", "training_session_id"}.issubset(log_cols):
        for lg in own_logs:
            if (
                lg["is_dual"]
                or lg["trainee_id"]
                or lg["instructor_id"]
                or lg["training_session_id"]
            ):
                dual_or_training_logs.append(lg)

    training_sessions_own_trainee: list[sqlite3.Row] = []
    training_sessions_other_trainee: list[sqlite3.Row] = []
    if has_training and mod_ids:
        ts_rows = conn.execute(
            f"""
            SELECT ts.*, t.display_name AS trainee_name, i.display_name AS instructor_name
            FROM training_sessions ts
            LEFT JOIN users t ON t.id = ts.trainee_id
            LEFT JOIN users i ON i.id = ts.instructor_id
            WHERE ts.model_id IN ({_placeholders(mod_ids)})
            ORDER BY ts.session_date DESC
            """,
            (*mod_ids,),
        ).fetchall()
        for ts in ts_rows:
            if ts["trainee_id"] == uid:
                training_sessions_own_trainee.append(ts)
            else:
                training_sessions_other_trainee.append(ts)

    club_assets = [
        f"{kind}:{r['short_code']} ({r['id']})"
        for kind, rows in (("battery", batteries), ("model", models), ("transmitter", transmitters))
        for r in rows
        if r["is_club_asset"] == 1
    ]

    photo_paths = sorted(
        {
            r["photo_path"]
            for group in (batteries, models, transmitters, own_logs, own_maint_logs)
            for r in group
            if r["photo_path"]
        }
    )

    return {
        "user": user,
        "batteries": batteries,
        "models": models,
        "transmitters": transmitters,
        "bat_ids": bat_ids,
        "mod_ids": mod_ids,
        "tx_ids": tx_ids,
        "own_logs": own_logs,
        "own_maint_rules": own_maint_rules,
        "own_maint_logs": own_maint_logs,
        "model_ref_updates": model_ref_updates,
        "remaining_bat_updates": remaining_bat_updates,
        "dual_or_training_logs": dual_or_training_logs,
        "training_sessions_own_trainee": training_sessions_own_trainee,
        "training_sessions_other_trainee": training_sessions_other_trainee,
        "other_user_logs": other_user_logs,
        "other_maint_rules": other_maint_rules,
        "other_maint_logs": other_maint_logs,
        "other_user_asset_refs": other_user_asset_refs,
        "club_assets": club_assets,
        "photo_paths": photo_paths,
    }


def _print_plan(plan: dict, mode_label: str) -> None:
    u = plan["user"]
    print(f"\nMode: {mode_label}")
    print("-" * 72)
    print(
        f"Matched User: {u['display_name']!r} | id={u['id']} | role={u['role']}"
        + (f" | in_training={u['in_training']}" if "in_training" in u.keys() else "")
    )

    found_bats = {r["short_code"].upper() for r in plan["batteries"]}
    found_mods = {r["short_code"].upper() for r in plan["models"]}
    found_txs = {r["short_code"].upper() for r in plan["transmitters"]}

    print(f"\n[1] Target Batteries to DELETE ({len(plan['batteries'])}):")
    for b in plan["batteries"]:
        club = " [CLUB ASSET!]" if b["is_club_asset"] else ""
        print(
            f"  - {b['short_code']} ({b['id']}): {b['label']!r} | "
            f"status={b['status']} | cycles={b['cycle_count']}{club}"
        )
    missing_bats = sorted(set(TARGET_BATTERIES) - found_bats)
    if missing_bats:
        print(f"  (Not found for this user: {', '.join(missing_bats)})")

    print(f"\n[2] Target Models to DELETE ({len(plan['models'])}):")
    for m in plan["models"]:
        club = " [CLUB ASSET!]" if m["is_club_asset"] else ""
        print(
            f"  - {m['short_code']} ({m['id']}): {m['name']!r} | "
            f"flights={m['total_flights']} | air_mins={m['total_air_mins']}{club}"
        )
    missing_mods = sorted(set(TARGET_MODELS) - found_mods)
    if missing_mods:
        print(f"  (Not found for this user: {', '.join(missing_mods)})")

    print(f"\n[3] Target Transmitters to DELETE ({len(plan['transmitters'])}):")
    for t in plan["transmitters"]:
        club = " [CLUB ASSET!]" if t["is_club_asset"] else ""
        print(
            f"  - {t['short_code']} ({t['id']}): {t['name']!r} | "
            f"hours={t['total_hours']}{club}"
        )
    missing_txs = sorted(set(TARGET_TRANSMITTERS) - found_txs)
    if missing_txs:
        print(f"  (Not found for this user: {', '.join(missing_txs)})")

    own_logs = plan["own_logs"]
    by_event = Counter((r["event_type"] or "UNKNOWN").upper() for r in own_logs)
    print(f"\n[4] Linked Activity/Flight/Cycle Logs to DELETE (logged_by_user_id={u['id']}): {len(own_logs)}")
    if by_event:
        for ev, cnt in sorted(by_event.items()):
            print(f"  - {ev}: {cnt}")
        print("  Sample/matched log rows (newest first, up to 25):")
        for r in own_logs[:25]:
            print(
                f"    {r['timestamp']} | {r['event_type']:<11} | id={r['id']} | "
                f"mod={r['model_id'] or '-'} bat={r['battery_id'] or '-'} tx={r['transmitter_id'] or '-'}"
            )
        if len(own_logs) > 25:
            print(f"    ... and {len(own_logs) - 25} more log row(s)")

    print(f"\n[5] Linked Maintenance Rows to DELETE (owner_id={u['id']}):")
    print(f"  - maintenance_rules: {len(plan['own_maint_rules'])}")
    for r in plan["own_maint_rules"]:
        print(f"      {r['id']} | {r['asset_type']}:{r['asset_id']} | {r['title']!r}")
    print(f"  - maintenance_logs:  {len(plan['own_maint_logs'])}")
    for r in plan["own_maint_logs"][:20]:
        print(
            f"      {r['timestamp']} | {r['asset_type']}:{r['asset_id']} | "
            f"{r['category']} | {r['summary']!r}"
        )
    if len(plan["own_maint_logs"]) > 20:
        print(f"      ... and {len(plan['own_maint_logs']) - 20} more maintenance log row(s)")

    print(f"\n[6] Dangling Reference Cleanups on {u['display_name']}'s REMAINING Assets:")
    print(f"  - remaining models updated:    {len(plan['model_ref_updates'])}")
    for upd in plan["model_ref_updates"]:
        print(f"      {upd['short_code']} ({upd['name']!r}): {', '.join(upd['changes'])}")
    print(f"  - remaining batteries updated: {len(plan['remaining_bat_updates'])}")
    for b in plan["remaining_bat_updates"]:
        print(f"      {b['short_code']} ({b['label']!r}): last_model_id -> NULL")
    print(
        f"  - {u['display_name']}'s own training_sessions (model_id -> NULL, session kept): "
        f"{len(plan['training_sessions_own_trainee'])}"
    )

    print("\n[7] Training / Instructor & Cross-User Impact Audit:")
    print(f"  - Club-flagged target assets (is_club_asset=1):          {len(plan['club_assets'])}")
    for item in plan["club_assets"]:
        print(f"      WARNING: {item}")
    print(f"  - Dual/training logs among Tony O's logs to delete:      {len(plan['dual_or_training_logs'])}")
    for lg in plan["dual_or_training_logs"]:
        print(
            f"      WARNING: {lg['timestamp']} id={lg['id']} is_dual={lg['is_dual']} "
            f"instructor_id={lg['instructor_id']} trainee_id={lg['trainee_id']} "
            f"training_session_id={lg['training_session_id']}"
        )
    print(
        f"  - Other trainees' training_sessions referencing M01/M02: "
        f"{len(plan['training_sessions_other_trainee'])} (NOT modified)"
    )
    for ts in plan["training_sessions_other_trainee"]:
        print(
            f"      INFO: session {ts['id']} ({ts['session_date']}) "
            f"trainee={ts['trainee_name']!r} instructor={ts['instructor_name']!r} model_id={ts['model_id']}"
        )
    print(f"  - Other users' logs referencing these asset IDs:         {len(plan['other_user_logs'])} (NOT deleted)")
    for ol in plan["other_user_logs"][:10]:
        print(
            f"      WARNING: {ol['timestamp']} by {ol['logged_by_name']!r} ({ol['logged_by_user_id']}) "
            f"event={ol['event_type']}"
        )
    print(f"  - Other users' maint rules referencing these asset IDs:  {len(plan['other_maint_rules'])} (NOT deleted)")
    print(f"  - Other users' maint logs referencing these asset IDs:   {len(plan['other_maint_logs'])} (NOT deleted)")
    print(f"  - Other users' fleet rows referencing these asset IDs:   {len(plan['other_user_asset_refs'])} (NOT modified)")
    for ref in plan["other_user_asset_refs"]:
        print(f"      WARNING: {ref}")

    if plan["photo_paths"]:
        print(
            f"\n[8] Photo Files Referenced by Deleted Rows ({len(plan['photo_paths'])}) "
            f"(left untouched on disk):"
        )
        for p in plan["photo_paths"]:
            print(f"  - {p}")
    print("-" * 72)


def _has_cross_user_or_training_warnings(plan: dict) -> list[str]:
    reasons: list[str] = []
    if plan["club_assets"]:
        reasons.append(f"{len(plan['club_assets'])} target asset(s) marked is_club_asset=1")
    if plan["dual_or_training_logs"]:
        reasons.append(f"{len(plan['dual_or_training_logs'])} matched log(s) have dual/training attribution")
    if plan["other_user_logs"]:
        reasons.append(f"{len(plan['other_user_logs'])} other-user log(s) reference these asset IDs")
    if plan["other_maint_rules"] or plan["other_maint_logs"]:
        reasons.append("other-user maintenance rules/logs reference these asset IDs")
    if plan["other_user_asset_refs"]:
        reasons.append("other-user fleet items reference these asset IDs")
    if plan["training_sessions_other_trainee"]:
        reasons.append("other trainees' training_sessions reference M01/M02")
    return reasons


def _apply_plan(conn: sqlite3.Connection, plan: dict) -> dict[str, int]:
    uid = plan["user"]["id"]
    bat_ids = plan["bat_ids"]
    mod_ids = plan["mod_ids"]
    tx_ids = plan["tx_ids"]
    log_ids = [r["id"] for r in plan["own_logs"]]
    rule_ids = [r["id"] for r in plan["own_maint_rules"]]
    mlog_ids = [r["id"] for r in plan["own_maint_logs"]]
    ts_own_ids = [r["id"] for r in plan["training_sessions_own_trainee"]]

    counts = {
        "logs_deleted": 0,
        "maintenance_logs_deleted": 0,
        "maintenance_rules_deleted": 0,
        "models_refs_cleared": 0,
        "batteries_refs_cleared": 0,
        "own_training_sessions_model_cleared": 0,
        "batteries_deleted": 0,
        "models_deleted": 0,
        "transmitters_deleted": 0,
    }

    conn.execute("BEGIN IMMEDIATE")
    try:
        if log_ids:
            cur = conn.execute(
                f"DELETE FROM logs WHERE logged_by_user_id = ? AND id IN ({_placeholders(log_ids)})",
                (uid, *log_ids),
            )
            counts["logs_deleted"] = cur.rowcount

        if mlog_ids:
            cur = conn.execute(
                f"DELETE FROM maintenance_logs WHERE owner_id = ? AND id IN ({_placeholders(mlog_ids)})",
                (uid, *mlog_ids),
            )
            counts["maintenance_logs_deleted"] = cur.rowcount

        if rule_ids:
            cur = conn.execute(
                f"DELETE FROM maintenance_rules WHERE owner_id = ? AND id IN ({_placeholders(rule_ids)})",
                (uid, *rule_ids),
            )
            counts["maintenance_rules_deleted"] = cur.rowcount

        for upd in plan["model_ref_updates"]:
            cur = conn.execute(
                """
                UPDATE models
                SET rx_battery_id = ?, rx_battery_2_id = ?,
                    default_transmitter_id = ?, preferred_battery_ids = ?
                WHERE owner_id = ? AND id = ?
                """,
                (
                    upd["rx_battery_id"],
                    upd["rx_battery_2_id"],
                    upd["default_transmitter_id"],
                    upd["preferred_battery_ids"],
                    uid,
                    upd["id"],
                ),
            )
            counts["models_refs_cleared"] += cur.rowcount

        if plan["remaining_bat_updates"]:
            rem_bat_ids = [b["id"] for b in plan["remaining_bat_updates"]]
            cur = conn.execute(
                f"UPDATE batteries SET last_model_id = NULL WHERE owner_id = ? AND id IN ({_placeholders(rem_bat_ids)})",
                (uid, *rem_bat_ids),
            )
            counts["batteries_refs_cleared"] = cur.rowcount

        if ts_own_ids:
            cur = conn.execute(
                f"UPDATE training_sessions SET model_id = NULL WHERE trainee_id = ? AND id IN ({_placeholders(ts_own_ids)})",
                (uid, *ts_own_ids),
            )
            counts["own_training_sessions_model_cleared"] = cur.rowcount

        if bat_ids:
            cur = conn.execute(
                f"DELETE FROM batteries WHERE owner_id = ? AND id IN ({_placeholders(bat_ids)})",
                (uid, *bat_ids),
            )
            counts["batteries_deleted"] = cur.rowcount

        if mod_ids:
            cur = conn.execute(
                f"DELETE FROM models WHERE owner_id = ? AND id IN ({_placeholders(mod_ids)})",
                (uid, *mod_ids),
            )
            counts["models_deleted"] = cur.rowcount

        if tx_ids:
            cur = conn.execute(
                f"DELETE FROM transmitters WHERE owner_id = ? AND id IN ({_placeholders(tx_ids)})",
                (uid, *tx_ids),
            )
            counts["transmitters_deleted"] = cur.rowcount

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return counts


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Safely remove B01-B03, M01-M02, T01 and linked logs for user "Tony O".'
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=_default_db_path(),
        help="Path to rc_logger.db (default: ./data/rc_logger.db if present, else /data/rc_logger.db)",
    )
    parser.add_argument(
        "--user",
        default=TARGET_DISPLAY_NAME,
        help=f"Display name to match (default: {TARGET_DISPLAY_NAME!r})",
    )
    parser.add_argument(
        "--user-id",
        default=None,
        help="Optional explicit users.id to target instead of display_name lookup",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Inspect and print what would be deleted without modifying the DB (default)",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Execute deletions inside a single SQLite transaction",
    )
    parser.add_argument(
        "--allow-shared-or-training",
        action="store_true",
        help="Allow --apply even if target assets are club assets or referenced by training/other-user rows",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    db_path: Path = args.db.expanduser().resolve()
    if not db_path.is_file():
        sys.exit(f"ERROR: Database file not found: {db_path}")

    _print_backup_reminder(db_path)

    if args.apply:
        conn = sqlite3.connect(str(db_path), timeout=15, isolation_level=None)
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=15)

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    try:
        user = _find_user(conn, args.user, args.user_id)
        plan = _collect_plan(conn, user)
        _print_plan(plan, "APPLY (LIVE TRANSACTION)" if args.apply else "DRY RUN (READ-ONLY)")

        total_assets = len(plan["bat_ids"]) + len(plan["mod_ids"]) + len(plan["tx_ids"])
        if total_assets == 0:
            print("Nothing to delete: none of B01-B03, M01-M02, or T01 exist for this user.")
            return 0

        if not args.apply:
            print("Dry run complete. No changes were made.")
            print("To execute these changes after backing up rc_logger.db, re-run with --apply.")
            return 0

        warnings = _has_cross_user_or_training_warnings(plan)
        if warnings and not args.allow_shared_or_training:
            print("ABORTED: Safety check detected cross-user, club-asset, or training references:")
            for w in warnings:
                print(f"  - {w}")
            print("Review the audit above. Re-run with --apply --allow-shared-or-training if intentional.")
            return 2

        counts = _apply_plan(conn, plan)
        print("Transaction COMMITTED successfully. Rows affected:")
        for key, val in counts.items():
            print(f"  - {key}: {val}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

import json
import uuid
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.auth import get_current_user, require_instructor
from app.db import get_db, now_iso
from app.schemas import TrainingOptInPayload, TrainingSessionCreatePayload
from app.services.ai_briefing import generate_trainee_briefing

router = APIRouter()

BMFA_A_MILESTONES = [
    {"key": "a_preflight", "code": "A(a)", "anchor": "a-a", "label": "Pre-flight checks (SWEETS, airframe & UK Flyer/Operator ID)"},
    {"key": "b_takeoff", "code": "A(b)", "anchor": "a-b", "label": "Failsafe demonstration (throttle to idle/off; restraint verified)"},
    {"key": "c_circuit", "code": "A(c)", "anchor": "a-c", "label": "Take-off into wind, steady climb-out (100–150 ft) & initial circuit"},
    {"key": "d_figure_eight", "code": "A(d)", "anchor": "a-d", "label": "Figure of eight (into-wind entry, crossover in front & away)"},
    {"key": "e_low_pass", "code": "A(e)", "anchor": "a-e", "label": "Rectangular circuit, final approach & safe go-around decision"},
    {"key": "f_overshoot", "code": "A(f)", "anchor": "a-f", "label": "Smooth landing in designated area, field calls & retrieval"},
    {"key": "g_deadstick", "code": "A(g)", "anchor": "a-g", "label": "Second take-off into wind & climb to circuit height"},
    {"key": "h_approach", "code": "A(h)", "anchor": "a-h", "label": "Rectangular circuit in opposite direction (downwind circuit & calls)"},
    {"key": "i_landing", "code": "A(i)", "anchor": "a-i", "label": "Simulated 'dead stick' glide & landing from ~200 ft (turn away from line)"},
    {"key": "j_disarm", "code": "A(j)", "anchor": "a-j", "label": "Model restraint, disarm / engine stop & transmitter off"},
    {"key": "k_postflight", "code": "A(k)", "anchor": "a-k", "label": "Post-flight airframe, control & battery/fuel safety checks"},
    {"key": "l_rules_qa", "code": "A(l)", "anchor": "a-l", "label": "Theory: 5+ safety questions & BMFA RCC / Article 16 mandatory Q&A"},
]

_MILESTONE_KEYS = [m["key"] for m in BMFA_A_MILESTONES]


def _parse_milestones(raw: Optional[str]) -> dict[str, int]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        out: dict[str, int] = {}
        for k in _MILESTONE_KEYS:
            v = parsed.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v in (0, 1, 2):
                out[k] = v
        return out
    except Exception:
        return {}


def _build_trainee_summary(db, trainee_row, instructor_id: Optional[str] = None) -> dict:
    trainee_id = trainee_row["id"]
    session_rows = db.execute(
        """
        SELECT s.*, u.display_name AS instructor_name,
               m.short_code AS model_code, m.name AS model_name
        FROM training_sessions s
        LEFT JOIN users u ON s.instructor_id = u.id
        LEFT JOIN models m ON s.model_id = m.id
        WHERE s.trainee_id = ?
        ORDER BY s.session_date DESC, s.created_at DESC
        """,
        (trainee_id,),
    ).fetchall()

    current_ratings = {k: 0 for k in _MILESTONE_KEYS}
    for row in reversed(session_rows):
        parsed = _parse_milestones(row["milestones_json"])
        for k, val in parsed.items():
            current_ratings[k] = val

    sessions = []
    for row in session_rows:
        d = dict(row)
        d["milestones"] = _parse_milestones(row["milestones_json"])
        sessions.append(d)

    dual_flight_count = db.execute(
        """
        SELECT COUNT(DISTINCT timestamp) FROM logs
        WHERE trainee_id = ? AND is_dual = 1 AND event_type = 'FLIGHT'
        """,
        (trainee_id,),
    ).fetchone()[0]

    unlinked_today = 0
    if instructor_id:
        today_str = now_iso()[:10]
        unlinked_today = db.execute(
            """
            SELECT COUNT(DISTINCT timestamp) FROM logs
            WHERE event_type = 'FLIGHT'
              AND is_dual = 1
              AND trainee_id = ?
              AND instructor_id = ?
              AND COALESCE(training_session_id, '') = ''
              AND substr(timestamp, 1, 10) = ?
            """,
            (trainee_id, instructor_id, today_str),
        ).fetchone()[0]

    proficient_count = sum(1 for k in _MILESTONE_KEYS if current_ratings[k] == 2)

    return {
        "trainee": {
            "id": trainee_row["id"],
            "display_name": trainee_row["display_name"],
            "in_training": bool(trainee_row["in_training"]),
            "ai_briefing_text": trainee_row["ai_briefing_text"] or "",
            "ai_briefing_updated_at": trainee_row["ai_briefing_updated_at"],
        },
        "milestones": BMFA_A_MILESTONES,
        "current_ratings": current_ratings,
        "proficient_count": proficient_count,
        "total_milestones": len(BMFA_A_MILESTONES),
        "dual_flight_count": int(dual_flight_count or 0),
        "unlinked_dual_flights_today": int(unlinked_today or 0),
        "sessions": sessions,
    }


@router.post("/api/training/opt-in")
def set_training_opt_in(payload: TrainingOptInPayload, user=Depends(get_current_user)):
    with get_db() as db:
        db.execute(
            "UPDATE users SET in_training = ? WHERE id = ?",
            (1 if payload.in_training else 0, user["id"]),
        )
    return {"ok": True, "in_training": bool(payload.in_training)}


@router.get("/api/training/overview")
def get_training_overview(user=Depends(get_current_user)):
    is_instructor = user["role"] in ("instructor", "admin")
    with get_db() as db:
        me_row = db.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        in_training = bool(me_row["in_training"]) if me_row else False
        my_progress = _build_trainee_summary(db, me_row) if (me_row and in_training) else None

        trainees = []
        if is_instructor:
            t_rows = db.execute(
                """
                SELECT * FROM users
                WHERE in_training = 1
                ORDER BY LOWER(display_name) ASC
                """
            ).fetchall()
            for tr in t_rows:
                summary = _build_trainee_summary(db, tr, instructor_id=user["id"])
                trainees.append({
                    "id": tr["id"],
                    "display_name": tr["display_name"],
                    "proficient_count": summary["proficient_count"],
                    "total_milestones": summary["total_milestones"],
                    "dual_flight_count": summary["dual_flight_count"],
                    "unlinked_dual_flights_today": summary["unlinked_dual_flights_today"],
                    "last_session_date": summary["sessions"][0]["session_date"] if summary["sessions"] else None,
                    "ai_briefing_updated_at": tr["ai_briefing_updated_at"],
                })

    return {
        "milestones": BMFA_A_MILESTONES,
        "in_training": in_training,
        "my_progress": my_progress,
        "is_instructor": is_instructor,
        "trainees": trainees,
    }


@router.get("/api/training/trainees/{trainee_id}")
def get_trainee_detail(trainee_id: str, instructor=Depends(require_instructor)):
    with get_db() as db:
        trainee = db.execute("SELECT * FROM users WHERE id = ?", (trainee_id,)).fetchone()
        if not trainee:
            raise HTTPException(status_code=404, detail="Trainee not found")
        if not trainee["in_training"]:
            raise HTTPException(status_code=403, detail="Member has not opted in to BMFA training tracking")
        return _build_trainee_summary(db, trainee, instructor_id=instructor["id"])


@router.post("/api/training/sessions")
def create_training_session(
    payload: TrainingSessionCreatePayload,
    background_tasks: BackgroundTasks,
    instructor=Depends(require_instructor),
):
    session_date = (payload.session_date or now_iso()[:10]).strip()[:10]
    if len(session_date) != 10:
        session_date = now_iso()[:10]
    session_id = f"trn_{uuid.uuid4().hex[:12]}"
    created_at = now_iso()

    with get_db() as db:
        trainee = db.execute("SELECT * FROM users WHERE id = ?", (payload.trainee_id,)).fetchone()
        if not trainee:
            raise HTTPException(status_code=404, detail="Trainee not found")
        if not trainee["in_training"]:
            raise HTTPException(status_code=403, detail="Member has not opted in to BMFA training tracking")

        unlinked_rows = db.execute(
            """
            SELECT id, timestamp, model_id, location_name
            FROM logs
            WHERE event_type = 'FLIGHT'
              AND is_dual = 1
              AND trainee_id = ?
              AND instructor_id = ?
              AND COALESCE(training_session_id, '') = ''
              AND substr(timestamp, 1, 10) = ?
            ORDER BY timestamp ASC
            """,
            (payload.trainee_id, instructor["id"], session_date),
        ).fetchall()

        linked_timestamps = {r["timestamp"] for r in unlinked_rows}
        linked_flight_count = len(linked_timestamps)

        if payload.flight_count is not None and payload.flight_count > 0:
            flight_count = payload.flight_count
        else:
            flight_count = linked_flight_count

        model_id = (payload.model_id or "").strip() or None
        location_name = (payload.location_name or "").strip()
        if unlinked_rows:
            if not model_id:
                model_id = next((r["model_id"] for r in reversed(unlinked_rows) if r["model_id"]), None)
            if not location_name:
                location_name = next((r["location_name"] for r in reversed(unlinked_rows) if r["location_name"]), "")

        milestones_clean = {k: int(v) for k, v in payload.milestones.items() if k in _MILESTONE_KEYS}

        db.execute(
            """
            INSERT INTO training_sessions (
                id, trainee_id, instructor_id, session_date, location_name,
                model_id, flight_count, milestones_json, notes, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                payload.trainee_id,
                instructor["id"],
                session_date,
                location_name,
                model_id,
                flight_count,
                json.dumps(milestones_clean),
                payload.notes.strip(),
                created_at,
            ),
        )

        if unlinked_rows:
            placeholders = ",".join("?" for _ in unlinked_rows)
            db.execute(
                f"UPDATE logs SET training_session_id = ? WHERE id IN ({placeholders})",
                [session_id, *[r["id"] for r in unlinked_rows]],
            )

    background_tasks.add_task(generate_trainee_briefing, payload.trainee_id)
    return {"ok": True, "id": session_id, "linked_flights": linked_flight_count, "flight_count": flight_count}

import json
import urllib.request
from datetime import datetime, timedelta, timezone

from app.config import OLLAMA_MODEL, OLLAMA_URL
from app.db import get_db, now_iso

_RATING_LABELS = {
    0: "Not Covered",
    1: "Practising",
    2: "Proficient",
}


def generate_trainee_briefing(trainee_id: str) -> None:
    """Call local Ollama to generate a concise UK-English pre-flight briefing for a trainee.

    All network, timeout, and parsing errors are caught silently so FastAPI background
    tasks never crash if Ollama is offline or unavailable.
    """
    try:
        from app.routers.training import BMFA_A_MILESTONES

        milestone_by_key = {m["key"]: m for m in BMFA_A_MILESTONES}
        cutoff_30 = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()

        with get_db() as db:
            trainee = db.execute(
                "SELECT id, display_name, in_training FROM users WHERE id = ?",
                (trainee_id,),
            ).fetchone()
            if not trainee or not trainee["in_training"]:
                return

            sessions = db.execute(
                """
                SELECT s.*, u.display_name AS instructor_name, m.name AS model_name
                FROM training_sessions s
                LEFT JOIN users u ON s.instructor_id = u.id
                LEFT JOIN models m ON s.model_id = m.id
                WHERE s.trainee_id = ?
                ORDER BY s.session_date DESC, s.created_at DESC
                LIMIT 5
                """,
                (trainee_id,),
            ).fetchall()

            total_dual = db.execute(
                """
                SELECT COUNT(DISTINCT timestamp) FROM logs
                WHERE trainee_id = ? AND is_dual = 1 AND event_type = 'FLIGHT'
                """,
                (trainee_id,),
            ).fetchone()[0]
            recent_dual = db.execute(
                """
                SELECT COUNT(DISTINCT timestamp) FROM logs
                WHERE trainee_id = ? AND is_dual = 1 AND event_type = 'FLIGHT' AND timestamp >= ?
                """,
                (trainee_id, cutoff_30),
            ).fetchone()[0]

        current_ratings = {m["key"]: 0 for m in BMFA_A_MILESTONES}
        session_lines = []
        for s in reversed(sessions):
            try:
                parsed = json.loads(s["milestones_json"] or "{}")
                if not isinstance(parsed, dict):
                    parsed = {}
            except Exception:
                parsed = {}

            rated_parts = []
            for m in BMFA_A_MILESTONES:
                k = m["key"]
                if k in parsed:
                    val = parsed[k]
                    if val in (0, 1, 2):
                        current_ratings[k] = val
                        if val > 0:
                            rated_parts.append(f"{m['code']} {m['label']}: {_RATING_LABELS[val]}")

            meta = f"{s['session_date']} ({s['flight_count']} dual flights"
            if s["model_name"]:
                meta += f", model: {s['model_name']}"
            if s["instructor_name"]:
                meta += f", instructor: {s['instructor_name']}"
            meta += ")"
            notes_str = (s["notes"] or "").strip()
            line = f"- {meta}"
            if rated_parts:
                line += f"\n  Milestones: {'; '.join(rated_parts)}"
            if notes_str:
                line += f"\n  Instructor notes: {notes_str}"
            session_lines.append(line)

        proficient_items = [
            f"{m['code']} {m['label']}"
            for m in BMFA_A_MILESTONES
            if current_ratings[m["key"]] == 2
        ]
        practising_items = [
            f"{m['code']} {m['label']}"
            for m in BMFA_A_MILESTONES
            if current_ratings[m["key"]] == 1
        ]
        not_covered_items = [
            f"{m['code']} {m['label']}"
            for m in BMFA_A_MILESTONES
            if current_ratings[m["key"]] == 0
        ]

        prompt = (
            "You are a supportive BMFA fixed-wing flying club instructor writing a short pre-flight briefing "
            "for a club trainee working towards their BMFA Fixed-Wing 'A' Certificate.\n\n"
            f"Trainee: {trainee['display_name']}\n"
            f"Dual flights logged: {total_dual} total ({recent_dual} in the last 30 days)\n"
            f"Proficient ({len(proficient_items)}/12): {', '.join(proficient_items) or 'None yet'}\n"
            f"Currently practising ({len(practising_items)}): {', '.join(practising_items) or 'None'}\n"
            f"Not yet covered ({len(not_covered_items)}): {', '.join(not_covered_items) or 'None'}\n\n"
            "Recent training sessions (up to last 5):\n"
            f"{chr(10).join(session_lines) if session_lines else '- No formal sign-off sessions recorded yet.'}\n\n"
            "Instructions:\n"
            "- Write directly to the trainee in the second person (e.g. 'Good work on...', 'Focus on...'), not third person.\n"
            "- Write a concise, encouraging pre-flight briefing as 3 to 4 clean Markdown bullet points starting with '- '.\n"
            "- Use UK English spelling (e.g. 'practising', 'manoeuvre', 'centre').\n"
            "- Highlight their strongest areas so far and recommend 1 to 2 practical focus items for their next flying session.\n"
            "- Output only the bullet points with no introductory preamble, greeting, heading, or sign-off."
        )

        body = json.dumps({
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2},
        }).encode("utf-8")

        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)

        briefing_text = (data.get("response") or "").strip()
        if not briefing_text:
            return

        with get_db() as db:
            db.execute(
                "UPDATE users SET ai_briefing_text = ?, ai_briefing_updated_at = ? WHERE id = ?",
                (briefing_text, now_iso(), trainee_id),
            )
    except Exception:
        return

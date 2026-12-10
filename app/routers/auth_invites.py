import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth import get_current_user, require_admin, set_session_cookie
from app.config import APP_BASE_URL
from app.db import get_db, hash_token, now_iso
from app.schemas import ClearLogsPayload, InvitePayload, JoinPayload

router = APIRouter()


@router.post("/api/join/{token}")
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


@router.post("/api/pair-device")
def create_device_pair(user=Depends(get_current_user)):
    raw_token = secrets.token_urlsafe(20)
    expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).replace(microsecond=0).isoformat()
    with get_db() as db:
        db.execute(
            "INSERT INTO device_pairs (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (hash_token(raw_token), user["id"], expires),
        )
    return {"pair_url": f"{APP_BASE_URL}/pair/{raw_token}"}


@router.post("/api/pair/{token}")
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


@router.delete("/api/sessions/{session_prefix}")
def revoke_session(session_prefix: str, user=Depends(get_current_user)):
    if len(session_prefix) < 12:
        raise HTTPException(status_code=400, detail="Invalid session identifier")
    with get_db() as db:
        db.execute(
            "DELETE FROM user_sessions WHERE user_id = ? AND session_hash LIKE ? AND session_hash != ?",
            (user["id"], f"{session_prefix}%", user["current_session_hash"]),
        )
    return {"ok": True}


@router.post("/api/invites")
def create_invite(payload: InvitePayload, admin=Depends(require_admin)):
    role = payload.role if payload.role in ("member", "instructor", "admin") else "member"
    raw_token = secrets.token_urlsafe(20)
    with get_db() as db:
        db.execute(
            "INSERT INTO invites (token_hash, role, label, created_by, created_at) VALUES (?, ?, ?, ?, ?)",
            (hash_token(raw_token), role, payload.label.strip(), admin["id"], now_iso()),
        )
    return {"invite_url": f"{APP_BASE_URL}/join/{raw_token}"}


@router.get("/api/invites")
def list_invites(admin=Depends(require_admin)):
    """Return all unused member invites ordered newest first."""
    with get_db() as db:
        rows = db.execute(
            "SELECT token_hash, role, label, created_at FROM invites WHERE used_at IS NULL ORDER BY created_at DESC"
        ).fetchall()
    return {"invites": [dict(r) for r in rows]}


@router.post("/api/invites/{token_hash}/reissue")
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


@router.delete("/api/invites/{token_hash}")
def cancel_invite(token_hash: str, admin=Depends(require_admin)):
    """Delete an unused pending invite by token_hash."""
    with get_db() as db:
        cur = db.execute("DELETE FROM invites WHERE token_hash = ? AND used_at IS NULL", (token_hash,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pending invite not found")
    return {"ok": True}


@router.post("/api/account/clear-logs")
def clear_account_logs(payload: ClearLogsPayload, user=Depends(get_current_user)):
    """Atomically clear personal non-dual logs, unlink trainee attribution, and reset personal batteries."""
    if payload.confirm != "RESET":
        raise HTTPException(status_code=400, detail="Confirmation must equal 'RESET'")
    uid = user["id"]
    ts = now_iso()
    with get_db() as db:
        db.execute("BEGIN")
        try:
            del_cur = db.execute(
                "DELETE FROM logs WHERE logged_by_user_id = ? AND is_dual = 0",
                (uid,),
            )
            unlink_cur = db.execute(
                "UPDATE logs SET trainee_id = NULL WHERE trainee_id = ?",
                (uid,),
            )
            bat_cur = db.execute(
                """
                UPDATE batteries
                SET cycle_count = 0,
                    status = 'READY',
                    active_fault = '',
                    flights_since_charge = 0,
                    status_updated_at = ?
                WHERE owner_id = ? AND is_club_asset = 0
                """,
                (ts, uid),
            )
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
    return {
        "ok": True,
        "logs_deleted": del_cur.rowcount,
        "training_unlinked": unlink_cur.rowcount,
        "batteries_reset": bat_cur.rowcount,
    }

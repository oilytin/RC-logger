import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.auth import get_current_user, require_admin
from app.config import APP_BASE_URL, MAX_IMPORT_BYTES
from app.db import get_db, hash_token, now_iso
from app.schemas import RoleUpdatePayload, SupportPayload
from app.services.backup import erase_user_and_photos, restore_backup_for_user

router = APIRouter()


@router.get("/api/admin/users")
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


@router.patch("/api/admin/users/{target_id}/role")
def update_user_role(target_id: str, payload: RoleUpdatePayload, admin=Depends(require_admin)):
    with get_db() as db:
        target = db.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        if target["role"] == "admin" and payload.role != "admin":
            admin_count = db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot demote the last remaining administrator")
        db.execute("UPDATE users SET role = ? WHERE id = ?", (payload.role, target_id))
    return {"ok": True}


@router.post("/api/admin/users/{target_id}/sessions/revoke-all")
def admin_revoke_user_sessions(target_id: str, admin=Depends(require_admin)):
    with get_db() as db:
        if target_id == admin["id"]:
            db.execute("DELETE FROM user_sessions WHERE user_id = ? AND session_hash != ?", (target_id, admin["current_session_hash"]))
        else:
            db.execute("DELETE FROM user_sessions WHERE user_id = ?", (target_id,))
    return {"ok": True}


@router.delete("/api/admin/users/{target_id}")
def admin_delete_user(target_id: str, admin=Depends(require_admin)):
    if target_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Use 'Delete Account' under Data & Privacy to erase your own account")
    with get_db() as db:
        target = db.execute("SELECT id FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        erase_user_and_photos(db, target_id)
    return {"ok": True}


@router.post("/api/admin/users/{target_id}/reissue-link")
def admin_reissue_user_link(target_id: str, admin=Depends(require_admin)):
    """Create a single-use recovery/login link bound directly to an existing member account (24h expiry)."""
    raw_token = secrets.token_urlsafe(20)
    now_dt = datetime.now(timezone.utc)
    created_at = now_dt.replace(microsecond=0).isoformat()
    expires_at = (now_dt + timedelta(hours=24)).replace(microsecond=0).isoformat()
    with get_db() as db:
        target = db.execute("SELECT id, display_name, role FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Member not found")
        db.execute(
            "INSERT INTO invites (token_hash, role, label, created_by, created_at, expires_at, user_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (hash_token(raw_token), target["role"], f"Recovery: {target['display_name']}", admin["id"], created_at, expires_at, target_id),
        )
    return {"invite_url": f"{APP_BASE_URL}/join/{raw_token}", "expires_at": expires_at}


@router.post("/api/support")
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


@router.get("/api/admin/support")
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


@router.post("/api/admin/support/{request_id}/resolve")
def admin_resolve_support_request(request_id: str, admin=Depends(require_admin)):
    with get_db() as db:
        cur = db.execute("UPDATE support_requests SET status = 'resolved' WHERE id = ?", (request_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Support request not found")
    return {"ok": True}


@router.post("/api/import/json")
async def self_import_backup(file: UploadFile = File(...), user=Depends(get_current_user)):
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Backup file exceeds 5 MB limit")
    with get_db() as db:
        summary = restore_backup_for_user(db, user["id"], raw)
    return {"ok": True, "summary": summary}


@router.post("/api/admin/users/{target_id}/import")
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

from fastapi import Depends, HTTPException, Request, Response

from app.config import APP_BASE_URL
from app.db import get_db, hash_token, now_iso


def set_session_cookie(response: Response, raw_session: str):
    response.set_cookie(
        key="rc_session",
        value=raw_session,
        max_age=365 * 24 * 3600,
        httponly=True,
        secure=APP_BASE_URL.startswith("https://"),
        samesite="lax",
    )


def get_current_user(request: Request):
    raw_session = request.cookies.get("rc_session")
    if not raw_session:
        raise HTTPException(status_code=401, detail="Not signed in")
    s_hash = hash_token(raw_session)
    with get_db() as db:
        row = db.execute(
            """
            SELECT u.* FROM users u
            JOIN user_sessions s ON s.user_id = u.id
            WHERE s.session_hash = ?
            """,
            (s_hash,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid session")
        db.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now_iso(), row["id"]))
        user = dict(row)
        user["current_session_hash"] = s_hash
        return user


def require_admin(user=Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


def require_instructor(user=Depends(get_current_user)):
    if user["role"] not in ("instructor", "admin"):
        raise HTTPException(status_code=403, detail="Instructor or admin access required")
    return user

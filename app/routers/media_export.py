import csv
import io
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.auth import get_current_user
from app.config import PHOTOS_DIR
from app.db import get_db
from app.routers.flights import get_state
from app.services.backup import erase_user_and_photos

router = APIRouter()


@router.post("/api/upload-photo")
async def upload_photo(file: UploadFile = File(...), user=Depends(get_current_user)):
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Compressed photo must be under 2 MB")
    filename = f"{uuid.uuid4().hex}.jpg"
    (PHOTOS_DIR / filename).write_bytes(data)
    return {"photo_path": f"/photos/{filename}"}


@router.get("/photos/{filename}")
def serve_photo(filename: str, user=Depends(get_current_user)):
    target = PHOTOS_DIR / Path(filename).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(target, media_type="image/jpeg")


@router.get("/api/export/csv")
def export_csv(user=Depends(get_current_user)):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Timestamp", "Event", "Battery", "Model", "Transmitter", "Location", "Weather", "Mins", "EndVoltage", "PerCellV", "mAhUsed", "mAhReplaced", "CapacityPct", "CellIR_mOhms", "OverrideNote", "Notes"])
    with get_db() as db:
        rows = db.execute(
            """
            SELECT l.*, b.short_code AS bat_code, m.name AS model_name, t.name AS tx_name
            FROM logs l
            LEFT JOIN batteries b ON l.battery_id = b.id
            LEFT JOIN models m ON l.model_id = m.id
            LEFT JOIN transmitters t ON l.transmitter_id = t.id
            WHERE l.logged_by_user_id = ?
            ORDER BY l.timestamp DESC
            """,
            (user["id"],),
        ).fetchall()
        for r in rows:
            writer.writerow([
                r["timestamp"], r["event_type"], r["bat_code"] or "", r["model_name"] or "", r["tx_name"] or "",
                r["location_name"], r["weather_summary"] or "", r["flight_mins"], r["end_voltage"] or "", r["per_cell_voltage"] or "",
                r["mah_used"] or "", r["mah_replaced"] or "", r["capacity_pct"] or "",
                r["cell_ir_mohms"], r["override_note"] or "", r["notes"],
            ])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="rc-flight-logs.csv"'})


@router.get("/api/export/json")
def export_json(user=Depends(get_current_user)):
    return JSONResponse(content=get_state(user), headers={"Content-Disposition": 'attachment; filename="rc-account-export.json"'})


@router.delete("/api/account")
def delete_account(response: Response, user=Depends(get_current_user)):
    with get_db() as db:
        erase_user_and_photos(db, user["id"])
    response.delete_cookie("rc_session")
    return {"ok": True}

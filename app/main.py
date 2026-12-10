from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import CLUB_NAME, STATIC_DIR
from app.db import init_db
from app.routers import (
    admin,
    auth_invites,
    fleet,
    flights,
    media_export,
    pages,
    training,
)

app = FastAPI(title=f"{CLUB_NAME} RC Logger")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.on_event("startup")
def on_startup():
    init_db()


# Register API routers before pages.router so /{code} never shadows API routes.
app.include_router(auth_invites.router)
app.include_router(admin.router)
app.include_router(flights.router)
app.include_router(fleet.router)
app.include_router(media_export.router)
app.include_router(training.router)
app.include_router(pages.router)

import os
import re
from pathlib import Path

APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8095").rstrip("/")
CLUB_NAME = os.getenv("CLUB_NAME", "RC Flying Club")
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
PHOTOS_DIR = DATA_DIR / "photos"
DB_PATH = DATA_DIR / "rc_logger.db"

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PHOTOS_DIR.mkdir(parents=True, exist_ok=True)

CODE_RE = re.compile(r"^[BMT]\d{2,3}$", re.IGNORECASE)
MAX_IMPORT_BYTES = 5 * 1024 * 1024

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

DEFAULT_CLUB_SITE_NAME = os.getenv("DEFAULT_CLUB_SITE_NAME", "").strip()
DEFAULT_CLUB_SITE_LAT = os.getenv("DEFAULT_CLUB_SITE_LAT", "").strip()
DEFAULT_CLUB_SITE_LON = os.getenv("DEFAULT_CLUB_SITE_LON", "").strip()
try:
    DEFAULT_CLUB_SITE_RADIUS_M = int(os.getenv("DEFAULT_CLUB_SITE_RADIUS_M", "400") or 400)
except ValueError:
    DEFAULT_CLUB_SITE_RADIUS_M = 400

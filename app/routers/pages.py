import io
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageDraw

from app.config import APP_BASE_URL, CLUB_NAME, CODE_RE, STATIC_DIR, TEMPLATES_DIR

router = APIRouter()
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@router.get("/about", response_class=HTMLResponse)
@router.get("/privacy", response_class=HTMLResponse)
def about_and_privacy_page():
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>About &amp; Privacy — {CLUB_NAME} RC Logger</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">
</head><body><main class="container">
<h1>{CLUB_NAME} RC Logger</h1>
<p>Self-hosted Progressive Web App for the {CLUB_NAME} community to track RC models, batteries, transmitters, flight logs, maintenance intervals, and flying site weather snapshots.</p>

<h2>Open-Source &amp; Data Credits</h2>
<ul>
<li><strong>Frontend:</strong> <a href="https://alpinejs.dev/" target="_blank" rel="noopener">Alpine.js</a>, <a href="https://picocss.com/" target="_blank" rel="noopener">Pico CSS</a>, and <a href="https://github.com/cozmo/jsQR" target="_blank" rel="noopener">jsQR</a>.</li>
<li><strong>Backend &amp; PDFs:</strong> <a href="https://fastapi.tiangolo.com/" target="_blank" rel="noopener">FastAPI</a>, <a href="https://www.sqlite.org/" target="_blank" rel="noopener">SQLite</a>, <a href="https://www.reportlab.com/" target="_blank" rel="noopener">ReportLab</a>, and <a href="https://segno.readthedocs.io/" target="_blank" rel="noopener">Segno</a>.</li>
<li><strong>Weather Snapshots:</strong> <a href="https://open-meteo.com/" target="_blank" rel="noopener">Open-Meteo</a> (optional best-effort wind &amp; temperature lookup for saved flying sites).</li>
</ul>

<h2>Privacy Notice (UK GDPR)</h2>
<p><strong>Data Controller &amp; Contact:</strong> Operated at <code>{APP_BASE_URL}</code>. Logged-in members can submit privacy queries, data requests, or complaints via the in-app <strong>Privacy, Support &amp; Feedback</strong> form under <strong>Logs &amp; Account &rarr; Export &amp; Privacy</strong>. Unauthenticated visitors should speak to a <strong>Club App Administrator / Committee Member</strong> at the flying field. Requests are acknowledged within 30 days. You also have the right to lodge a complaint with the UK Information Commissioner's Office (ICO) at <a href="https://ico.org.uk" target="_blank" rel="noopener">https://ico.org.uk</a>.</p>
<h3>Minimum Data Collected</h3>
<ul>
<li><strong>Display Name / Callsign &amp; Session Cookie:</strong> Identifies your hangar and shared club logs without storing email addresses or passwords.</li>
<li><strong>Equipment &amp; Flight Logs:</strong> Models, batteries, transmitters, maintenance records, and flying site names. GPS distance checks run locally on your phone; raw GPS coordinates are not uploaded during flight logging.</li>
<li><strong>Equipment Photos:</strong> Resized on your device before upload, stripping camera EXIF/GPS metadata.</li>
</ul>
<h3>Retention &amp; Your Rights</h3>
<p>Accounts inactive for more than 24 months are deleted during annual housekeeping. Signed-in members can export all their data (CSV/JSON), restore a previous JSON export, or permanently erase their account, logs, and photos at any time from the <strong>Logs &amp; Account</strong> tab.</p>
<h3>Cookies &amp; Local Storage (UK PECR)</h3>
<p>This app uses only strictly necessary browser storage: the <code>rc_session</code> HttpOnly cookie to keep your device signed in, browser local storage for user preferences and offline queuing, and offline PWA caching (<code>sw.js</code>). No advertising, analytics, or tracking cookies are used.</p>
<p><small>Note: Where PicoCSS is loaded from the jsDelivr CDN, that request processes your device's IP address to deliver the stylesheet.</small></p>
<p><a href="/" role="button">← Back to Logger</a></p>
</main></body></html>"""


@router.get("/icon-{size}.png")
@router.get("/icon-maskable-{size}.png")
def app_icon(request: Request, size: int):
    if size not in (192, 512):
        raise HTTPException(status_code=404, detail="Invalid icon size")
    maskable = "maskable" in request.url.path
    logo_file = STATIC_DIR / "logo.png"
    if logo_file.is_file():
        src = Image.open(logo_file).convert("RGBA")
        if maskable:
            corner = src.getpixel((0, 0))
            bg = corner if corner[3] > 200 else (15, 23, 42, 255)
            img = Image.new("RGBA", (size, size), bg)
            inner = int(size * 0.76)
            resized = src.resize((inner, inner), Image.Resampling.LANCZOS)
            offset = (size - inner) // 2
            img.paste(resized, (offset, offset), resized)
        else:
            img = src.resize((size, size), Image.Resampling.LANCZOS)
    else:
        img = Image.new("RGBA", (size, size), (2, 132, 199, 255))
        draw = ImageDraw.Draw(img)
        s = 0.78 if maskable else 1.0
        pad = (1.0 - s) * 0.5
        pts = [(0.50, 0.18), (0.82, 0.74), (0.50, 0.60), (0.18, 0.74)]
        draw.polygon([(size * (pad + x * s), size * (pad + y * s)) for x, y in pts], fill=(255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@router.get("/manifest.json")
def manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@router.head("/")
@router.get("/", response_class=HTMLResponse)
@router.get("/join/{token}", response_class=HTMLResponse)
@router.get("/pair/{token}", response_class=HTMLResponse)
def render_app(request: Request, token: Optional[str] = None):
    return templates.TemplateResponse(request, "base.html", {"club_name": CLUB_NAME})


@router.get("/bmfa_a_guide.html", response_class=HTMLResponse)
@router.get("/training/guide", response_class=HTMLResponse)
def bmfa_a_guide_page(request: Request):
    return templates.TemplateResponse(request, "bmfa_a_guide.html", {"club_name": CLUB_NAME})


@router.get("/{code}", response_class=HTMLResponse)
def render_qr_deeplink(request: Request, code: str):
    if not CODE_RE.match(code):
        raise HTTPException(status_code=404, detail="Not found")
    return templates.TemplateResponse(request, "base.html", {"club_name": CLUB_NAME})

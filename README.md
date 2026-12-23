# RC Flight & Battery Logger

A self-hosted Progressive Web App (PWA) for logging radio-controlled model flights, battery charge/storage cycles, internal resistance, post-flight telemetry, and airframe maintenance via QR codes.

Built with **FastAPI**, **SQLite (WAL mode)**, and **Alpine.js** inside a single lightweight Docker container.

## Screenshots

| Scan & Log Workbench | Landing Telemetry & OCV |
| :---: | :---: |
| ![Scan & Log Workbench](docs/screenshots/scan-log.png) | ![Landing Telemetry & OCV](docs/screenshots/telemetry-ocv.png) |

| Fleet & Maintenance | Bench Insights & Logs |
| :---: | :---: |
| ![Fleet & Maintenance](docs/screenshots/fleet-status.png) | ![Bench Insights & Logs](docs/screenshots/bench-insights.png) |

## Key Features

- **Pits-First Scan & Log Workbench & QR Scanner Lifecycle:** Scan any QR sticker (`B01` battery, `M01` model, `T01` transmitter; `900–999` reserved for club assets) with your phone's camera or the in-app viewfinder, or pick assets manually. Multiple scans combine in a live tray for paired flight logging or multi-pack batch charging. The camera stream (`this.videoStream`) stops automatically when leaving the Scan tab, backgrounding the app (`visibilitychange`), or closing the page (`pagehide`), with guards against stale async `getUserMedia` resolutions.
- **Mode-Scoped Fault Handling & Pre-Flight Airworthiness Guards:** Fault banners scope strictly to the active workbench mode (**Flight**, **Battery**, **Service**, or **Fault**). Faulted batteries are skipped during automatic flight-battery selection; **Charger / Storage Log** shows an explicit target asset pill and blocks charging faulted packs until repaired; clearing faults on club assets enforces the same staff check (`!is_club_asset || isStaffRole()`) across Fleet and Scan & Log. Also flags overdue maintenance rules, Rx sortie limits, and cell-count/chemistry mismatches.
- **Chemistry-Aware Voltage & Capacity Estimation:** Supports **LiPo**, **LiHV**, **LiFe**, **Li-Ion**, and **NiMH** packs with resting Open-Circuit Voltage (OCV) curves to estimate post-flight mAh used and remaining % automatically, plus charger mAh replaced and cell IR (mΩ) tracking.
- **Live Field Weather & Local Geofencing:** Fetches current wind, gust, and temperature conditions at your selected flying site and detects registered sites locally on-device without uploading raw GPS tracks.
- **Pilot Logbook & Bench Insights:** Tracks 30-day and 90-day flight currency, hours by model type, searchable/filterable activity history with UK 24-hour timestamps and colour-coded event badges, inline SVG trend sparklines for cell IR and usable capacity %, and 80% safe flight timer recommendations.
- **Fleet & Maintenance Management:** Multi-term spec search (`3s`, `2200`, `rx`, `elrs`) and status filters across batteries, models, transmitters (with photo upload/preview and service rules), and flying sites. Section headers surface fault and due-maintenance count badges, cards use accurate singular/plural labels, and the green `READY` button is hidden while a battery has an active fault.
- **BMFA 'A' Certificate Training & Local AI Briefings:** Privacy-by-default trainee opt-in, dual-flight logging, instructor sign-offs across the 12 BMFA Fixed-Wing 'A' milestones (`A(a)`–`A(l)`), built-in study guide (`/bmfa_a_guide.html`), and optional local Ollama pre-flight briefings.
- **Admin & Safety Officer Dashboard:** Summaries-first layout starting with a merged **Club Assets & Fleet** card (strictly `is_club_asset = 1 AND archived = 0`, active faults shown first with inline **Mark Repaired**, healthy assets behind a toggle), followed by **Anonymised Club & Safety Officer Insights** (club-only trainer stats, flying site utilisation, and a quiet club-wide active-fault line separate from historical fault trends), **Support & Privacy Requests**, **Member Invites** (with `24h`/`7d`/`30d`/`Never` expiry presets and in-app browser onboarding guards), and a collapsible, searchable **Club Members** accordion.
- **Passwordless Multi-Device Auth & Data Portability:** One-time invite links with pre-check status and reissue/cancel controls, tap-to-confirm 5-minute device pairing links, A4 15 mm QR sticker sheet PDF generator, CSV/JSON export, UUID-remapped JSON backup restore, and full account/photo erasure.
- **Offline-First PWA Reliability:** Self-hosted PicoCSS (`pico.min.css`) and Alpine.js (`alpine.min.js`) remove third-party CDN dependencies at the flying field. The Service Worker (`app/static/sw.js`) provides offline navigation and query-string fallbacks with `?v=` cache-busting, while `localStorage` queues offline flight/charge logs and caches the Training tab for field-line viewing.

## Quick Start (Docker Compose)

1. **Clone the repository and configure environment variables:**

```bash
git clone https://github.com/oilytin/RC-logger.git
cd RC-logger
cp .env.example .env
```

Edit `.env` to set your public HTTPS URL and club name:

```env
APP_BASE_URL="https://rc-logger.example.com"
CLUB_NAME="RC Flying Club"
DATA_DIR="/data"
```

2. **Build and start the container:**

```bash
docker compose up -d --build
```

3. **Retrieve your initial admin setup link:**

When starting with an empty database, the container prints a one-time bootstrap invite link to stdout:

```bash
docker compose logs rc-logger
```

Open that URL on your phone or browser to create the first admin account, then install the PWA to your home screen.

## Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `APP_BASE_URL` | `http://localhost:8095` | Public URL embedded in printed QR stickers and secure session cookies |
| `CLUB_NAME` | `RC Flying Club` | Club name displayed in the app header, PWA manifest, and notifications |
| `DATA_DIR` | `/data` | Container path for the SQLite database (`rc_logger.db`) and uploaded photos |

## Project Structure

```text
rc-logger/
├── docker-compose.yml       # Container definition and /data volume mount
├── Dockerfile               # Python 3.12-slim image build
├── requirements.txt         # FastAPI, Uvicorn, Pydantic, Segno, ReportLab, Pillow
├── .env.example             # Sample environment configuration
├── LICENSE                  # MIT License
├── README.md                # Setup and operations guide
├── CONTRIBUTING.md          # Contribution & local development guidelines
├── data/                    # Persistent runtime data (Git-ignored)
│   ├── rc_logger.db         # SQLite database (WAL mode)
│   └── photos/              # EXIF-stripped equipment photos
└── app/
    ├── main.py              # FastAPI app bootstrap, static mount, router registration
    ├── config.py            # Environment settings and data/static/template paths
    ├── db.py                # SQLite WAL connection helper and idempotent migrations
    ├── auth.py              # HttpOnly session cookies and member/instructor/admin guards
    ├── schemas.py           # Pydantic v2 API and JSON backup restoration schemas
    ├── routers/             # Modular FastAPI route handlers
    │   ├── auth_invites.py  # Join status/redemption, pairing, sessions, invites
    │   ├── admin.py         # Member management, support queue, JSON backup import
    │   ├── flights.py       # App state, analytics, club assets/insights, flight/charge logs
    │   ├── fleet.py         # Fleet CRUD, reserved 900–999 club codes, maintenance, QR PDFs
    │   ├── training.py      # BMFA 'A' opt-in, milestones, sign-offs, briefing triggers
    │   ├── media_export.py  # Photo upload/serving, CSV/JSON export, account erasure
    │   └── pages.py         # PWA shell, /about privacy notice, QR short-code deep links
    ├── services/            # Weather lookup, JSON backup/erasure, Ollama AI briefings
    ├── templates/
    │   ├── base.html          # App shell, in-app browser guards, notifications, navigation
    │   ├── _scan.html         # Scan & Log Workbench, mode-scoped fault banner, telemetry
    │   ├── _fleet.html        # Batteries, Models, Transmitters, Sites & inline maintenance
    │   ├── _training.html     # Trainee progress, offline fallback, instructor workbench
    │   ├── _account.html      # Activity log, Account settings/stickers, Privacy & exports
    │   ├── _admin.html        # Club Assets & Fleet, Safety Insights, Invites & Members
    │   └── bmfa_a_guide.html  # Built-in BMFA Fixed-Wing 'A' Certificate syllabus guide
    └── static/
        ├── app.js           # Alpine.js state machine, QR scanner, offline queue, OCV curves
        ├── training.js      # Training mixin and localStorage offline training cache
        ├── theme.css        # High-contrast field-readable mobile styling
        ├── pico.min.css     # Self-hosted PicoCSS v2 stylesheet
        ├── alpine.min.js    # Self-hosted Alpine.js v3 bundle
        ├── jsQR.js          # Local QR decoder fallback
        ├── sw.js            # Service Worker cache, offline fallbacks & notifications
        ├── manifest.json    # PWA install manifest
        └── logo.png         # Optional custom club/app icon (auto-generates /icon-*.png)
```

## Custom Club Logo & PWA Icons

To use your own club badge for the installed home-screen PWA icon and top header, replace `app/static/logo.png` and rebuild (`docker compose up -d --build`). If `logo.png` is absent, a built-in default icon is generated automatically.

- **Format & Size:** Square (`1:1`) PNG, **512 × 512 px** minimum (larger square PNGs are downscaled cleanly via Lanczos resampling; non-square images will be stretched).
- **Android Maskable Icons:** `/icon-maskable-512.png` automatically scales `logo.png` to **76%** inside a centred safe zone so adaptive icon masks do not crop edges.
- **Background Fill:** If `logo.png` has a solid background, the outer maskable border matches the top-left pixel `(0, 0)` colour; if transparent, it defaults to `#0f172a` (dark slate).

## Updating Static Assets & Cache-Busting

Whenever you modify `app/static/app.js`, `app/static/training.js`, `app/static/theme.css`, or any Jinja template under `app/templates/`, bump the matching `?v=` query strings and `CACHE_NAME` in both `app/templates/base.html` and `app/static/sw.js` so installed iOS and Android PWAs bypass HTTP disk cache and fetch fresh assets, then rebuild:

```bash
docker compose up -d --build
```

## Safe SQLite & Photo Backup

Because SQLite runs in WAL mode, always use SQLite's online backup API rather than `cp` while the container is running. If the `sqlite3` CLI is installed on the host (on Debian/Ubuntu: `sudo apt install sqlite3`):

```bash
mkdir -p backups
sqlite3 data/rc_logger.db ".backup 'backups/rc_logger_$(date +%F).db'"
tar -czf "backups/photos_$(date +%F).tar.gz" -C data photos
```

Or use Python's built-in `sqlite3` module with no extra packages required:

```bash
mkdir -p backups
python3 -c "import sqlite3, datetime; s=sqlite3.connect('data/rc_logger.db'); d=sqlite3.connect(f'backups/rc_logger_{datetime.date.today()}.db'); s.backup(d); d.close(); s.close()"
tar -czf "backups/photos_$(date +%F).tar.gz" -C data photos
```

## License

Released under the [MIT License](LICENSE).

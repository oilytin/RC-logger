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

- **Pits-First Scan & Log Workbench:** Scan any QR sticker (`B01` battery, `M01` model, `T01` transmitter) with your phone's lock-screen camera or the in-app viewfinder, or pick assets manually. Multiple scans combine in a live tray for paired flight logging or multi-pack batch charging.
- **Chemistry-Aware Voltage & Capacity Estimation:** Supports **LiPo**, **LiHV**, **LiFe**, **Li-Ion**, and **NiMH** packs with resting Open-Circuit Voltage (OCV) curves to estimate post-flight mAh used and remaining % automatically, plus charger mAh replaced and cell IR (mΩ) tracking.
- **Pre-Flight Airworthiness & State Guards:** Flags active asset faults, overdue maintenance rules, overdue Receiver (Rx) sortie limits, and cell-count/chemistry mismatches before takeoff with one-tap flight-line overrides.
- **Live Field Weather & Local Geofencing:** Fetches current wind, gust, and temperature conditions at your selected flying site and detects registered sites locally on-device without uploading raw GPS tracks.
- **Pilot Logbook & Bench Insights:** Tracks 30-day and 90-day flight currency, hours by model type, searchable/filterable activity history, inline SVG trend sparklines for cell IR and usable capacity %, and 80% safe flight timer recommendations.
- **Fleet & Maintenance Management:** Multi-term spec search (`3s`, `2200`, `rx`, `elrs`) and status filters across batteries, models, transmitters, and flying sites, paired with flight-hour and calendar maintenance rules.
- **Passwordless Multi-Device Auth & Admin Controls:** One-time invite links with revocation/reissue, 5-minute device pairing links, A4 15 mm QR sticker sheet PDF generator, anonymised club safety insights, CSV/JSON export, UUID-remapped JSON backup restore, in-app support/privacy request form, and full account/photo erasure.
- **Offline Field Queue:** Queues flight and charge logs in `localStorage` when offline at remote flying fields and syncs automatically once connectivity returns.

## Quick Start (Docker Compose)

1. **Clone the repository and configure environment variables:**

```bash
git clone https://github.com/<your-username>/rc-logger.git
cd rc-logger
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
    ├── main.py              # FastAPI routes, SQLite migrations, analytics, PDF/CSV export
    ├── templates/
    │   ├── base.html        # App shell, top bar, notifications, 5-tab navigation
    │   ├── _scan.html       # Scan & Log Workbench, airworthiness banner, telemetry card
    │   ├── _fleet.html      # Batteries, Models, Transmitters & Flying Sites CRUD
    │   ├── _maint.html      # Flight/date maintenance rules & fault/service logs
    │   ├── _account.html    # Logbook summary, SVG sparklines, history, pairing, export
    │   └── _admin.html      # Member invites, user management, support queue, safety insights
    └── static/
        ├── app.js           # Alpine.js state machine, QR scanner, offline queue, OCV curves
        ├── theme.css        # High-contrast field-readable mobile styling
        ├── sw.js            # Service Worker cache & Android notifications
        ├── manifest.json    # PWA install manifest
        └── logo.png         # Optional custom club/app icon (auto-generates /icon-*.png)
```

## Custom Club Logo & PWA Icons

To use your own club badge for the installed home-screen PWA icon and top header, replace `app/static/logo.png` and rebuild (`docker compose up -d --build`). If `logo.png` is absent, a built-in default icon is generated automatically.

- **Format & Size:** Square (`1:1`) PNG, **512 × 512 px** minimum (larger square PNGs are downscaled cleanly via Lanczos resampling; non-square images will be stretched).
- **Android Maskable Icons:** `/icon-maskable-512.png` automatically scales `logo.png` to **76%** inside a centered safe zone so adaptive icon masks do not crop edges.
- **Background Fill:** If `logo.png` has a solid background, the outer maskable border matches the top-left pixel `(0, 0)` color; if transparent, it defaults to `#0f172a` (dark slate).

## Safe SQLite & Photo Backup

Because SQLite runs in WAL mode, always use `.backup` rather than `cp` while the container is running:

```bash
mkdir -p backups
sqlite3 data/rc_logger.db ".backup 'backups/rc_logger_$(date +%F).db'"
tar -czf "backups/photos_$(date +%F).tar.gz" -C data photos
```

## License

Released under the [MIT License](LICENSE).

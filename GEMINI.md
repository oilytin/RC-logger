# Project Context & Engineering Rules — RC Flight & Battery Logger

## Overview & Deployment
- **Purpose:** Self-hosted Progressive Web App (PWA) for RC flying clubs and individual pilots to track models, propulsion/receiver/transmitter batteries, transmitters, flight logs, post-flight & charger telemetry, maintenance schedules, and club membership.
- **Deployment:** Runs in Docker Compose (`rc-logger` service) behind a reverse proxy configured via `APP_BASE_URL` and `CLUB_NAME` in `.env`.
- **Persistent Data:** `./data` is bind-mounted to `/data` inside the container, holding `/data/rc_logger.db` (SQLite in WAL mode) and `/data/photos/` (EXIF-stripped JPEGs).

## Tech Stack
- **Backend:** Python 3.12, FastAPI (`app/main.py`), SQLite (`sqlite3` with `PRAGMA foreign_keys = ON` and `WAL` mode), Pydantic v2, `segno` (QR generation), `reportlab` (A4 15 mm QR sticker PDFs), `Pillow` (PWA icon generation).
- **Frontend:** Server-rendered Jinja2 templates (`app/templates/`), Pico.css v2, Alpine.js v3.17 (`app/static/app.js`), custom CSS (`app/static/theme.css`), and Service Worker (`app/static/sw.js`). No Node/npm build step.

## Core Architecture & Design Decisions
1. **Pits-First "Scan & Log Workbench" (`tab === 'scan'`):**
   - Both direct PWA launches and QR sticker deep links (`/B01`, `/M01`, `/T01`) open the unified **Scan & Log** tab (`_scan.html`), alongside **Fleet** (`_fleet.html`), **Maint** (`_maint.html`), **Logs** (`_account.html`), and **Admin** (`_admin.html` for admins).
   - Scanned or manually selected items accumulate as removable chips in `tray[]` and adapt automatically:
     - **Flight Mode:** Displays pre-flight airworthiness checks (active faults, overdue maintenance, Rx sortie limits), live field weather, geofenced flying site detection, stepper duration, compatible model quick-pills, and auto-paired transmitter/batteries.
     - **Mixed Power Sources:** Supports `Electric` (1 or 2 packs filtered by `min_cells`/`max_cells`), `Glow`, `Petrol`, `Turbine`, and `Glider` airframes with configured `rx_battery_id` packs.
     - **Rx & Tx Battery Roles (`pack_role` in `'flight' | 'rx' | 'tx'`):** Flight packs transition out of `READY` after 1 flight; Rx/Tx packs remain `READY` across sorties while incrementing `flights_since_charge` until `max_flights_per_charge` (default `4`), firing on-screen and system notifications.
     - **2+ Batteries (no model in tray):** Switches to **Batch Action** mode for parallel **LOG CHARGE** or **LOG STORAGE**.
2. **Chemistry-Aware Telemetry, Analytics & Sparklines:**
   - Resting Open-Circuit Voltage (OCV) curves for **LiPo**, **LiHV**, **LiFe**, **Li-Ion**, and **NiMH** auto-estimate mAh used and remaining % from landing voltage, alongside charger mAh replaced and cell IR ($\text{m}\Omega$).
   - `/api/analytics` powers the Pilot Logbook Summary (`30d`/`90d`), Bench Insights SVG sparklines (cell IR and usable capacity %), 80% safe flight timer recommendations, and anonymised club safety officer metrics.
3. **Overridable Wrong-State & Airworthiness Guards:**
   - Never hard-block logging at the flight line. Surface actionable override banners for wrong battery state, cell-count mismatches, or overdue Rx packs.
4. **Passwordless Auth, Admin Management & Privacy Controls:**
   - Accounts use display names + HttpOnly `rc_session` cookies (`user_sessions` table), created via single-use `/join/{token}` invites and linked across devices via 5-minute `/pair/{token}` links.
   - **Backup Restoration Security (`restore_backup_for_user`):** Capped at 5 MB, validated with strict Pydantic schemas (`extra="ignore"`), forces `owner_id = target_user_id` and `is_club_asset = 0`, clears `photo_path`, and remaps all entity UUIDs in memory while auto-shifting colliding `Bxx`/`Mxx`/`Txx` short codes.

## Mandatory Guardrails for Future Edits
- **Never delete or reset `/data/rc_logger.db`.** All schema changes must be idempotent `add_col(db, table, col_def)` migrations inside `init_db()`.
- **Bump Service Worker cache version:** Whenever modifying `app/static/app.js`, `app/static/theme.css`, or any file in `app/templates/`, increment `CACHE_NAME` in `app/static/sw.js` (currently `rc-logger-v25`) so mobile PWAs fetch fresh assets.
- **QR Short-Code Format:** Keep QR URLs uppercase alphanumeric (`HTTPS://YOUR-DOMAIN/B01`) matching `^[BMT]\d{2,3}$` for compact 15 mm labels.
- **Rebuild Command:** Apply changes with `docker compose up -d --build` and verify clean startup via `docker compose logs --tail=30`.

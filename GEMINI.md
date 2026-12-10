# Project Context & Engineering Rules — RC Flight & Battery Logger

## Overview & Deployment
- **Purpose:** Self-hosted Progressive Web App (PWA) for RC flying clubs and individual pilots to track models, propulsion/receiver/transmitter batteries, transmitters, flight logs, post-flight & charger telemetry, maintenance schedules, and club membership.
- **Deployment:** Runs in Docker Compose (`rc-logger` service) behind a reverse proxy configured via `APP_BASE_URL` and `CLUB_NAME` in `.env`.
- **Persistent Data:** `./data` is bind-mounted to `/data` inside the container, holding `/data/rc_logger.db` (SQLite in WAL mode) and `/data/photos/` (EXIF-stripped JPEGs).

## Tech Stack
- **Backend:** Python 3.12, FastAPI (`app/main.py` + modular routers/services), SQLite (`sqlite3` with `PRAGMA foreign_keys = ON` and `WAL` mode), Pydantic v2, `segno` (QR generation), `reportlab` (A4 15 mm QR sticker PDFs), `Pillow` (PWA icon generation).
- **Frontend:** Server-rendered Jinja2 templates (`app/templates/`), Pico.css v2, Alpine.js v3.17 (`app/static/app.js`, `app/static/training.js`), custom CSS (`app/static/theme.css`), and Service Worker (`app/static/sw.js`). No Node/npm build step.

## Module Map
- `app/main.py`: FastAPI app creation, `/static` mount, startup `init_db()` hook, and router registration (`pages.router` included last so `/{code}` never shadows API routes).
- `app/config.py`: Environment settings (`APP_BASE_URL`, `CLUB_NAME`, `OLLAMA_URL`, `OLLAMA_MODEL`, `DEFAULT_CLUB_SITE_*`), data/photo/DB/static/template paths, `CODE_RE`, and `MAX_IMPORT_BYTES`.
- `app/db.py`: SQLite connection context manager (`get_db`), idempotent `add_col` migrations (including `archived`, `archived_at`, `retire_reason` on `models`/`batteries`/`transmitters` and `archived` on `locations`), `init_db` (including `training_sessions` and optional default club site seeding), `now_iso`, and `hash_token`.
- `app/auth.py`: Cookie/session helpers (`set_session_cookie`, `get_current_user`) and role guards (`require_admin`, `require_instructor`).
- `app/schemas.py`: All Pydantic v2 request payloads (including `instructor` roles, dual-flight log fields, `final_soc_pct` landing capacity %, fleet retirement, flying site updates, `ClearLogsPayload`, and BMFA training payloads) and strict JSON backup restoration schemas.
- `app/services/weather.py`: Open-Meteo weather lookup and caching (`fetch_site_weather`, `_deg_to_compass`).
- `app/services/backup.py`: Short-code allocation, safe JSON backup restoration (`restore_backup_for_user`), and account/photo erasure (`erase_user_and_photos`).
- `app/services/ai_briefing.py`: Local Ollama background briefing generator (`generate_trainee_briefing`) producing UK-English pre-flight summaries with silent network/timeout error handling.
- `app/routers/auth_invites.py`: Invite redemption, device pairing, session revocation, admin invite management, and atomic personal log reset (`/api/join/*`, `/api/pair*`, `/api/sessions/*`, `/api/invites*`, `POST /api/account/clear-logs`).
- `app/routers/admin.py`: Admin user management (`member`/`instructor`/`admin`), support tickets, and JSON backup import endpoints (`/api/admin/*`, `/api/support*`, `/api/import/json`).
- `app/routers/flights.py`: Weather preview, role-gated app state, pilot/club analytics (with archive metadata), solo & dual flight/charge logging (including `final_soc_pct` capacity % and automatic mAh estimation), and telemetry updates (`/api/weather`, `/api/state`, `/api/analytics`, `/api/log`, `/api/logs/*`).
- `app/routers/fleet.py`: Models, batteries, transmitters, flying sites, maintenance rules/logs, role-gated club fault clearing, log-aware fleet/site archive & restore, flying site editing, and QR sticker sheet PDF generation (`/api/assets/*`, `DELETE /api/fleet/{asset_type}/{asset_id}`, `POST /api/fleet/{asset_type}/{asset_id}/restore`, `PUT /api/locations/{loc_id}`, `DELETE /api/locations/{loc_id}`, `POST /api/locations/{loc_id}/restore`, `/api/maintenance/*`, `/api/stickers.pdf`, plus `compute_due_rules` and `_parse_id_list`).
- `app/routers/media_export.py`: Photo upload/serving, CSV/JSON exports, and self-service account deletion (`/api/upload-photo`, `/photos/*`, `/api/export/*`, `/api/account`).
- `app/routers/training.py`: Canonical 12-item BMFA Fixed-Wing 'A' Certificate milestones (`BMFA_A_MILESTONES`), privacy-by-default opt-in, trainee progress, instructor session sign-offs with automatic dual-flight linking, and Ollama briefing triggers (`/api/training/*`).
- `app/routers/pages.py`: Static/PWA routes, HTML pages, and QR short-code deep links (`/about`, `/privacy`, `/icon-*.png`, `/manifest.json`, `/sw.js`, `/`, `/join/{token}`, `/pair/{token}`, `/{code}`).

## Core Architecture & Design Decisions
1. **Pits-First "Scan & Log Workbench" (`tab === 'scan'`):**
   - Both direct PWA launches and QR sticker deep links (`/B01`, `/M01`, `/T01`) open the unified **Scan & Log** tab (`_scan.html`), alongside **Fleet** (`_fleet.html`), **Maint** (`_maint.html`), **Training** (`_training.html`), **Logs** (`_account.html`), and **Admin** (`_admin.html` for admins).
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
5. **BMFA Fixed-Wing 'A' Training, Dual Flights, Role-Gated Club Hardware & Local Ollama Briefings:**
   - **Privacy-by-Default Opt-In:** Members opt in via `users.in_training` (`POST /api/training/opt-in`) before appearing in instructor trainee lists, dual-flight selectors, or training sign-offs.
   - **Dual Flights & Sign-Offs:** `instructor` and `admin` accounts can log dual flights (`is_dual = 1`, `instructor_id`, `trainee_id`, `trainee_label`) in Scan & Log; trainees see attributed dual flights in their own logbook and recent logs. Recording a sign-off (`POST /api/training/sessions`) automatically links today's unlinked dual flights and queues `generate_trainee_briefing` via local Ollama (`OLLAMA_URL` / `OLLAMA_MODEL`).
   - **Role-Gated Club Assets:** `is_club_asset = 1` models, batteries, and transmitters (plus clearing faults on club assets) are visible and accessible only to `instructor` and `admin` roles; club flying locations remain visible to all members.

## Mandatory Guardrails for Future Edits
- **Never delete or reset `/data/rc_logger.db`.** All schema changes must be idempotent `add_col(db, table, col_def)` migrations inside `init_db()`.
- **Bump Service Worker cache version:** Whenever modifying `app/static/app.js`, `app/static/training.js`, `app/static/theme.css`, or any file in `app/templates/`, increment `CACHE_NAME` in `app/static/sw.js` (currently `rc-logger-v32`) so mobile PWAs fetch fresh assets.
- **QR Short-Code Format:** Keep QR URLs uppercase alphanumeric (`HTTPS://YOUR-DOMAIN/B01`) matching `^[BMT]\d{2,3}$` for compact 15 mm labels.
- **Rebuild Command:** Apply changes with `docker compose up -d --build` and verify clean startup via `docker compose logs --tail=30`.

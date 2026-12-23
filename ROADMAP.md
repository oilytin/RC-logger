# Roadmap & Planning — Invites, Display Names & In-App Browser Onboarding

> **Status:** Planning / Options Recorded  
> **Scope:** Passwordless invite lifecycle, member display name (`display_name`) behaviour, and onboarding resilience for links shared via Facebook Messenger and other in-app browsers.  
> **Note:** Placed at repository root rather than `docs/` so internal planning notes are not published to the Jekyll GitHub Pages user guide (`docs/_config.yml`).

---

## Context & Affected Files

| Area | Files |
| :--- | :--- |
| Auth & Invite API | `app/routers/auth_invites.py`, `app/routers/admin.py`, `app/auth.py` |
| Schema & Migrations | `app/db.py`, `app/schemas.py` |
| Onboarding & Admin UI | `app/templates/base.html`, `app/templates/_admin.html`, `app/templates/_account.html` |
| Frontend Logic & PWA Cache | `app/static/app.js`, `app/static/sw.js` |

### Engineering Guardrails for Future Implementation
- Never delete or reset `/data/rc_logger.db`; any schema additions (such as `invites.expires_at`) must use idempotent `add_col(db, table, col_def)` calls inside `init_db()` in `app/db.py`.
- Any change to `app/static/app.js`, `app/static/theme.css`, or `app/templates/*.html` must bump `CACHE_NAME` in `app/static/sw.js` (currently `rc-logger-v37`).
- Rebuild and verify with `docker compose up -d --build` and `docker compose logs --tail=30`.

---

## Track 1 — Admin Invite Link Validity & Lifecycle

### Current Behaviour
- **No time-based expiry:** The `invites` table (`app/db.py`) has no `expires_at` column. `POST /api/join/{token}` (`app/routers/auth_invites.py`) checks only `token_hash = ? AND used_at IS NULL`.
- **Applies to all `/join/{token}` link types:**
  1. Admin-created member / instructor / admin invites (`POST /api/invites`)
  2. Admin recovery / login links for existing members (`POST /api/admin/users/{target_id}/reissue-link` in `app/routers/admin.py`)
  3. Initial admin bootstrap link printed to stdout when `admin_count == 0` (`app/db.py`)
- **Invalidation triggers:** A `/join/{token}` link stops working only when:
  - Redeemed once (`used_at` set),
  - Reissued by an admin (`POST /api/invites/{token_hash}/reissue`, which replaces `token_hash` and `created_at`), or
  - Cancelled/deleted by an admin (`DELETE /api/invites/{token_hash}`).
- **Comparison with device pairing:** Self-service pairing links at `/pair/{token}` (`POST /api/pair-device`) expire after **5 minutes** (`device_pairs.expires_at`).

### Design Options

| Option | Description | Pros | Cons / Notes |
| :--- | :--- | :--- | :--- |
| **1A — Keep Indefinite (Status Quo)** | Invite links stay valid until used, reissued, or cancelled. | Zero friction when club members take days/weeks to join after receiving a link. | Forgotten/forwarded links remain live indefinitely unless manually cancelled. |
| **1B — Fixed Default TTL** | Add `invites.expires_at` via `add_col()`. Default e.g. **7 days** for new member invites and **24 hours** for account recovery links (`user_id IS NOT NULL`). Leave existing legacy rows (`expires_at IS NULL`) valid. | Limits exposure window automatically with minimal UI complexity. | Admins must click **Resend / New Link** if a member waits longer than the TTL. |
| **1C — Admin-Selectable Expiry Preset** | Add an expiry dropdown (`24h`, `7d`, `30d`, `Never`) in `_admin.html`, persist `expires_at`, show remaining validity in Pending Invites, and hide/filter expired invites (or show an Expired badge with 1-tap Reissue). | Full club flexibility (short TTL for recovery/admin invites, longer for new joiners). | Slightly more UI and backend validation (`InvitePayload.expires_hours`). |

---

## Track 2 — User Display Name (`display_name`) Logic & UX

### Current Behaviour
- **Admin `label` is internal only:** The optional note entered when creating an invite (`_admin.html`) is displayed only in the Pending Invites list and is **not** pre-filled into or saved as the new user's `display_name`.
- **New member invites (`invites.user_id` is `NULL`):**
  - `/join/{token}` renders a text input (`maxlength="50"`, `app/templates/base.html`).
  - `POST /api/join/{token}` (`app/routers/auth_invites.py`) trims whitespace (`payload.display_name.strip()`) and enforces **1–50 characters** (`HTTP 400: "Enter a display name (1-50 chars)"`).
  - **No uniqueness constraint:** Duplicate display names are permitted; accounts are keyed by generated `usr_<12-hex>` IDs (`app/db.py`).
  - **No character/format restriction** beyond length after stripping.
  - **Immutable after creation:** There is currently no user or admin UI/endpoint to rename `display_name`.
- **Recovery / re-link invites (`invites.user_id` is set):**
  - The backend ignores `payload.display_name` and binds the new session to the existing `users.id` row with their existing name.
- **Known UX Quirks:**
  1. On recovery links, `base.html` still displays the name input box even though anything typed is ignored.
  2. In `submitJoin()` (`app/static/app.js`), any non-200 response (including a blank display name) shows a hardcoded alert: `"Invalid or already used invite link."` instead of the server's `detail` message.

### Design Options

| Option | Description | Impact |
| :--- | :--- | :--- |
| **2A — Fix Join Validation & Recovery UX Only** | Surface real backend `detail` error text in `submitJoin()`. Add read-only `GET /api/join/{token}/status` so recovery links hide the name input and greet the member (e.g., *"Reconnect device for Tony O."*). | Eliminates confusing error messages and misleading recovery form inputs without changing account rules. |
| **2B — Pre-fill from Admin Note (`label`)** | For new invites with a non-empty `label`, optionally pre-fill `joinName` (still editable by the member before tapping Activate). | Faster onboarding when admins enter the member's name as the invite note; requires care not to leak internal admin comments if `label` is used for notes. |
| **2C — Case-Insensitive Uniqueness Check** | Reject duplicate `LOWER(TRIM(display_name))` on signup (and rename) with a clear `409 Conflict` message suggesting adding an initial or callsign. | Prevents ambiguity in club flight logs, dual-flight trainee lists, and admin user lists. |
| **2D — Self-Service & Admin Rename** | Add `PATCH /api/account/profile` (for members) and/or `PATCH /api/admin/users/{id}` (for admins) to update `display_name` (1–50 chars). | Lets members fix typos or update callsigns without recreating accounts or losing flight history. |

---

## Track 3 — Facebook Messenger & In-App Browser Onboarding Resilience

### Root Cause Analysis (Why Test Users Saw Links "Expire")

Currently, `app/static/app.js` checks `/FBAN|FBAV|Instagram|WhatsApp|Line/i.test(navigator.userAgent)` and displays an amber warning banner inside `base.html` with a **Copy Join Link** button. Although `GET /join/{token}` does **not** consume the token on Facebook's link-preview fetch, test users still hit "expired/used" errors due to **five gaps**:

1. **Activation stays clickable inside Messenger's WebView:** Even when the warning banner is displayed, the name input and green **Activate Device** button remain active right below it (`app/templates/base.html`). If a user taps **Activate Device** inside Messenger:
   - `POST /api/join/{token}` succeeds, sets `rc_session` inside **Messenger's isolated WebView**, and marks the single-use invite `used_at = now`.
   - When the user later opens Chrome/Safari (which do not share Messenger WebView cookies) or re-opens the invite link externally, the token is already spent and alerts `"Invalid or already used invite link."`
2. **Incomplete in-app browser UA detection:** `/FBAN|FBAV|Instagram|WhatsApp|Line/i` can miss newer Messenger/Facebook WebViews (`FB_IAB`, `FBIOS`, `Messenger`, `Orca-Android`, Android WebView `; wv)`) and other messaging apps (`Snapchat`, `MicroMessenger`, `Telegram`).
3. **`/pair/{token}` auto-redeems on page load with no guard:** `init()` in `app/static/app.js` immediately fires `POST /api/pair/{token}` without requiring a user tap or checking `isInAppBrowser`. Opening a 5-minute pairing link inside Messenger consumes it into Messenger's WebView instantly.
4. **Misleading error alert on blank name:** Tapping **Activate Device** without typing a name triggers a `400` from the backend, which `submitJoin()` turns into `"Invalid or already used invite link."`
5. **No self-service escape hatch once trapped in Messenger:** A member who already activated inside Messenger actually holds a valid session inside Messenger's WebView, meaning they could generate a 5-minute pairing link (`POST /api/pair-device`) to jump cleanly into Safari/Chrome — but the app does not detect this state or guide them.

### Target Flow (Hardened Onboarding)

```mermaid
flowchart TD
  A["User taps /join/ or /pair/ link in Messenger"] --> B{"In-App Browser Detected?"}
  B -- Yes --> C["Gate activation / pairing form"]
  C --> D["Show Clean Copy URL + Selectable Field + Android Open in Browser + iOS Guide"]
  D --> E["User opens link in Safari / Chrome"]
  E --> F["Pre-check token status (read-only)"]
  B -- No --> F
  F --> G{"Token Valid?"}
  G -- No --> H["Show exact status (already used / expired / invalid)"]
  G -- Yes --> I["Show Join / Recovery / Tap-to-Pair card"]
  I --> J["POST redeem -> Set cookie in real browser"]
```

### Proposed 5-Part Hardening Plan

- [ ] **1. Broaden in-app browser detection (`app/static/app.js`)**
  - Expand `isInAppBrowser` regex to catch Messenger/Facebook/Instagram/WhatsApp/Line/Snapchat/WeChat/Android WebView:
    `/FBAN|FBAV|FB_IAB|FBIOS|Messenger|Orca-Android|Instagram|WhatsApp|Line|Snapchat|MicroMessenger|; wv\)/i`.
  - Detect platform helpers (`isAndroid`, `isIos`) for tailored instructions.

- [ ] **2. Gate `/join/{token}` inside in-app browsers (`app/templates/base.html`, `app/static/app.js`)**
  - When `isInAppBrowser` is `true`, hide the display-name input and **Activate Device** button by default behind an **"Open in Safari / Chrome first"** card.
  - Provide:
    - **Copy Clean Link** button copying `window.location.origin + window.location.pathname` (stripping `?fbclid=...` and any trailing slash).
    - A selectable `<input type="text" readonly>` URL field as a fallback if the WebView restricts `navigator.clipboard` / `execCommand('copy')`.
    - An Android **"Open in Chrome / Browser"** button using an `intent://` link where supported, plus concise iOS instructions (*tap `•••` / Safari icon → Open in External Browser*).
    - A collapsed secondary override link (*"I'm already in Chrome/Safari — continue anyway"*) in case of a false-positive User-Agent match.

- [ ] **3. Require an explicit tap on `/pair/{token}` (`app/templates/base.html`, `app/static/app.js`)**
  - Remove automatic `fetch('/api/pair/...')` on page load in `init()`.
  - Store `pairToken` (trimmed of trailing slashes) and render a dedicated **Pair This Device** confirmation card, gated by the same `isInAppBrowser` shield before consuming the 5-minute token.

- [ ] **4. Add a logged-in "Move to Safari / Chrome" rescue banner (`app/templates/base.html`, `app/static/app.js`)**
  - If an already-authenticated user is running inside an in-app browser (`!joinToken && !needsAuth && isInAppBrowser`), display a dismissible rescue banner explaining that they are inside an in-app browser where sessions/PWA install won't persist properly.
  - Include a 1-tap **"Generate Browser Transfer Link"** button calling `POST /api/pair-device`, displaying/copying the 5-minute `/pair/{token}` URL to paste into Safari or Chrome without needing admin intervention.

- [ ] **5. Pre-check invite status & surface real errors (`app/routers/auth_invites.py`, `app/static/app.js`, `app/static/sw.js`)**
  - Add a read-only `GET /api/join/{token}/status` endpoint returning `{ valid, reason, is_recovery, display_name }` (without consuming the token) so:
    - Invalid/already-used/expired links show a clear status message immediately on load.
    - Recovery links hide the name input box and display the member's name.
  - Trim trailing slashes when parsing `joinToken` / `pairToken` from `window.location.pathname`.
  - Update `submitJoin()` to parse and display the backend's JSON `detail` error message rather than always alerting `"Invalid or already used invite link."`.
  - Bump `CACHE_NAME` in `app/static/sw.js`.


---

## Suggested Implementation Order

1. **Phase A (High Priority — Immediate Field Pain Point):** Track 3 (Messenger / in-app browser hardening) + Option 2A (join status pre-check, recovery UI fix, accurate error messages).
2. **Phase B (Policy Decisions):** Confirm preferred options from Track 1 (invite TTL: `1A` vs `1B` vs `1C`) and Track 2 (display name rules: `2B` / `2C` / `2D`), then implement with idempotent DB migrations where needed.

## Legal & Privacy (UK PECR)
- [ ] Update `/about` page with a brief UK PECR cookie & storage transparency note (strictly necessary cookies, local storage, and offline PWA cache only; no tracking or advertising cookies).
- [ ] Document external CDN IP processing (jsDelivr PicoCSS) on `/about` — or self-host PicoCSS locally in `/static/` to remove the third-party request.
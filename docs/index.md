# RC Flight & Battery Logger

Welcome to the **RC Flight & Battery Logger** guide. This web app lets you log flights, track battery health, scan QR asset labels, follow BMFA training progress, and check live field weather straight from your phone.

---

## 1. How to Install & Sign In on Your Phone

There is nothing to download from the App Store or Google Play—you install the app directly from your phone's web browser using your club's **HTTPS** (`https://...`) one-time invite link.

No email address or password is required: ask a club administrator for a one-time invite link, open it in your main browser, enter your display name or callsign, and tap **Activate Device**. (If the link opens inside Facebook Messenger, WhatsApp, or another in-app browser, follow the on-screen prompt to open the clean link in Chrome or Safari first so your session is saved properly.)

To add a second phone, tablet, or home PC later, open **Account → Account → Paired Devices** on your signed-in device to generate a 5-minute single-use pairing link.

### Android (Google Chrome)

1. **Open your invite link in Chrome:** Tap your club's one-time invite link in **Google Chrome** (if it opens inside WhatsApp, Messenger, or Gmail, tap **Copy Clean Link** or **Open in Chrome / Browser** first).
2. **Activate your device:** Enter your name or callsign and tap **Activate Device** to open your hangar and logbook.
3. **Install to Home Screen:** Tap **Install App** on the **Scan** tab (or tap the **three dots (`⋮`)** in the top-right corner of Chrome → **Add to Home screen** / **Install app**).

### iPhone & iPad (Safari)

1. **Open your invite link in Safari:** Using **Safari** on iPhone or iPad is the most reliable way to install the app to your Home Screen and keep your session saved. Open or paste your club's one-time invite link in **Safari**.
2. **Activate your device:** Enter your name or callsign and tap **Activate Device** to open your hangar and logbook.
3. **Add to Home Screen:** Tap the **Share** icon at the bottom of Safari (the square with an arrow pointing up), scroll down, tap **Add to Home Screen**, and tap **Add**.

---

## 2. Getting Around the App (Navigation Tabs)

Once installed, the bottom navigation bar switches between the main screens:

* **Scan (Field Workbench):** Your primary screen at the flying field. Scan QR stickers (`M01`, `B01`, `T01`) or pick gear from dropdowns, switch between **Flight**, **Battery**, **Service**, and **Fault** modes, attach your detected flying site and live weather automatically, and record flights, charges, storage cycles, landing battery readings, maintenance, or faults in a couple of taps.
* **Fleet (Gear, Maintenance & Flying Sites):** Your digital hangar, battery rack, and saved flying sites. Add or edit batteries, models, transmitters (with optional equipment photos), and **Flying Sites**; search by multi-term specs (`3s`, `2200`, `rx`, `elrs`) or filter by status (**Needs Charge**, **Electric**, **IC / Fuel**, **Glider**, **Alerts / Due**); check whether packs are **READY**, **DISCHARGED**, or **STORAGE**; and configure flight, hour, or calendar maintenance intervals.
* **Training (Optional BMFA 'A' Certificate):** Privacy-by-default tracking for the 12 BMFA Fixed-Wing 'A' Certificate milestones (`A(a)`–`A(l)`). Opt in under **Account → Account** to view your progress, instructor sign-offs, optional AI pre-flight briefings, and the built-in BMFA 'A' study guide (`/bmfa_a_guide.html`). Your last synced overview is cached locally so you can still view it offline at the field.
* **Account (Activity, Settings & Privacy):** Split into three sub-tabs:
  * **Activity:** Your **Pilot Logbook Summary** (30-day and 90-day currency), **Bench Insights** (internal resistance and capacity trend sparklines to spot ageing packs early, plus 80% safe timer estimates), and searchable **Recent Activity** log.
  * **Account:** Field alert notifications, **Paired Devices** (5-minute device pairing links), **Printable QR Sticker Sheet** (15 mm A4 PDF labels), and the **BMFA Fixed-Wing 'A' Certificate Training** opt-in switch.
  * **Privacy:** In-app **Privacy, Support & Feedback** form, **Export CSV** / **Export JSON** downloads, JSON backup restore, and log-reset / account-erasure controls.

*(Club administrators also see an **⚙ Admin** tab for managing club assets, anonymised club safety insights, support requests, invites, and members.)*

---

## 3. First Steps (2-Minute Setup)

Start by labelling your gear so every item has a physical ID sticker before you enter it:

1. **Print & Stick Your QR Labels First (Recommended):**
   Open **Account → Account → Printable QR Sticker Sheet**, print a starter batch of 15 mm stickers (e.g., `B01–B12` for batteries, `M01–M06` for models, and `T01–T02` for transmitters), and stick one onto each pack, aircraft, and radio. Codes `900–999` (`B900`, `M900`, `T900`, etc.) are reserved for club-owned assets, so use `01–899` for your personal gear. Having the sticker on the item first means you know its exact ID (`B04` vs `B05`) and can scan it straight into the app.
2. **Add Your Transmitter(s):**
   Open the **Fleet** tab and tap **+ TX** to add your radio (e.g., *RadioMaster TX16S*, *FrSky Taranis*) matching its `T01` label, along with an optional photo and stick hours. The app tracks total stick hours across flights and lets you log transmitter service checks.
3. **Add Your Models:**
   In **Fleet**, tap **+ Model** to add each aircraft (`M01`, `M02`, etc.), choose its **Power Source** (*Electric*, *Glow*, *Petrol*, *Turbine*, or *None*) and **Model Type** (including *Trainer*, *Sport*, *Glider*, and more), set the expected cell count (e.g., `3S–4S`), attach an optional photo, and link your default transmitter.
   - *Safety check:* Setting the cell count prevents accidentally logging a 6S pack on a 3S model!
4. **Add Your Batteries:**
   In **Fleet**, tap **+ Battery** to add your flight packs (`B01`, `B02`, etc.)—and any receiver (Rx) or transmitter (Tx) packs—matching the sticker on each pack, along with chemistry (*LiPo*, *LiHV*, *LiFe*, *Li-Ion*, or *NiMH*), cell count, capacity (mAh), optional photo, and current cycle count if already used.
5. **Tag Your Flying Sites:**
   Open **Fleet → Flying Sites** and tap **+ Site** while at the field to tag and save your regular flying fields and indoor halls (or use any shared club site already added by your admins). Whenever you open the app at a saved site, your location and live weather fill in automatically.
6. **Log Your First Flight:**
   Head back to **Scan**, scan or pick your model and battery, confirm the flight minutes, and tap **LOG FLIGHT**—your battery status flips from **READY** to **DISCHARGED** (shown under **Needs Charge** in **Fleet**), and your model's flight total updates immediately.

---

## 4. What to Expect at the Field

* **Camera Permission & QR Scanning:** The first time you tap **Scan QR Code**, your phone will ask for camera access. Tap **Allow** to scan the 15 mm QR stickers on your models, batteries, and transmitters. You can enable **Auto-open camera after QR scan** for quick multi-item scanning, and the camera automatically turns off whenever you switch away from the **Scan** tab, background the app, or close the page.
* **Four Workbench Modes:** Once an item is in your scan tray, use the pill bar to switch between **Flight** (log flights and landing telemetry), **Battery** (log full charge, storage, discharge, mAh replaced, and cell IR), **Service** (complete scheduled checks or log maintenance), and **Fault** (report a defect).
* **Location Permission (Automatic Field & Weather):** When prompted for location access, tap **Allow**. The app checks locally on your phone whether you are at a saved flying site (or shared club site) and attaches live wind speed, gusts, direction, and temperature to your flight logs without storing your raw GPS tracks.
* **Logging a Flight & Post-Flight Battery Check:** Pick or scan your model and battery, confirm the flight duration, and optionally enter your pack's landing voltage, final %, mAh used, or cell internal resistance (IR) to estimate remaining capacity and track pack health over time. Tapping **LOG FLIGHT** updates the battery from **READY** to **DISCHARGED**.
* **Reporting & Handling Faults:** Active fault banners are scoped to the mode you are currently using (**Flight**, **Battery**, **Service**, or **Fault**) so alerts always match the asset in front of you. Faulted batteries are skipped during automatic flight-battery selection, cannot be charged in **Charger / Storage Log** until marked repaired, and have their green **READY** button hidden in **Fleet**. You can clear faults on your own gear with **Mark Repaired**; faults on club-owned assets (`900–999`) are cleared by club instructors or administrators.
* **Works Offline With Patchy Signal:** Core app stylesheets and scripts are self-hosted (no external CDN connection required at the field). If mobile reception drops out, flight and charge logs queue safely in your browser and sync automatically when signal returns, and your **Training** progress remains viewable from your last synced copy.

---

## Screenshots

| Scan & Log Workbench | Landing Telemetry & Battery Check |
| :---: | :---: |
| ![Scan & Log Workbench](screenshots/scan-log.png) | ![Landing Telemetry & Battery Check](screenshots/telemetry-ocv.png) |

| Fleet & Maintenance | Bench Insights & Flight Logs |
| :---: | :---: |
| ![Fleet & Maintenance](screenshots/fleet-status.png) | ![Bench Insights & Flight Logs](screenshots/bench-insights.png) |

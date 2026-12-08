# RC Flight & Battery Logger

Welcome to the **RC Flight & Battery Logger** guide. This web app lets you log flights, track battery health, scan QR asset labels, and check live field weather straight from your phone.

---

## 1. How to Install on Your Phone

There is nothing to download from the App Store or Google Play—you install the app directly from your phone's web browser using your club's **HTTPS** (`https://...`) web link.

### Android (Google Chrome)
1. **Open the link in Chrome:** Tap your club's `https://...` link so it opens in **Google Chrome** (if it opens inside WhatsApp or Gmail, tap `⋮` → **Open in Chrome**).
2. **Sign in or pair your phone:** Enter your pilot name or scan the QR pairing code shown on your computer or admin screen.
3. **Install to Home Screen:** Tap the **three dots (`⋮`)** in the top-right corner of Chrome, tap **Add to Home screen** (or **Install app**), and tap **Install**.

### iPhone & iPad (Safari)
1. **Open the link in Safari:** Apple only supports Home Screen web app installation from **Safari** (not Chrome on iOS). Open **Safari** and go to your club's `https://...` address.
2. **Sign in or pair your device:** Complete the quick sign-in or scan your device pairing QR code.
3. **Add to Home Screen:** Tap the **Share** icon at the bottom of Safari (the square with an arrow pointing up), scroll down, tap **Add to Home Screen**, and tap **Add**.

---

## 2. Getting Around the App (Navigation Tabs)

Once installed, the bottom navigation bar switches between the four main screens:

* **Scan & Log (Field Workbench):** Your primary screen at the flying field. Shows your detected flying site and live weather at the top, lets you scan QR stickers (`M01`, `B01`, `T01`) or pick gear from dropdowns, and logs flights, charges, storage cycles, or landing battery checks in one tap.
* **Fleet (Gear & Maintenance):** Your digital hangar and battery rack. Add or edit models, flight packs, receiver batteries, and transmitters, check which packs are **READY**, **FLOWN**, or **STORAGE**, and set flight-count or calendar maintenance reminders.
* **Insights / Bench (Logs & Battery Health):** Your flight logbook and workshop diagnostics. Review past flights and weather conditions, filter history by aircraft or battery, and inspect internal resistance (IR) and capacity trend charts to spot aging packs early.
* **Account / Settings (Sites, QR Labels & Pairing):** Manage your saved flying sites and geofences, generate printable 15 mm QR sticker sheets, pair another phone or tablet via QR code, and export backups of your logbook.

---

## 3. First Steps (2-Minute Setup)

Start by labelling your gear so every item has a physical ID sticker before you enter it:

1. **Print & Stick Your QR Labels First (Recommended):**
   Open **Account / Settings → QR Labels**, print a starter batch of 15 mm stickers (e.g., `B01–B12` for batteries, `M01–M06` for models, and `T01–T02` for transmitters), and stick one onto each pack, aircraft, and radio. Having the sticker on the item first means you know its exact ID (`B04` vs `B05`) and can scan it straight into the setup form.
2. **Add Your Transmitter(s):**
   Open the **Fleet** tab and add your radio (e.g., *RadioMaster TX16S*, *FrSky Taranis*) matching its `T01` label. The app automatically tracks your total stick hours across every flight.
3. **Add Your Models:**
   In **Fleet**, add each aircraft (`M01`, `M02`, etc.), select its power type (*Electric*, *Glow*, *Petrol*, or *Glider*), set the expected LiPo cell count (e.g., `3S–4S`), and link your default transmitter.
   * *Safety check:* Setting the cell count prevents accidentally logging a 6S pack on a 3S model!
4. **Add Your Batteries:**
   Add your flight packs (`B01`, `B02`, etc.)—and any receiver (Rx) packs for IC/glow models—matching the sticker on each pack, along with chemistry (*LiPo*, *LiHV*, *LiFe*, *Li-Ion*, or *NiMH*), cell count, capacity (mAh), and current cycle count if already used.
5. **Tag Your Flying Sites:**
   Open **Account / Settings → Sites** while at the field—or drop a pin on the map—to save your regular flying fields and indoor halls along with a geofence radius (e.g., `300–500 m`). Whenever you open the app inside that radius, your site and live weather fill in automatically.
6. **Log Your First Flight:**
   Head back to **Scan & Log**, scan or pick your model and battery, confirm the flight minutes, and tap **Log Flight**—your battery status flips from **READY** to **FLOWN**, and your model's flight total updates immediately.

---

## 4. What to Expect at the Field

* **Camera Permission (QR Scanning):** The first time you tap **Scan QR**, your phone will ask for camera access. Tap **Allow** so you can scan the small QR stickers on your models, batteries, and transmitters.
* **Location Permission (Automatic Field & Weather):** When prompted for location access, tap **Allow**. The app checks if you are at any flying site you have tagged in your account (or a shared club site) and automatically attaches live wind speed, gusts, direction, and temperature to your flight logs. (Your GPS coordinates are only used to match your saved sites and are not stored.)
* **Logging a Flight:** Pick or scan your model and battery, confirm the flight duration, and tap **Log Flight**. Your battery status updates automatically from **READY** to **FLOWN**.
* **Post-Flight Battery Check:** After landing, you can optionally enter your pack's resting voltage or per-cell internal resistance (IR) to see remaining battery percentage and track pack health over time.
* **Works With Patchy Signal:** If mobile reception drops out at the field, the app stays loaded and ready on your phone.

---

## Screenshots

| Scan & Log Workbench | Landing Telemetry & Battery Check |
| :---: | :---: |
| ![Scan & Log Workbench](screenshots/scan-log.png) | ![Landing Telemetry & Battery Check](screenshots/telemetry-ocv.png) |

| Fleet & Maintenance | Bench Insights & Flight Logs |
| :---: | :---: |
| ![Fleet & Maintenance](screenshots/fleet-status.png) | ![Bench Insights & Flight Logs](screenshots/bench-insights.png) |

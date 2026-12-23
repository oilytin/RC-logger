if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');

const CHEM_VOLTAGES = {
  LIPO: { full: 4.20, storage: 3.85, supportsStorage: true },
  LIHV: { full: 4.35, storage: 3.85, supportsStorage: true },
  'LI-ION': { full: 4.20, storage: 3.75, supportsStorage: true },
  LIFE: { full: 3.60, storage: 3.30, supportsStorage: true },
  NIMH: { full: 1.45, storage: null, supportsStorage: false },
};

const OCV_CURVES = {
  LIPO: [[4.20, 100], [3.95, 70], [3.85, 50], [3.80, 35], [3.73, 20], [3.50, 0]],
  LIHV: [[4.35, 100], [4.10, 75], [3.95, 55], [3.85, 40], [3.75, 20], [3.50, 0]],
  'LI-ION': [[4.20, 100], [3.90, 70], [3.70, 50], [3.50, 25], [3.20, 0]],
  LIFE: [[3.60, 100], [3.35, 75], [3.30, 50], [3.20, 20], [3.00, 0]],
};

function interpolateOcvSoc(chem, perCellV) {
  const key = (chem || 'LiPo').trim().toUpperCase();
  if (key === 'NIMH') return null;
  const curve = OCV_CURVES[key] || OCV_CURVES.LIPO;
  if (perCellV >= curve[0][0]) return 100;
  const last = curve[curve.length - 1];
  if (perCellV <= last[0]) return 0;
  for (let i = 0; i < curve.length - 1; i++) {
    const [vHi, sHi] = curve[i];
    const [vLo, sLo] = curve[i + 1];
    if (perCellV <= vHi && perCellV >= vLo) {
      return Math.round(sLo + ((perCellV - vLo) / (vHi - vLo)) * (sHi - sLo));
    }
  }
  return null;
}

function defaultState() {
  return {
    club_name: '',
    user: null,
    instructors: [],
    sessions: [],
    models: [],
    batteries: [],
    transmitters: [],
    locations: [],
    logs: [],
    maintenance_rules: [],
    maintenance_logs: []
  };
}

function readStorageJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (e) {
    return fallback;
  }
}

function rcApp() {
  return {
    ...(window.trainingMixin ? window.trainingMixin() : {}),
    tab: 'scan',
    online: navigator.onLine,
    needsAuth: false,
    joinToken: null,
    joinName: '',
    joinStatusLoading: false,
    joinStatus: null,
    joinError: '',
    joinSubmitting: false,
    pairToken: null,
    pairSubmitting: false,
    pairError: '',
    inAppBypass: false,
    rescueBannerDismissed: false,
    rescuePairUrl: '',
    rescuePairBusy: false,
    toast: '',
    activeAlerts: [],
    notifStatus: ('Notification' in window && Notification.permission === 'granted') ? 'Notifications Enabled ✓' : 'Enable Device Notifications',
    pairUrl: '',
    state: defaultState(),
    offlineQueue: readStorageJson('rc_offline_queue', []),

    tray: [],
    quickModelId: '',
    quickBatId: '',
    manualBatchId: '',
    scanIntent: 'flight',
    dismissedModelMismatchKeys: [],
    quickMaint: { category: 'Airframe', summary: '' },
    quickFault: { summary: '' },
    selectedModelId: '',
    selectedBat1Id: '',
    selectedBat2Id: '',
    selectedRxBatId: '',
    selectedTxId: '',
    flightMins: 7,
    flightNotes: '',
    cellIrInput: '',
    chargeMahReplaced: null,
    detectedLocation: '',
    weatherPreview: '',
    weatherCache: {},
    stickerRanges: { bat_start: 1, bat_end: 50, mod_start: 1, mod_end: 30, tx_start: 1, tx_end: 10 },

    telemetryVoltage: '',
    telemetryFinalSocPct: '',
    telemetryMahUsed: '',
    flightCellIr: '',
    lastFlightConfig: readStorageJson('rc_last_flight', null),

    scannerOpen: false,
    scannerStatus: '',
    videoStream: null,
    scanTimer: null,

    showAddBattery: false, showAddModel: false, showAddTx: false,
    showAssetRuleForm: false,
    assetRuleForm: { title: '', interval_flights: null, interval_hours: null, interval_days: null },
    showAssetServiceForm: false,
    assetServiceForm: { category: 'Airframe', summary: '' },
    showRetired: false,
    showAddSite: false,
    locForm: { name: '', radius_meters: 400, latitude: '', longitude: '', is_club_asset: false },
    showEditSite: false,
    editSite: { id: '', name: '', radius_m: 400, lat: 0, lon: 0, is_club_asset: false },
    gpsUpdating: false,
    showClearLogsConfirm: false,
    clearLogsConfirmText: '',
    clearLogsBusy: false,
    fleetSections: { batteries: true, models: true, transmitters: true, sites: true },
    batSearch: '',
    batFilter: 'all',
    modSearch: '',
    txSearch: '',
    txFilter: 'all',
    siteSearch: '',
    modFilter: 'all',
    newBat: {},
    newMod: {},
    newTx: { id: null, short_code: '', name: '', protocol: 'ELRS', total_hours: 0, is_club_asset: false, photo_path: null, notes: '' },
    inviteLabel: '',
    inviteRole: 'member',
    inviteExpiresHours: '168',
    generatedInvite: '',
    pendingInvites: [],
    adminUsers: [],
    showHealthyClubAssets: false,
    membersExpanded: true,
    expandedMemberId: null,
    memberSearch: '',
    reissuedUserLink: '',
    reissuedUserName: '',
    supportRequests: [],
    supportForm: { category: 'Privacy / Data Request', message: '' },
    supportSubmitting: false,
    analytics: null,
    logFilterAsset: '',
    logFilterEvent: 'ALL',
    showBenchInsights: false,

    isInAppBrowser: /FBAN|FBAV|FB_IAB|FBIOS|Messenger|Orca-Android|Instagram|WhatsApp|Line|Snapchat|MicroMessenger|; wv\)/i.test(navigator.userAgent),
    isAndroid: /Android/i.test(navigator.userAgent),
    isIos: /iPhone|iPad|iPod/i.test(navigator.userAgent),
    isStandalone: Boolean(window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true,
    deferredInstallPrompt: null,
    installDismissed: false,

    // Auto-scan toggle (persisted in localStorage)
    autoScan: (() => { try { return localStorage.getItem('rc_auto_scan') === '1'; } catch (e) { return false; } })(),

    // Account sub-tab: 'logs' | 'account' | 'privacy'
    accountSubTab: 'logs',

    async init() {
      this.$watch('tab', (val) => {
        if (val === 'maint') {
          this.tab = 'fleet';
          return;
        }
        if (val === 'admin' && this.state.user?.role !== 'admin') {
          this.tab = 'scan';
          return;
        }
        if (val === 'training' && !(this.isStaffRole() || this.state.user?.in_training)) {
          this.tab = 'scan';
          return;
        }
        if (val !== 'scan' && (this.scannerOpen || this.videoStream)) {
          this.stopScanner();
        }
        if ((val === 'account' || val === 'admin') && this.online) {
          this.loadAnalytics();
        }
        if (val === 'training') {
          this.loadTrainingOverview();
        }
      });
      this.$watch('detectedLocation', (val) => {
        this.fetchWeatherPreview(val);
      });
      this.resetBatForm();
      this.resetModForm();
      window.addEventListener('online', () => {
        this.online = true;
        this.flushQueue();
        if (this.isStaffRole() || this.state.user?.in_training) {
          this.loadTrainingOverview();
        }
      });
      window.addEventListener('offline', () => { this.online = false; });
      window.addEventListener('beforeinstallprompt', (e) => {
        e.preventDefault();
        this.deferredInstallPrompt = e;
      });
      window.addEventListener('appinstalled', () => {
        this.isStandalone = true;
        this.deferredInstallPrompt = null;
      });
      document.addEventListener('visibilitychange', () => {
        if (document.hidden && (this.scannerOpen || this.videoStream)) {
          this.stopScanner();
        }
      });
      window.addEventListener('pagehide', () => {
        if (this.scannerOpen || this.videoStream) this.stopScanner();
      });
      window.addEventListener('beforeunload', () => {
        if (this.scannerOpen || this.videoStream) this.stopScanner();
      });

      const path = window.location.pathname;
      const cleanPath = path.replace(/\/+$/, '');
      if (cleanPath.startsWith('/join/')) {
        const tok = cleanPath.slice('/join/'.length).replace(/\/+$/, '');
        if (tok) {
          this.joinToken = tok;
          if (!this.isInAppBrowser) {
            await this.checkJoinStatus();
          }
          return;
        }
      }
      if (cleanPath.startsWith('/pair/')) {
        const tok = cleanPath.slice('/pair/'.length).replace(/\/+$/, '');
        if (tok) {
          this.pairToken = tok;
          return;
        }
      }

      const cached = readStorageJson('rc_cached_state', null);
      if (cached && typeof cached === 'object') {
        this.state = { ...defaultState(), ...cached };
        if (this.restoreCachedTrainingOverview && this.restoreCachedTrainingOverview()) {
          this.trainingOffline = !this.online;
        }
      }

      await this.refreshState();
      this.detectGeofence();

      const reqTab = new URLSearchParams(window.location.search).get('tab');
      if (reqTab === 'training' && (this.isStaffRole() || this.state.user?.in_training)) {
        this.tab = 'training';
        window.history.replaceState({}, '', '/');
      }

      const codeMatch = path.match(/^\/([BMT]\d{2,3})$/i);
      if (codeMatch) {
        this.resolveScannedCode(codeMatch[1].toUpperCase());
        window.history.replaceState({}, '', '/');
        // Auto-scan: open camera after first deep-link item lands in tray
        if (this.autoScan && !this.scannerOpen) this.toggleScanner();
      }
      // Auto-scan: open camera on empty-tray fresh launch (no deep link)
      if (this.autoScan && !codeMatch && this.tab === 'scan' && this.tray.length === 0 && !this.scannerOpen) {
        this.toggleScanner();
      }
    },

    clearPhotoInputs() {
      document.querySelectorAll('.asset-photo-input').forEach((el) => { el.value = ''; });
    },

    resetAssetMaintForms(assetType = 'model') {
      this.showAssetRuleForm = false;
      this.assetRuleForm = { title: '', interval_flights: null, interval_hours: null, interval_days: null };
      this.showAssetServiceForm = false;
      const defaultCat = assetType === 'battery' ? 'Battery / Pack' : (assetType === 'transmitter' ? 'Transmitter' : 'Airframe');
      this.assetServiceForm = { category: defaultCat, summary: '' };
    },

    resetBatForm() {
      this.newBat = { id: null, short_code: '', label: '', chemistry: 'LiPo', cell_count: 3, parallel_count: 1, capacity_mah: 2200, charge_c: 1, discharge_c: 45, weight_g: null, pack_role: 'flight', max_flights_per_charge: 1, flights_since_charge: 0, status: 'READY', cycle_count: 0, is_club_asset: false, photo_path: null, notes: '' };
      this.resetAssetMaintForms('battery');
      this.clearPhotoInputs();
    },
    editBattery(b) {
      this.newBat = { ...b, is_club_asset: Boolean(b.is_club_asset), notes: b.notes || '' };
      this.resetAssetMaintForms('battery');
      this.clearPhotoInputs();
      this.fleetSections.batteries = true;
      this.showAddBattery = true;
      this.$nextTick(() => this.$refs.batEditCard?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    },

    resetModForm() {
      this.newMod = { id: null, short_code: '', name: '', model_type: 'Sport', power_source: 'Electric', min_cells: null, max_cells: null, packs_per_flight: 1, min_mah: null, max_mah: null, rx_battery_id: '', preferred_battery_ids: [], default_transmitter_id: '', default_flight_mins: 7, weight_kg: null, official_id: '', total_flights: 0, total_air_mins: 0, is_club_asset: false, photo_path: null, notes: '' };
      this.resetAssetMaintForms('model');
      this.clearPhotoInputs();
    },
    editModel(m) {
      this.newMod = { ...m, is_club_asset: Boolean(m.is_club_asset), notes: m.notes || '' };
      this.resetAssetMaintForms('model');
      this.clearPhotoInputs();
      this.fleetSections.models = true;
      this.showAddModel = true;
      this.$nextTick(() => this.$refs.modEditCard?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    },

    resetTxForm() {
      this.newTx = { id: null, short_code: '', name: '', protocol: 'ELRS', total_hours: 0, is_club_asset: false, photo_path: null, notes: '' };
      this.resetAssetMaintForms('transmitter');
      this.clearPhotoInputs();
    },
    editTransmitter(t) {
      this.newTx = { ...t, is_club_asset: Boolean(t.is_club_asset), photo_path: t.photo_path || null, notes: t.notes || '' };
      this.resetAssetMaintForms('transmitter');
      this.clearPhotoInputs();
      this.fleetSections.transmitters = true;
      this.showAddTx = true;
      this.$nextTick(() => this.$refs.txEditCard?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
    },
    openTransmitterService(t) {
      this.newTx = { ...t, is_club_asset: Boolean(t.is_club_asset), photo_path: t.photo_path || null, notes: t.notes || '' };
      this.resetAssetMaintForms('transmitter');
      this.clearPhotoInputs();
      this.showAssetServiceForm = true;
      this.fleetSections.transmitters = true;
      this.showAddTx = true;
      this.$nextTick(() => (this.$refs.txMaintPanel || this.$refs.txEditCard)?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
    },

    notify(msg) {
      this.toast = msg;
      setTimeout(() => { if (this.toast === msg) this.toast = ''; }, 3500);
    },

    async copyText(text, label = 'Link copied') {
      if (!text) return;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
          this.notify(label);
          return;
        }
      } catch (_) {}
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        if (document.execCommand('copy')) this.notify(label);
      } finally {
        document.body.removeChild(ta);
      }
    },

    async enableNotifications() {
      if (!('Notification' in window)) return alert('Browser notifications are not supported on this device.');
      const perm = await Notification.requestPermission();
      this.notifStatus = perm === 'granted' ? 'Notifications Enabled ✓' : 'Permission Blocked in Browser';
      if (perm === 'granted') this.pushSystemNotification((this.state?.club_name ? `${this.state.club_name} RC Logger` : 'RC Logger'), 'Field alerts enabled for Rx pack limits and maintenance.');
    },

    async pushSystemNotification(title, body) {
      if ('Notification' in window && Notification.permission === 'granted' && 'serviceWorker' in navigator) {
        const reg = await navigator.serviceWorker.ready;
        reg.showNotification(title, { body, icon: '/icon-192.png', data: { url: '/' } });
      }
    },

    cleanCurrentUrl() {
      return window.location.origin + window.location.pathname.replace(/\/+$/, '');
    },

    androidIntentUrl() {
      const clean = this.cleanCurrentUrl();
      const withoutScheme = clean.replace(/^https?:\/\//i, '');
      const scheme = clean.startsWith('http://') ? 'http' : 'https';
      return `intent://${withoutScheme}#Intent;scheme=${scheme};action=android.intent.action.VIEW;category=android.intent.category.BROWSABLE;S.browser_fallback_url=${encodeURIComponent(clean)};end`;
    },

    async bypassInAppGate() {
      this.inAppBypass = true;
      if (this.joinToken && !this.joinStatus && !this.joinStatusLoading) {
        await this.checkJoinStatus();
      }
    },

    async checkJoinStatus() {
      if (!this.joinToken) return;
      this.joinStatusLoading = true;
      this.joinError = '';
      try {
        const res = await fetch(`/api/join/${encodeURIComponent(this.joinToken)}/status`);
        if (res.ok) {
          this.joinStatus = await res.json();
        } else {
          this.joinStatus = { valid: false, reason: 'invalid', is_recovery: false, display_name: null };
        }
      } catch (e) {
        this.joinError = 'Could not verify invite link (offline or network error).';
      } finally {
        this.joinStatusLoading = false;
      }
    },

    joinInvalidTitle() {
      const reason = this.joinStatus?.reason;
      if (reason === 'already_used') return 'Invite Link Already Used';
      if (reason === 'expired') return 'Invite Link Expired';
      return 'Invalid Invite Link';
    },

    joinInvalidMessage() {
      const reason = this.joinStatus?.reason;
      if (reason === 'already_used') {
        return 'This invite link has already been redeemed. If you activated it in another browser, open the app there or ask a club admin for a recovery link.';
      }
      if (reason === 'expired') {
        return 'This invite link has expired. Ask a club administrator to reissue a fresh link.';
      }
      return 'This invite link is not recognised. Check you copied the full URL or ask a club administrator for a new invite link.';
    },

    async submitJoin() {
      if (!this.joinToken || this.joinSubmitting) return;
      this.joinSubmitting = true;
      this.joinError = '';
      try {
        const res = await fetch(`/api/join/${encodeURIComponent(this.joinToken)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ display_name: this.joinStatus?.is_recovery ? '' : this.joinName })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const msg = data.detail || 'Unable to activate device. Please try again.';
          this.joinError = msg;
          alert(msg);
          return;
        }
        window.history.replaceState({}, '', '/');
        this.joinToken = null;
        this.joinStatus = null;
        this.joinError = '';
        await this.refreshState();
        this.detectGeofence();
      } catch (e) {
        const msg = 'Network error activating device. Please check your connection.';
        this.joinError = msg;
        alert(msg);
      } finally {
        this.joinSubmitting = false;
      }
    },

    async submitPair() {
      if (!this.pairToken || this.pairSubmitting) return;
      this.pairSubmitting = true;
      this.pairError = '';
      try {
        const res = await fetch(`/api/pair/${encodeURIComponent(this.pairToken)}`, { method: 'POST' });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const msg = data.detail || 'Pairing link expired or already used.';
          this.pairError = msg;
          alert(msg);
          return;
        }
        window.history.replaceState({}, '', '/');
        this.pairToken = null;
        this.pairError = '';
        await this.refreshState();
        this.detectGeofence();
        this.notify('Device paired');
      } catch (e) {
        const msg = 'Network error pairing device. Please check your connection.';
        this.pairError = msg;
        alert(msg);
      } finally {
        this.pairSubmitting = false;
      }
    },

    async generateBrowserTransferLink() {
      if (this.rescuePairBusy) return;
      this.rescuePairBusy = true;
      try {
        const res = await fetch('/api/pair-device', { method: 'POST' });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.pair_url) {
          alert(data.detail || 'Unable to generate browser transfer link.');
          return;
        }
        this.rescuePairUrl = data.pair_url;
        await this.copyText(data.pair_url, '5-minute transfer link copied');
      } catch (e) {
        alert('Network error generating transfer link.');
      } finally {
        this.rescuePairBusy = false;
      }
    },

    async refreshState() {
      try {
        const res = await fetch('/api/state');
        if (res.status === 401) {
          try {
            Object.keys(localStorage).forEach((k) => {
              if (k.startsWith('rc_logger_training_overview_')) localStorage.removeItem(k);
            });
          } catch (e) {}
          this.needsAuth = true;
          return;
        }
        if (res.ok) {
          this.needsAuth = false;
          this.state = { ...defaultState(), ...(await res.json()) };
          try {
            localStorage.setItem('rc_cached_state', JSON.stringify(this.state));
          } catch (e) { /* Ignore storage quota errors */ }
          if (this.state.user?.role === 'admin') await this.loadAdminUsers();
          this.trainingOverview.in_training = Boolean(this.state.user?.in_training);
          if (this.isStaffRole() || this.state.user?.in_training) {
            this.loadTrainingOverview();
          }
          this.loadAnalytics();
          if (this.tab === 'admin' && this.state.user?.role !== 'admin') {
            this.tab = 'scan';
          }
          if (this.tab === 'training' && !(this.isStaffRole() || this.state.user?.in_training)) {
            this.tab = 'scan';
          }
        }
      } catch (e) { /* Offline fallback */ }
    },

    activeModels() {
      return (this.state.models || []).filter(m => !m.archived);
    },

    activeBatteries() {
      return (this.state.batteries || []).filter(b => !b.archived);
    },

    activeTransmitters() {
      return (this.state.transmitters || []).filter(t => !t.archived);
    },

    activeLocations() {
      return (this.state.locations || []).filter(l => !l.archived);
    },

    retiredFleetCount() {
      const m = (this.state.models || []).filter(x => x.archived).length;
      const b = (this.state.batteries || []).filter(x => x.archived).length;
      const t = (this.state.transmitters || []).filter(x => x.archived).length;
      const l = (this.state.locations || []).filter(x => x.archived).length;
      return m + b + t + l;
    },

    resolveScannedCode(code) {
      if (code.startsWith('M')) {
        const m = this.state.models.find(x => x.short_code === code);
        if (m) {
          if (m.archived) return this.notify(`${m.short_code} is retired — restore it in Fleet to log flights`);
          this.addToTray('model', m.id);
        }
      } else if (code.startsWith('B')) {
        const b = this.state.batteries.find(x => x.short_code === code);
        if (b) {
          if (b.archived) return this.notify(`${b.short_code} is retired — restore it in Fleet to log activity`);
          this.addToTray('battery', b.id);
        }
      } else if (code.startsWith('T')) {
        const t = this.state.transmitters.find(x => x.short_code === code);
        if (t) {
          if (t.archived) return this.notify(`${t.short_code} is retired — restore it in Fleet to select it`);
          this.addToTray('transmitter', t.id);
        }
      }
    },

    openInWorkbench(type, id) {
      this.tray = [];
      this.addToTray(type, id);
      this.tab = 'scan';
    },

    addToTray(type, id) {
      this.telemetryVoltage = '';
      this.telemetryFinalSocPct = '';
      this.telemetryMahUsed = '';
      this.flightCellIr = '';
      this.flightNotes = '';
      this.dismissedModelMismatchKeys = [];
      if (type === 'model' || type === 'transmitter') {
        this.tray = this.tray.filter(x => x.type !== type);
      }
      if (!this.tray.some(x => x.type === type && x.id === id)) {
        this.tray.push({ type, id });
      }
      this.syncTraySelections();
    },

    removeFromTray(idx) {
      this.tray.splice(idx, 1);
      this.dismissedModelMismatchKeys = [];
      this.syncTraySelections();
    },

    clearTray() {
      this.tray = [];
      this.scanIntent = 'flight';
      this.dismissedModelMismatchKeys = [];
      this.quickMaint.summary = '';
      this.quickFault.summary = '';
      this.telemetryVoltage = '';
      this.telemetryFinalSocPct = '';
      this.telemetryMahUsed = '';
      this.flightCellIr = '';
      this.flightNotes = '';
      this.selectedModelId = '';
      this.selectedBat1Id = '';
      this.selectedBat2Id = '';
      this.selectedRxBatId = '';
      this.selectedTxId = '';
      this.isDualFlight = false;
      this.dualInstructorId = '';
      this.dualTraineeId = '';
      this.dualTraineeLabel = '';
    },

    trayModel() {
      const item = this.tray.find(x => x.type === 'model');
      return item ? this.state.models.find(m => m.id === item.id) : null;
    },

    trayBatteries() {
      return this.tray
        .filter(x => x.type === 'battery')
        .map(x => this.state.batteries.find(b => b.id === x.id))
        .filter(Boolean);
    },

    trayTx() {
      const item = this.tray.find(x => x.type === 'transmitter');
      return item ? this.state.transmitters.find(t => t.id === item.id) : null;
    },

    trayChipLabel(item) {
      if (item.type === 'model') {
        const m = this.state.models.find(x => x.id === item.id);
        return m ? `${m.short_code} · ${m.name}` : item.id;
      }
      if (item.type === 'battery') {
        const b = this.state.batteries.find(x => x.id === item.id);
        return b ? `${b.short_code} · ${b.label} (${b.status})` : item.id;
      }
      const t = this.state.transmitters.find(x => x.id === item.id);
      return t ? `${t.short_code} · ${t.name}` : item.id;
    },

    syncTraySelections() {
      const m = this.trayModel();
      const bats = this.trayBatteries();
      const tx = this.trayTx();

      const flightBats = bats.filter(b => (b.pack_role || 'flight') === 'flight');
      const rxBats = bats.filter(b => b.pack_role === 'rx');

      if (m) {
        this.selectedModelId = m.id;
        this.flightMins = m.default_flight_mins || 7;
        this.selectedTxId = tx ? tx.id : (m.default_transmitter_id || '');
        this.selectedRxBatId = rxBats[0]?.id || m.rx_battery_id || '';
        if (flightBats.length) {
          this.selectedBat1Id = flightBats[0].id;
          this.selectedBat2Id = flightBats[1]?.id || '';
        } else if (m.power_source === 'Electric') {
          const compat = this.sortedBatteries('flight', m)
            .filter(b => b.status === 'READY' && !b.active_fault && this.isBatteryCompatibleWithModel(b, m));
          this.selectedBat1Id = compat[0]?.id || '';
          this.selectedBat2Id = (m.packs_per_flight === 2 && compat[1]) ? compat[1].id : '';
        } else {
          this.selectedBat1Id = '';
          this.selectedBat2Id = '';
        }
      } else if (bats.length) {
        const b0 = bats[0];
        if (b0.pack_role === 'rx') {
          this.selectedRxBatId = b0.id;
          this.selectedBat1Id = '';
          const linkedMod = this.activeModels().find(x => x.rx_battery_id === b0.id || x.id === b0.last_model_id);
          this.selectedModelId = linkedMod?.id || '';
        } else {
          this.selectedBat1Id = flightBats[0]?.id || b0.id;
          this.selectedBat2Id = flightBats[1]?.id || '';
          const compat = this.compatibleModelsForPrimaryBat();
          const lastMod = b0.last_model_id ? this.activeModels().find(x => x.id === b0.last_model_id) : null;
          this.selectedModelId = lastMod?.id || compat[0]?.id || (this.activeModels()[0]?.id || '');
        }
        this.onModelChange(false);
        if (tx) this.selectedTxId = tx.id;
      } else if (tx) {
        this.selectedTxId = tx.id;
      }

      // Smart defaults for explicit 4-pill intent bar
      if (m) {
        this.scanIntent = 'flight';
        this.quickMaint.category = 'Airframe';
      } else if (bats.length && !tx) {
        this.scanIntent = 'battery';
        this.quickMaint.category = 'Battery / Pack';
      } else if (tx) {
        this.scanIntent = 'flight';
        this.quickMaint.category = 'Transmitter';
      }
    },

    onModelChange(autoPickBat = true) {
      const m = this.state.models.find(x => x.id === this.selectedModelId);
      if (!m) return;
      this.flightMins = m.default_flight_mins || 7;
      if (!this.trayTx() && m.default_transmitter_id) this.selectedTxId = m.default_transmitter_id;
      if (!this.trayBatteries().some(b => b.pack_role === 'rx')) {
        this.selectedRxBatId = m.rx_battery_id || '';
      }
      if (autoPickBat && !this.trayBatteries().length && m.power_source === 'Electric') {
        const compat = this.sortedBatteries('flight', m)
          .filter(b => b.status === 'READY' && !b.active_fault && this.isBatteryCompatibleWithModel(b, m));
        this.selectedBat1Id = compat[0]?.id || '';
        this.selectedBat2Id = (m.packs_per_flight === 2 && compat[1]) ? compat[1].id : '';
      }
    },

    setScanIntent(intent) {
      this.scanIntent = intent;
      if (intent === 'maintenance') {
        const target = this.quickTargetAsset();
        if (target?.asset_type === 'battery') this.quickMaint.category = 'Battery / Pack';
        else if (target?.asset_type === 'transmitter') this.quickMaint.category = 'Transmitter';
        else this.quickMaint.category = 'Airframe';
      }
    },

    isFlightMode() {
      return this.tray.length > 0 && this.scanIntent === 'flight';
    },

    isBatteryMode() {
      return this.tray.length > 0 && this.scanIntent === 'battery';
    },

    isMaintenanceMode() {
      return this.tray.length > 0 && this.scanIntent === 'maintenance';
    },

    isFaultMode() {
      return this.tray.length > 0 && this.scanIntent === 'fault';
    },

    quickTargetAsset() {
      const m = this.trayModel();
      if (m) return { asset_type: 'model', asset_id: m.id, label: `${m.short_code} — ${m.name}` };
      const b = this.trayBatteries()[0];
      if (b) return { asset_type: 'battery', asset_id: b.id, label: `${b.short_code} — ${b.label}` };
      const t = this.trayTx();
      if (t) return { asset_type: 'transmitter', asset_id: t.id, label: `${t.short_code} — ${t.name}` };
      return null;
    },

    primaryBattery() {
      const bats = this.trayBatteries();
      if (bats.length) return bats[0];
      if (this.selectedBat1Id) return this.state.batteries.find(b => b.id === this.selectedBat1Id) || null;
      if (this.selectedRxBatId) return this.state.batteries.find(b => b.id === this.selectedRxBatId) || null;
      return null;
    },

    parsedVoltage() {
      if (this.telemetryVoltage === '' || this.telemetryVoltage === null || this.telemetryVoltage === undefined) return null;
      const n = Number(this.telemetryVoltage);
      if (!Number.isFinite(n) || n <= 0) return null;
      return n;
    },

    parsedFinalSocPct() {
      if (this.telemetryFinalSocPct === '' || this.telemetryFinalSocPct === null || this.telemetryFinalSocPct === undefined) return null;
      const n = Number(this.telemetryFinalSocPct);
      if (!Number.isFinite(n)) return null;
      return Math.max(0, Math.min(100, Math.round(n)));
    },

    parsedMahUsed() {
      if (this.telemetryMahUsed === '' || this.telemetryMahUsed === null || this.telemetryMahUsed === undefined) return null;
      const n = Number(this.telemetryMahUsed);
      if (!Number.isFinite(n) || n < 0) return null;
      return Math.round(n);
    },

    flightVoltageText() {
      const volt = this.parsedVoltage();
      const b = this.primaryBattery();
      if (volt === null || !b || !b.cell_count) return '';
      const perCell = volt / b.cell_count;
      return `Per cell: ${perCell.toFixed(2)} V/cell${perCell < 3.70 ? ' ⚠️ Low' : ''}`;
    },

    voltageCurveEstimate() {
      const volt = this.parsedVoltage();
      const b = this.primaryBattery();
      if (volt === null || !b || !b.cell_count) return null;
      const perCell = volt / b.cell_count;
      const remainingPct = interpolateOcvSoc(b.chemistry, perCell);
      if (remainingPct === null) return null;
      const cap = b.capacity_mah > 0 ? b.capacity_mah : 0;
      const estMah = cap > 0 ? Math.round((cap * (100 - remainingPct)) / 100) : null;
      return { remainingPct, estMah };
    },

    finalSocPlaceholder() {
      const pct = this.parsedFinalSocPct();
      const mah = this.parsedMahUsed();
      const b = this.primaryBattery();
      const cap = (b && b.capacity_mah > 0) ? b.capacity_mah : 0;
      if (pct === null && mah !== null && cap > 0) {
        const estPct = Math.max(0, Math.min(100, Math.round(100 - (mah / cap) * 100)));
        return `~${estPct}`;
      }
      if (pct === null && mah === null) {
        const vEst = this.voltageCurveEstimate();
        if (vEst) return `~${vEst.remainingPct}`;
      }
      return 'e.g. 35';
    },

    mahUsedPlaceholder() {
      const pct = this.parsedFinalSocPct();
      const mah = this.parsedMahUsed();
      const b = this.primaryBattery();
      const cap = (b && b.capacity_mah > 0) ? b.capacity_mah : 0;
      if (mah === null && pct !== null && cap > 0) {
        const estMah = Math.round((cap * (100 - pct)) / 100);
        return `~${estMah}`;
      }
      if (mah === null && pct === null) {
        const vEst = this.voltageCurveEstimate();
        if (vEst && vEst.estMah !== null) return `~${vEst.estMah}`;
      }
      return 'e.g. 1650';
    },

    telemetrySummaryText() {
      const pct = this.parsedFinalSocPct();
      const mah = this.parsedMahUsed();
      const b = this.primaryBattery();
      const cap = (b && b.capacity_mah > 0) ? b.capacity_mah : 0;

      if (pct !== null && mah !== null) {
        let note = '';
        if (cap > 0) {
          const deviation = Math.abs(pct + (mah / cap) * 100 - 100);
          if (deviation > 10) {
            note = ` (differs >10% from ${cap} mAh nominal — both saved as entered)`;
          }
        }
        return `Remaining: ${pct}% · Drawn: ${mah} mAh${note}`;
      }
      if (mah !== null) {
        if (cap > 0) {
          const estPct = Math.max(0, Math.min(100, Math.round(100 - (mah / cap) * 100)));
          return `Drawn: ${mah} mAh · Est. remaining: ~${estPct}%`;
        }
        return `Drawn: ${mah} mAh`;
      }
      if (pct !== null) {
        if (cap > 0) {
          const estMah = Math.round((cap * (100 - pct)) / 100);
          return `Remaining: ${pct}% · Est. draw: ~${estMah} mAh`;
        }
        return `Remaining: ${pct}%`;
      }
      const vEst = this.voltageCurveEstimate();
      if (vEst) {
        if (vEst.estMah !== null) {
          return `Est. remaining: ~${vEst.remainingPct}% · Est. draw: ~${vEst.estMah} mAh`;
        }
        return `Est. remaining: ~${vEst.remainingPct}%`;
      }
      return '';
    },

    replacedPctText() {
      const bats = this.trayBatteries();
      const totalCap = bats.reduce((sum, b) => sum + (b.capacity_mah || 0), 0);
      if (!this.chargeMahReplaced || !totalCap) return '';
      const pct = Math.round((this.chargeMahReplaced / totalCap) * 100);
      return `Replaced: ${pct}% ${pct > 80 ? '⚠️ >80%' : ''}`;
    },

    batteryTargetLabel() {
      const bats = this.trayBatteries();
      if (!bats.length) return '';
      if (bats.length === 1) return `${bats[0].short_code} — ${bats[0].label}`;
      return `${bats.length} Packs (${bats.map(b => b.short_code).join(', ')})`;
    },

    faultedTargetBatteries() {
      return this.trayBatteries().filter(b => Boolean(b.active_fault));
    },

    batteryChargeBlockedByFault() {
      const faulted = this.faultedTargetBatteries();
      if (!faulted.length) return '';
      if (faulted.length === 1) {
        return `${faulted[0].short_code} has an active fault (${faulted[0].active_fault}). Mark it repaired before charging.`;
      }
      return `Faulted packs (${faulted.map(b => b.short_code).join(', ')}) must be repaired before charging.`;
    },

    chemMeta(chem) {
      const key = (chem || 'LiPo').trim().toUpperCase();
      return CHEM_VOLTAGES[key] || CHEM_VOLTAGES.LIPO;
    },

    sharedChemMeta() {
      const bats = this.trayBatteries();
      if (!bats.length) return null;
      const chems = new Set(bats.map(b => (b.chemistry || 'LiPo').trim().toUpperCase()));
      if (chems.size !== 1) return null;
      return this.chemMeta(bats[0].chemistry);
    },

    batteryChargeLabel() {
      const bats = this.trayBatteries();
      const meta = this.sharedChemMeta();
      const v = meta ? ` ${meta.full.toFixed(2)}V` : '';
      if (bats.length > 1) return `LOG FULL CHARGE${v} (${bats.length})`;
      return meta ? `LOG FULL CHARGE (${meta.full.toFixed(2)} V)` : 'LOG FULL CHARGE';
    },

    batteryStorageLabel() {
      const bats = this.trayBatteries();
      const meta = this.sharedChemMeta();
      const v = (meta && meta.storage != null) ? ` ${meta.storage.toFixed(2)}V` : '';
      if (bats.length > 1) return `LOG STORAGE${v} (${bats.length})`;
      return (meta && meta.storage != null) ? `LOG STORAGE (${meta.storage.toFixed(2)} V)` : 'LOG STORAGE';
    },

    allSelectedStatus(status) {
      const bats = this.trayBatteries();
      return bats.length > 0 && bats.every(b => b.status === status);
    },

    anySelectedNoStorage() {
      return this.trayBatteries().some(b => !this.chemMeta(b.chemistry).supportsStorage);
    },

    activeModel() {
      return this.trayModel() || this.state.models.find(m => m.id === this.selectedModelId) || null;
    },

    primaryPhoto() {
      return this.trayModel()?.photo_path || this.primaryBattery()?.photo_path || this.trayTx()?.photo_path || '';
    },

    workbenchTitle() {
      const m = this.trayModel();
      const b = this.trayBatteries()[0];
      const t = this.trayTx();
      if (m && b) return `${m.short_code} + ${b.short_code}`;
      if (m) return `${m.short_code} — ${m.name}`;
      if (b) return `${b.short_code} — ${b.label}`;
      if (t) return `${t.short_code} — ${t.name}`;
      return '';
    },

    workbenchSubtitle() {
      const m = this.trayModel();
      const b = this.trayBatteries()[0];
      const t = this.trayTx();
      if (m) return `${m.power_source} · ${m.total_flights} ${m.total_flights === 1 ? 'flight' : 'flights'} · ${(m.total_air_mins / 60).toFixed(1)} hrs`;
      if (b) return `${b.chemistry || 'LiPo'} ${b.cell_count}S ${b.capacity_mah}mAh · ${b.cycle_count} ${b.cycle_count === 1 ? 'cycle' : 'cycles'} ${b.pack_role !== 'flight' ? '· ' + (b.flights_since_charge || 0) + '/' + (b.max_flights_per_charge || 4) + ' sorties' : ''}`;
      if (t) return `${t.protocol} · ${t.total_hours} stick hrs`;
      return '';
    },

    needsFlightBattery() {
      const m = this.activeModel();
      const b = this.trayBatteries()[0];
      if (b && (b.pack_role || 'flight') === 'flight') return true;
      return !m || m.power_source === 'Electric';
    },

    needsSecondBattery() {
      const m = this.activeModel();
      return (m && m.packs_per_flight === 2) || this.trayBatteries().length >= 2 || Boolean(this.selectedBat2Id);
    },

    needsRxBattery() {
      const m = this.activeModel();
      const b = this.trayBatteries()[0];
      return Boolean((b && b.pack_role === 'rx') || (m && (m.power_source !== 'Electric' || m.rx_battery_id)));
    },

    flightButtonSubtitle() {
      const m = this.activeModel();
      const b1 = this.state.batteries.find(b => b.id === this.selectedBat1Id);
      const b2 = this.state.batteries.find(b => b.id === this.selectedBat2Id);
      const rx = this.state.batteries.find(b => b.id === this.selectedRxBatId);
      const parts = [m ? m.name : 'Unlisted Model'];
      if (b1 && this.needsFlightBattery()) parts.push(b1.short_code + (b2 ? '+' + b2.short_code : ''));
      if (rx && this.needsRxBattery()) parts.push('Rx:' + rx.short_code);
      const canLogTraining = Boolean(this.state.user && (this.isStaffRole() || this.state.user.in_training));
      if (this.isDualFlight && canLogTraining) {
        if (this.isStaffRole()) {
          const tObj = (this.trainingOverview?.trainees || []).find(t => t.id === this.dualTraineeId);
          const tName = tObj ? tObj.display_name : ((this.dualTraineeLabel || '').trim() || 'Guest / Trial');
          parts.push('Training: ' + tName);
        } else {
          const iObj = (this.state.instructors || []).find(i => i.id === this.dualInstructorId);
          parts.push('Training: ' + (iObj ? iObj.display_name : 'Supervised solo'));
        }
      }
      return parts.join(' · ');
    },

    isBatteryCompatibleWithModel(b, m) {
      if (!b || !m) return true;
      if (m.min_cells && b.cell_count < m.min_cells) return false;
      if (m.max_cells && b.cell_count > m.max_cells) return false;
      if (m.min_mah && b.capacity_mah < m.min_mah) return false;
      if (m.max_mah && b.capacity_mah > m.max_mah) return false;
      return true;
    },

    faultedCompatibleBatteryNote() {
      if (!this.isFlightMode() || !this.needsFlightBattery() || this.selectedBat1Id) return '';
      if (this.trayBatteries().some(b => (b.pack_role || 'flight') === 'flight')) return '';
      const m = this.activeModel();
      if (!m || m.power_source !== 'Electric') return '';
      const allCompat = this.activeBatteries()
        .filter(b => (b.pack_role || 'flight') === 'flight' && this.isBatteryCompatibleWithModel(b, m));
      const healthyReady = allCompat.filter(b => b.status === 'READY' && !b.active_fault);
      if (healthyReady.length > 0) return '';
      const faulted = allCompat.filter(b => Boolean(b.active_fault));
      if (!faulted.length) return '';
      if (faulted.length === 1) return `Compatible battery ${faulted[0].short_code} has an active fault`;
      return `Compatible batteries (${faulted.map(b => b.short_code).join(', ')}) have active faults`;
    },

    sortedBatteries(roleFilter = null, model = null) {
      return this.activeBatteries()
        .filter(b => !roleFilter || (b.pack_role || 'flight') === roleFilter)
        .sort((a, b) => {
          const aFault = a.active_fault ? 1 : 0;
          const bFault = b.active_fault ? 1 : 0;
          if (aFault !== bFault) return aFault - bFault;
          const aReady = a.status === 'READY' ? 0 : 1;
          const bReady = b.status === 'READY' ? 0 : 1;
          if (aReady !== bReady) return aReady - bReady;
          if (model) {
            const aFit = this.isBatteryCompatibleWithModel(a, model) ? 0 : 1;
            const bFit = this.isBatteryCompatibleWithModel(b, model) ? 0 : 1;
            if (aFit !== bFit) return aFit - bFit;
          }
          return (a.short_code || '').localeCompare(b.short_code || '');
        });
    },

    compatibleModelsForPrimaryBat() {
      const b = this.trayBatteries()[0];
      if (!b || (b.pack_role || 'flight') !== 'flight') return [];
      return this.activeModels().filter(m =>
        m.power_source === 'Electric' &&
        (!m.min_cells || b.cell_count >= m.min_cells) &&
        (!m.max_cells || b.cell_count <= m.max_cells) &&
        (!m.min_mah || b.capacity_mah >= m.min_mah) &&
        (!m.max_mah || b.capacity_mah <= m.max_mah)
      );
    },

    batchMismatchError() {
      if (!this.isBatteryMode()) return '';
      const bats = this.trayBatteries();
      if (bats.length < 2) return '';
      const cells = new Set(bats.map(b => b.cell_count));
      const chems = new Set(bats.map(b => (b.chemistry || 'LiPo').trim().toUpperCase()));
      if (cells.size > 1 || chems.size > 1) {
        const desc = bats.map(b => `${b.short_code} (${b.cell_count}S ${b.chemistry || 'LiPo'})`).join(', ');
        return `Unsafe parallel mix: ${desc}. Remove incompatible pack(s) before charging or discharging.`;
      }
      return '';
    },

    airworthinessStatus() {
      const reasons = [];
      let level = 'ok';
      const dueRules = Array.isArray(this.state.maintenance_rules) ? this.state.maintenance_rules : [];
      const checkedKeys = new Set();

      const checkAsset = (type, item, label) => {
        if (!item) return;
        const key = `${type}_${item.id}`;
        if (checkedKeys.has(key)) return;
        checkedKeys.add(key);

        if (item.active_fault) {
          level = 'danger';
          reasons.push(`${label}: Fault — ${item.active_fault}`);
        }
        for (const r of dueRules) {
          if (r.is_due && r.asset_type === type && r.asset_id === item.id) {
            if (level === 'ok') level = 'warn';
            reasons.push(`${label}: Maintenance due (${r.title}${r.due_reason ? ' · ' + r.due_reason : ''})`);
          }
        }
      };

      const m = this.activeModel();
      if (m) checkAsset('model', m, m.short_code || m.name);

      for (const b of this.trayBatteries()) {
        checkAsset('battery', b, b.short_code || b.label);
      }
      if (this.needsFlightBattery() && this.selectedBat1Id) {
        const b1 = this.state.batteries.find(x => x.id === this.selectedBat1Id);
        if (b1) checkAsset('battery', b1, b1.short_code || b1.label);
      }
      if (this.needsSecondBattery() && this.selectedBat2Id) {
        const b2 = this.state.batteries.find(x => x.id === this.selectedBat2Id);
        if (b2) checkAsset('battery', b2, b2.short_code || b2.label);
      }
      const rx = this.needsRxBattery() ? this.state.batteries.find(b => b.id === this.selectedRxBatId) : null;
      if (rx) {
        checkAsset('battery', rx, rx.short_code || rx.label);
        const sorties = rx.flights_since_charge || 0;
        const limit = rx.max_flights_per_charge || 4;
        if (sorties >= limit) {
          if (level === 'ok') level = 'warn';
          reasons.push(`Rx ${rx.short_code}: ${sorties}/${limit} sorties since charge`);
        }
      }

      const t = this.trayTx() || this.state.transmitters.find(x => x.id === this.selectedTxId);
      if (t) checkAsset('transmitter', t, t.short_code || t.name);

      return { level, reasons };
    },

    flightStateWarnings() {
      if (!this.isFlightMode()) return [];
      const warnings = [];
      const batIds = [];
      if (this.needsFlightBattery() && this.selectedBat1Id) batIds.push(this.selectedBat1Id);
      if (this.needsSecondBattery() && this.selectedBat2Id && !batIds.includes(this.selectedBat2Id)) batIds.push(this.selectedBat2Id);

      for (const bid of batIds) {
        const b = this.state.batteries.find(x => x.id === bid);
        if (!b || (b.pack_role || 'flight') !== 'flight') continue;
        if (b.status === 'DISCHARGED' || b.status === 'STORAGE') {
          const stV = this.chemMeta(b.chemistry).storage;
          warnings.push({
            batId: b.id,
            title: `${b.short_code} is ${b.status}`,
            detail: b.status === 'DISCHARGED'
              ? 'This pack was not logged as charged after its last flight.'
              : (stV != null ? `This pack is currently at storage voltage (${stV.toFixed(2)} V).` : 'This pack is currently in storage.'),
            dismissLabel: 'Dismiss (Log Missed Charge)'
          });
        }
      }

      const rx = this.needsRxBattery() ? this.state.batteries.find(b => b.id === this.selectedRxBatId) : null;
      if (rx) {
        const sorties = rx.flights_since_charge || 0;
        const limit = rx.max_flights_per_charge || 4;
        if (sorties >= limit) {
          warnings.push({
            rxId: rx.id,
            title: `Rx Pack ${rx.short_code} Charge Due (${sorties}/${limit} flights)`,
            detail: `${rx.label} has reached its configured flight limit since last charge.`,
            rxChargeNow: true
          });
        }
      }
      return warnings;
    },

    modelMismatchWarnings() {
      if (!this.isFlightMode()) return [];
      const m = this.activeModel();
      if (!m) return [];
      const warnings = [];
      const prefs = Array.isArray(m.preferred_battery_ids) ? m.preferred_battery_ids : [];
      const prefBats = prefs.map(id => this.state.batteries.find(b => b.id === id)).filter(Boolean);

      const batIds = [];
      if (this.needsFlightBattery() && this.selectedBat1Id) batIds.push(this.selectedBat1Id);
      if (this.needsSecondBattery() && this.selectedBat2Id && !batIds.includes(this.selectedBat2Id)) batIds.push(this.selectedBat2Id);

      for (const bid of batIds) {
        const b = this.state.batteries.find(x => x.id === bid);
        if (!b || (b.pack_role || 'flight') !== 'flight') continue;
        if (prefs.includes(b.id)) continue;
        if (this.dismissedModelMismatchKeys.includes(`${m.id}:${b.id}`)) continue;

        const cellOut = m.power_source === 'Electric' && ((m.min_cells && b.cell_count < m.min_cells) || (m.max_cells && b.cell_count > m.max_cells));
        const notPreferred = prefs.length > 0;
        const prefChemDiff = prefBats.length > 0 && !prefBats.some(p => (p.chemistry || 'LiPo').toUpperCase() === (b.chemistry || 'LiPo').toUpperCase() && p.cell_count === b.cell_count);

        if (cellOut || notPreferred || prefChemDiff) {
          const reasons = [];
          if (cellOut) reasons.push(`${b.cell_count}S outside ${m.min_cells || '?'}-${m.max_cells || '?'}S`);
          if (notPreferred) reasons.push('not in model preferred batteries');
          warnings.push({
            modelId: m.id,
            batId: b.id,
            title: `Model–Battery Mismatch (${b.short_code} → ${m.short_code})`,
            detail: `${b.short_code} (${b.cell_count}S ${b.chemistry || 'LiPo'}) is ${reasons.join(' and ')}.`
          });
        }
      }
      return warnings;
    },

    batteryStateWarnings() {
      if (!this.isBatteryMode()) return [];
      const warnings = [];
      for (const bat of this.trayBatteries()) {
        if (bat.status === 'READY') {
          warnings.push({
            batId: bat.id,
            title: `${bat.short_code} is already READY`,
            detail: 'Pack is already marked READY. Log a prior discharge before charging again.',
            dismissLabel: 'Dismiss (Log Prior Discharge)'
          });
        }
      }
      return warnings;
    },

    async silentLogMissedCharge(batId) {
      await this.postOrQueue({
        event_type: 'CHARGE',
        battery_ids: [batId],
        mah_replaced: null,
        cell_ir_mohms: '',
        override_note: 'Silent missed charge'
      });
      this.notify('Missed charge logged (READY)');
    },

    async silentLogPriorDischarge(batId) {
      await this.postOrQueue({
        event_type: 'DISCHARGE',
        battery_ids: [batId],
        override_note: 'Silent prior discharge'
      });
      this.notify('Prior discharge logged (DISCHARGED)');
    },

    async addPreferredAndDismiss(modelId, batId) {
      try {
        const res = await fetch(`/api/assets/models/${modelId}/preferred-batteries`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ battery_id: batId })
        });
        if (res.ok) {
          const data = await res.json();
          const m = this.state.models.find(x => x.id === modelId);
          if (m) m.preferred_battery_ids = data.preferred_battery_ids;
          await this.refreshState();
          this.notify('Added to model preferred batteries');
          return;
        }
      } catch (e) { /* Offline fallback */ }
      this.dismissModelMismatch(modelId, batId);
    },

    dismissModelMismatch(modelId, batId) {
      const key = `${modelId}:${batId}`;
      if (!this.dismissedModelMismatchKeys.includes(key)) {
        this.dismissedModelMismatchKeys.push(key);
      }
    },

    async postOrQueue(payload) {
      payload.timestamp = new Date().toISOString();
      try {
        const res = await fetch('/api/log', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (!res.ok) throw new Error('Server error');
        const data = await res.json();
        await this.refreshState();
        return data;
      } catch (e) {
        this.offlineQueue.push(payload);
        localStorage.setItem('rc_offline_queue', JSON.stringify(this.offlineQueue));
        this.notify('Saved offline — will sync automatically when online.');
        return { ok: true, offline: true, log_ids: [], alerts: [] };
      }
    },

    async flushQueue() {
      if (!this.offlineQueue.length) return;
      const remaining = [];
      for (const item of this.offlineQueue) {
        try {
          const res = await fetch('/api/log', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(item)
          });
          if (!res.ok) remaining.push(item);
        } catch (e) { remaining.push(item); }
      }
      this.offlineQueue = remaining;
      localStorage.setItem('rc_offline_queue', JSON.stringify(remaining));
      if (!remaining.length) { this.notify('Offline logs synced.'); await this.refreshState(); }
    },

    async executeFlight(overrideMode = null, overrideNote = '') {
      const batIds = [];
      if (this.needsFlightBattery() && this.selectedBat1Id) batIds.push(this.selectedBat1Id);
      if (this.needsSecondBattery() && this.selectedBat2Id && !batIds.includes(this.selectedBat2Id)) batIds.push(this.selectedBat2Id);
      const rxIds = (this.needsRxBattery() && this.selectedRxBatId) ? [this.selectedRxBatId] : [];

      const volt = this.parsedVoltage();
      const finalSoc = this.parsedFinalSocPct();
      const mahUsed = this.parsedMahUsed();
      const minsLogged = this.flightMins;

      const canLogTraining = Boolean(this.state.user && (this.isStaffRole() || this.state.user.in_training));
      const dualActive = Boolean(this.isDualFlight && canLogTraining);
      const staffDual = dualActive && this.isStaffRole();
      const traineeDual = dualActive && !this.isStaffRole();
      const res = await this.postOrQueue({
        event_type: 'FLIGHT',
        battery_ids: batIds,
        rx_battery_ids: rxIds,
        model_id: this.selectedModelId || null,
        transmitter_id: this.selectedTxId || null,
        location_name: this.detectedLocation,
        weather_summary: this.weatherPreview || '',
        flight_mins: minsLogged,
        end_voltage: volt,
        final_soc_pct: finalSoc,
        mah_used: mahUsed,
        mah_estimated: false,
        cell_ir_mohms: this.flightCellIr ? String(this.flightCellIr).trim() : '',
        override_mode: overrideMode,
        override_note: overrideNote,
        notes: this.flightNotes || '',
        is_dual: dualActive,
        instructor_id: traineeDual && this.dualInstructorId ? this.dualInstructorId : null,
        trainee_id: staffDual && this.dualTraineeId ? this.dualTraineeId : null,
        trainee_label: staffDual && !this.dualTraineeId ? (this.dualTraineeLabel || '').trim() : ''
      });

      const lastCfg = {
        model_id: this.selectedModelId || '',
        bat1_id: this.selectedBat1Id || '',
        bat2_id: this.selectedBat2Id || '',
        rx_bat_id: this.selectedRxBatId || '',
        tx_id: this.selectedTxId || '',
        flight_mins: minsLogged
      };
      this.lastFlightConfig = lastCfg;
      try {
        localStorage.setItem('rc_last_flight', JSON.stringify(lastCfg));
      } catch (e) {}

      if (res.alerts && res.alerts.length) {
        for (const al of res.alerts) {
          this.activeAlerts.push(al);
          this.pushSystemNotification((this.state?.club_name ? `${this.state.club_name} Flight Alert` : 'RC Flight Alert'), al);
        }
      }

      this.clearTray();
      this.notify(`Flight logged (${minsLogged} min)`);
    },

    repeatLastFlightLabel() {
      const cfg = this.lastFlightConfig;
      if (!cfg) return 'Repeat Last Flight';
      const m = this.state.models.find(x => x.id === cfg.model_id);
      const b1 = this.state.batteries.find(x => x.id === cfg.bat1_id);
      const parts = [m ? m.short_code : null, b1 ? b1.short_code : null].filter(Boolean);
      return parts.length ? `Repeat Last Flight (${parts.join(' + ')})` : 'Repeat Last Flight';
    },

    repeatLastFlight() {
      const cfg = this.lastFlightConfig;
      if (!cfg) return;
      this.clearTray();
      const hasModel = cfg.model_id && this.activeModels().some(m => m.id === cfg.model_id);
      const hasBat1 = cfg.bat1_id && this.activeBatteries().some(b => b.id === cfg.bat1_id);
      const hasBat2 = cfg.bat2_id && this.activeBatteries().some(b => b.id === cfg.bat2_id);
      const hasRx = cfg.rx_bat_id && this.activeBatteries().some(b => b.id === cfg.rx_bat_id);
      const hasTx = cfg.tx_id && this.activeTransmitters().some(t => t.id === cfg.tx_id);
      if (hasModel) this.tray.push({ type: 'model', id: cfg.model_id });
      if (hasBat1) this.tray.push({ type: 'battery', id: cfg.bat1_id });
      if (hasBat2) this.tray.push({ type: 'battery', id: cfg.bat2_id });
      if (hasRx && !this.tray.some(x => x.id === cfg.rx_bat_id)) {
        this.tray.push({ type: 'battery', id: cfg.rx_bat_id });
      }
      if (hasTx) this.tray.push({ type: 'transmitter', id: cfg.tx_id });
      this.syncTraySelections();
      if (hasModel) this.selectedModelId = cfg.model_id;
      if (hasBat1) this.selectedBat1Id = cfg.bat1_id;
      if (hasBat2) this.selectedBat2Id = cfg.bat2_id;
      if (hasRx) this.selectedRxBatId = cfg.rx_bat_id;
      if (hasTx) this.selectedTxId = cfg.tx_id;
      if (cfg.flight_mins) this.flightMins = cfg.flight_mins;
      this.scanIntent = 'flight';
    },

    async executeBatteryAction(ev) {
      if (this.batchMismatchError()) return;
      if (ev === 'CHARGE' && this.batteryChargeBlockedByFault()) return;
      const bats = this.trayBatteries();
      if (!bats.length) return;
      const ids = bats.map(b => b.id);
      await this.postOrQueue({
        event_type: ev,
        battery_ids: ids,
        mah_replaced: ev === 'DISCHARGE' ? null : (this.chargeMahReplaced || null),
        cell_ir_mohms: ev === 'DISCHARGE' ? '' : this.cellIrInput,
        notes: ids.length > 1 ? 'Batch charge/storage' : ''
      });
      this.chargeMahReplaced = null;
      this.cellIrInput = '';
      const label = ids.length === 1 ? bats[0].short_code : `${ids.length} packs`;
      this.notify(`${ev} logged for ${label}`);
    },

    async logRxChargeNow(rxId) {
      await this.postOrQueue({ event_type: 'CHARGE', battery_ids: [rxId] });
      this.notify('Rx pack charge logged');
    },

    async submitQuickMaintenance() {
      const target = this.quickTargetAsset();
      if (!target || !this.quickMaint.summary.trim()) return;
      await fetch('/api/maintenance/logs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          asset_type: target.asset_type,
          asset_id: target.asset_id,
          category: this.quickMaint.category,
          summary: this.quickMaint.summary.trim()
        })
      });
      this.quickMaint.summary = '';
      await this.refreshState();
      this.notify('Maintenance logged');
    },

    async submitQuickFault() {
      const target = this.quickTargetAsset();
      if (!target || !this.quickFault.summary.trim()) return;
      await fetch('/api/maintenance/logs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          asset_type: target.asset_type,
          asset_id: target.asset_id,
          category: 'Fault',
          summary: this.quickFault.summary.trim()
        })
      });
      this.quickFault.summary = '';
      await this.refreshState();
      this.notify('Fault reported');
    },

    selectedFaultyAssets() {
      const out = [];
      const seen = new Set();
      const pushAsset = (type, item, label) => {
        if (!item || !item.active_fault) return;
        const key = `${type}_${item.id}`;
        if (seen.has(key)) return;
        seen.add(key);
        out.push({
          type,
          id: item.id,
          label,
          fault: item.active_fault,
          is_club_asset: Boolean(item.is_club_asset)
        });
      };

      if (this.isFlightMode()) {
        const m = this.trayModel() || this.state.models.find(x => x.id === this.selectedModelId);
        if (m) pushAsset('model', m, `${m.short_code} · ${m.name}`);
        for (const b of this.trayBatteries()) pushAsset('battery', b, `${b.short_code} · ${b.label}`);
        const flightBatIds = [];
        if (this.needsFlightBattery() && this.selectedBat1Id) flightBatIds.push(this.selectedBat1Id);
        if (this.needsSecondBattery() && this.selectedBat2Id) flightBatIds.push(this.selectedBat2Id);
        if (this.needsRxBattery() && this.selectedRxBatId) flightBatIds.push(this.selectedRxBatId);
        for (const bid of flightBatIds) {
          const b = this.state.batteries.find(x => x.id === bid);
          if (b) pushAsset('battery', b, `${b.short_code} · ${b.label}`);
        }
        const t = this.trayTx() || this.state.transmitters.find(x => x.id === this.selectedTxId);
        if (t) pushAsset('transmitter', t, `${t.short_code} · ${t.name}`);
        return out;
      }

      if (this.isBatteryMode()) {
        for (const b of this.trayBatteries()) pushAsset('battery', b, `${b.short_code} · ${b.label}`);
        return out;
      }

      if (this.isMaintenanceMode() || this.isFaultMode()) {
        const target = this.quickTargetAsset();
        if (target) {
          const item = target.asset_type === 'model'
            ? this.state.models.find(x => x.id === target.asset_id)
            : (target.asset_type === 'battery'
              ? this.state.batteries.find(x => x.id === target.asset_id)
              : this.state.transmitters.find(x => x.id === target.asset_id));
          if (item) pushAsset(target.asset_type, item, target.label);
        }
        return out;
      }

      return out;
    },

    selectedDueMaintenanceRules() {
      const out = [];
      const seenRules = new Set();
      const collect = (type, item, label) => {
        if (!item) return;
        for (const r of this.assetDueRules(type, item.id)) {
          if (seenRules.has(r.id)) continue;
          seenRules.add(r.id);
          out.push({
            id: r.id,
            asset_type: type,
            asset_id: item.id,
            asset_label: label,
            title: r.title,
            due_reason: r.due_reason || r.progress_label || ''
          });
        }
      };
      const m = this.trayModel() || (this.isFlightMode() ? this.state.models.find(x => x.id === this.selectedModelId) : null);
      if (m) collect('model', m, `${m.short_code} · ${m.name}`);
      for (const b of this.trayBatteries()) collect('battery', b, `${b.short_code} · ${b.label}`);
      if (this.isFlightMode()) {
        for (const bid of [this.selectedBat1Id, this.selectedBat2Id, this.selectedRxBatId]) {
          const b = this.state.batteries.find(x => x.id === bid);
          if (b) collect('battery', b, `${b.short_code} · ${b.label}`);
        }
      }
      const t = this.trayTx() || (this.isFlightMode() ? this.state.transmitters.find(x => x.id === this.selectedTxId) : null);
      if (t) collect('transmitter', t, `${t.short_code} · ${t.name}`);
      return out;
    },

    targetAssetRules() {
      const target = this.quickTargetAsset();
      if (!target) return [];
      return this.assetRules(target.asset_type, target.asset_id);
    },

    assetRules(assetType, assetId) {
      if (!assetId) return [];
      return (this.state.maintenance_rules || [])
        .filter(r => r.asset_type === assetType && r.asset_id === assetId)
        .sort((a, b) => Number(Boolean(b.is_due)) - Number(Boolean(a.is_due)) || (b.progress_ratio || 0) - (a.progress_ratio || 0));
    },

    assetDueRules(assetType, assetId) {
      return this.assetRules(assetType, assetId).filter(r => r.is_due);
    },

    assetPrimaryRuleBadge(assetType, assetId) {
      const rules = this.assetRules(assetType, assetId);
      if (!rules.length) return null;
      const top = rules[0];
      if (top.is_due) {
        return {
          text: top.progress_label ? `Service due · ${top.progress_label}` : 'Service due',
          cls: 'badge-due'
        };
      }
      if (top.is_near_due && top.progress_label) {
        return { text: top.progress_label, cls: 'badge-near-due' };
      }
      if (top.progress_label) {
        return { text: top.progress_label, cls: 'badge-maint-ok' };
      }
      return null;
    },

    ruleThresholdText(r, countUnit = 'flights') {
      const parts = [];
      if (r.interval_flights) parts.push(`Every ${r.interval_flights} ${countUnit}`);
      if (r.interval_hours) parts.push(`Every ${r.interval_hours} hrs`);
      if (r.interval_days) parts.push(`Every ${r.interval_days} days`);
      return parts.join(' · ') || 'Scheduled check';
    },

    assetMaintLogs(assetType, assetId) {
      if (!assetId) return [];
      return (this.state.maintenance_logs || []).filter(ml => ml.asset_type === assetType && ml.asset_id === assetId);
    },

    assetNeedsAttention(assetType, item) {
      if (!item || item.archived) return false;
      if (item.active_fault) return true;
      if (this.assetDueRules(assetType, item.id).length > 0) return true;
      if (assetType === 'battery') {
        if (this.isOver48hFullCharge(item)) return true;
        if ((item.pack_role === 'rx' || item.pack_role === 'tx') && (item.flights_since_charge || 0) >= (item.max_flights_per_charge || 4)) {
          return true;
        }
      }
      return false;
    },

    allFaultyAssets() {
      const out = [];
      for (const m of this.activeModels()) {
        if (m.active_fault) out.push({ type: 'model', id: m.id, label: `${m.short_code} · ${m.name}`, fault: m.active_fault });
      }
      for (const b of this.activeBatteries()) {
        if (b.active_fault) out.push({ type: 'battery', id: b.id, label: `${b.short_code} · ${b.label}`, fault: b.active_fault });
      }
      for (const t of this.activeTransmitters()) {
        if (t.active_fault) out.push({ type: 'transmitter', id: t.id, label: `${t.short_code} · ${t.name}`, fault: t.active_fault });
      }
      return out;
    },

    async clearAssetFault(assetType, assetId) {
      const res = await fetch(`/api/assets/${assetType}/${assetId}/clear-fault`, { method: 'POST' });
      if (!res.ok) return alert('Unable to mark fault repaired');
      await this.refreshState();
      await this.loadAnalytics();
      this.notify('Fault marked repaired');
    },

    async retireFleetAsset(assetType, item) {
      const label = item.short_code ? `${item.short_code} (${item.name || item.label || ''})` : (item.name || item.label || 'item');
      const reason = prompt(`Retire or delete ${label}?\nItems with log history will be archived; unused items will be deleted.\n\nOptional retirement reason (leave blank if none):`, '');
      if (reason === null) return;
      const res = await fetch(`/api/fleet/${assetType}/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ retire_reason: reason.trim() })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to retire item');
      this.tray = this.tray.filter(x => !(x.type === assetType && x.id === item.id));
      await this.refreshState();
      this.notify(data.archived ? `Retired ${item.short_code || label} (log history preserved)` : `Deleted ${item.short_code || label}`);
    },

    async restoreFleetAsset(assetType, item) {
      const res = await fetch(`/api/fleet/${assetType}/${encodeURIComponent(item.id)}/restore`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to restore item');
      await this.refreshState();
      this.notify(`Restored ${item.short_code || item.name || item.label || 'item'}`);
    },

    _matchesTerms(q, hay) {
      const terms = (q || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
      if (!terms.length) return true;
      const text = hay.toLowerCase();
      return terms.every(t => text.includes(t));
    },

    filteredBatteries() {
      return this.state.batteries.filter((b) => {
        if (!this.showRetired && b.archived) return false;
        if (this.batFilter === 'ready' && b.status !== 'READY') return false;
        if (this.batFilter === 'needs_charge' && b.status !== 'DISCHARGED' && b.status !== 'FLOWN') return false;
        if (this.batFilter === 'storage' && b.status !== 'STORAGE') return false;
        if (this.batFilter === 'faults' && !this.assetNeedsAttention('battery', b)) return false;
        const cells = b.cell_count ? `${b.cell_count}s ${b.cell_count}s${b.parallel_count > 1 ? b.parallel_count + 'p' : ''}` : '';
        const cap = b.capacity_mah ? `${b.capacity_mah} ${b.capacity_mah}mah` : '';
        const hay = `${b.short_code || ''} ${b.label || ''} ${b.chemistry || ''} ${cells} ${cap} ${b.pack_role || 'flight'} ${b.status || ''} ${b.active_fault || ''} ${b.retire_reason || ''}`;
        return this._matchesTerms(this.batSearch, hay);
      });
    },

    filteredModels() {
      return this.state.models.filter((m) => {
        if (!this.showRetired && m.archived) return false;
        if (this.modFilter === 'electric' && m.power_source !== 'Electric') return false;
        if (this.modFilter === 'ic' && !['Glow', 'Petrol', 'Turbine'].includes(m.power_source)) return false;
        if (this.modFilter === 'glider' && m.model_type !== 'Glider' && m.power_source !== 'None') return false;
        if (this.modFilter === 'faults' && !this.assetNeedsAttention('model', m)) return false;
        let cellTags = '';
        if (m.min_cells) {
          const hi = m.max_cells && m.max_cells >= m.min_cells ? m.max_cells : m.min_cells;
          for (let c = m.min_cells; c <= hi; c++) cellTags += ` ${c}s`;
        }
        const mahTags = `${m.min_mah || ''} ${m.max_mah || ''}`;
        const hay = `${m.short_code || ''} ${m.name || ''} ${m.model_type || ''} ${m.power_source || ''} ${cellTags} ${mahTags} ${m.active_fault || ''} ${m.retire_reason || ''}`;
        return this._matchesTerms(this.modSearch, hay);
      });
    },

    filteredTransmitters() {
      return this.state.transmitters.filter((t) => {
        if (!this.showRetired && t.archived) return false;
        if (this.txFilter === 'faults' && !this.assetNeedsAttention('transmitter', t)) return false;
        const hay = `${t.short_code || ''} ${t.name || ''} ${t.protocol || ''} ${t.active_fault || ''} ${t.retire_reason || ''}`;
        return this._matchesTerms(this.txSearch, hay);
      });
    },

    filteredLocations() {
      return this.state.locations.filter((loc) => {
        if (!this.showRetired && loc.archived) return false;
        const hay = `${loc.name || ''} ${loc.radius_meters || ''}m`;
        return this._matchesTerms(this.siteSearch, hay);
      });
    },

    isOver48hFullCharge(b) {
      if (!b || b.archived || b.status !== 'READY' || !b.status_updated_at) return false;
      const chem = (b.chemistry || 'LiPo').trim().toUpperCase();
      if (chem !== 'LIPO' && chem !== 'LIHV') return false;
      const ts = new Date(b.status_updated_at).getTime();
      if (Number.isNaN(ts)) return false;
      return (Date.now() - ts) > 48 * 3600 * 1000;
    },

    fleetDischargedCount() {
      return this.activeBatteries().filter(b => b.status === 'DISCHARGED' || b.status === 'FLOWN').length;
    },

    fleetFaultCount(kind) {
      const list = this.state[kind] || [];
      return list.filter(x => !x.archived && Boolean(x.active_fault)).length;
    },

    fleetDueCount(kind) {
      const singular = kind === 'batteries' ? 'battery' : (kind === 'models' ? 'model' : 'transmitter');
      const list = this.state[kind] || [];
      return list.filter(x => !x.archived && this.assetDueRules(singular, x.id).length > 0).length;
    },

    async installPwa() {
      if (!this.deferredInstallPrompt) return;
      this.deferredInstallPrompt.prompt();
      const choice = await this.deferredInstallPrompt.userChoice;
      this.deferredInstallPrompt = null;
      if (choice?.outcome === 'accepted') this.isStandalone = true;
    },

    stopScanner() {
      this.scannerOpen = false;
      if (this.scanTimer) {
        clearInterval(this.scanTimer);
        this.scanTimer = null;
      }
      if (this.videoStream) {
        this.videoStream.getTracks().forEach(t => t.stop());
        this.videoStream = null;
      }
      const video = document.getElementById('qrVideo');
      if (video && video.srcObject) video.srcObject = null;
    },

    async toggleScanner() {
      if (this.scannerOpen) {
        this.stopScanner();
        return;
      }
      this.scannerOpen = true;
      const hasNative = 'BarcodeDetector' in window;
      const hasJsQr = typeof window.jsQR === 'function';
      if (!hasNative && !hasJsQr) {
        this.scannerStatus = 'In-app camera QR detector unavailable in this browser — use your phone camera or dropdowns.';
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        if (!this.scannerOpen || this.tab !== 'scan' || document.hidden) {
          stream.getTracks().forEach(t => t.stop());
          return;
        }
        this.videoStream = stream;
        const video = document.getElementById('qrVideo');
        video.srcObject = this.videoStream;
        this.scannerStatus = 'Point camera at any B01, M01, or T01 sticker...';

        const handleDecoded = (rawValue) => {
          const m = rawValue.match(/\/([BMT]\d{2,3})$/i);
          if (m) {
            const code = m[1].toUpperCase();
            const before = this.tray.length;
            this.resolveScannedCode(code);
            if (this.tray.length > before && navigator.vibrate) navigator.vibrate(60);
          }
        };

        if (hasNative) {
          const detector = new BarcodeDetector({ formats: ['qr_code'] });
          this.scanTimer = setInterval(async () => {
            if (video.readyState < 2) return;
            const codes = await detector.detect(video);
            for (const c of codes) {
              handleDecoded(c.rawValue);
            }
          }, 400);
        } else {
          const canvas = document.createElement('canvas');
          const ctx = canvas.getContext('2d', { willReadFrequently: true });
          this.scanTimer = setInterval(() => {
            if (video.readyState < 2 || !video.videoWidth) return;
            const scale = video.videoWidth > 640 ? 640 / video.videoWidth : 1;
            canvas.width = Math.round(video.videoWidth * scale);
            canvas.height = Math.round(video.videoHeight * scale);
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
            const code = window.jsQR(img.data, img.width, img.height, { inversionAttempts: 'dontInvert' });
            if (code && code.data) handleDecoded(code.data);
          }, 400);
        }
      } catch (e) {
        this.scannerStatus = 'Camera permission denied — use dropdowns below.';
      }
    },

    toggleAutoScan() {
      this.autoScan = !this.autoScan;
      localStorage.setItem('rc_auto_scan', this.autoScan ? '1' : '0');
    },

    async fetchWeatherPreview(loc) {
      const name = (loc || '').trim();
      if (!name || !this.online) {
        this.weatherPreview = '';
        return;
      }
      const cached = this.weatherCache[name];
      if (cached && (Date.now() - cached.ts) < 20 * 60 * 1000) {
        this.weatherPreview = cached.summary;
        return;
      }
      try {
        const res = await fetch(`/api/weather?location_name=${encodeURIComponent(name)}`);
        if (!res.ok) return;
        const data = await res.json();
        const summary = data.weather_summary || '';
        this.weatherCache[name] = { ts: Date.now(), summary };
        if (this.detectedLocation === name) this.weatherPreview = summary;
      } catch (e) {}
    },

    detectGeofence() {
      const sites = this.activeLocations();
      if (!('geolocation' in navigator) || !sites.length) return;
      navigator.geolocation.getCurrentPosition((pos) => {
        const { latitude: lat1, longitude: lon1 } = pos.coords;
        for (const site of sites) {
          const R = 6371000;
          const dLat = (site.latitude - lat1) * Math.PI / 180;
          const dLon = (site.longitude - lon1) * Math.PI / 180;
          const a = Math.sin(dLat/2)**2 + Math.cos(lat1*Math.PI/180)*Math.cos(site.latitude*Math.PI/180)*Math.sin(dLon/2)**2;
          const dist = R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
          if (dist <= site.radius_meters) {
            this.detectedLocation = site.name;
            this.fetchWeatherPreview(site.name);
            break;
          }
        }
      }, () => {}, { maximumAge: 300000, timeout: 4000 });
    },

    resetLocForm() {
      this.locForm = { name: '', radius_meters: 400, latitude: '', longitude: '', is_club_asset: false };
    },

    toggleAddSite() {
      const opening = !this.showAddSite;
      this.resetLocForm();
      this.showAddSite = opening;
      if (opening) {
        this.showEditSite = false;
        this.fleetSections.sites = true;
      }
    },

    fillAddSiteGps() {
      if (!('geolocation' in navigator)) return alert('Geolocation is not supported on this device.');
      this.gpsUpdating = true;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          this.locForm.latitude = Number(pos.coords.latitude.toFixed(6));
          this.locForm.longitude = Number(pos.coords.longitude.toFixed(6));
          this.gpsUpdating = false;
          this.notify('Coordinates filled from current GPS');
        },
        (err) => {
          this.gpsUpdating = false;
          alert(err?.message ? `Unable to read GPS: ${err.message}` : 'Unable to read current GPS location.');
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
      );
    },

    async saveNewSite() {
      const name = (this.locForm.name || '').trim();
      if (!name) return alert('Please enter a flying site name.');
      const lat = Number(this.locForm.latitude);
      const lon = Number(this.locForm.longitude);
      if (this.locForm.latitude === '' || this.locForm.latitude === null || !Number.isFinite(lat) || lat < -90 || lat > 90) {
        return alert('Please enter a valid latitude or click "Use Current GPS".');
      }
      if (this.locForm.longitude === '' || this.locForm.longitude === null || !Number.isFinite(lon) || lon < -180 || lon > 180) {
        return alert('Please enter a valid longitude or click "Use Current GPS".');
      }
      const radius_meters = Math.max(50, Math.min(10000, Number(this.locForm.radius_meters || 400)));
      const res = await fetch('/api/assets/locations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          latitude: lat,
          longitude: lon,
          radius_meters,
          is_club_asset: Boolean(this.locForm.is_club_asset)
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to save flying site');
      this.resetLocForm();
      this.showAddSite = false;
      await this.refreshState();
      this.detectGeofence();
      this.notify('Flying site saved');
    },

    canManageLocation(loc) {
      if (!loc || !this.state.user) return false;
      if (loc.is_club_asset) return this.isStaffRole();
      return loc.owner_id === this.state.user.id;
    },

    openEditSite(loc) {
      this.showAddSite = false;
      this.editSite = {
        id: loc.id,
        name: loc.name || '',
        radius_m: Number(loc.radius_meters || 400),
        lat: Number(loc.latitude || 0),
        lon: Number(loc.longitude || 0),
        is_club_asset: Boolean(loc.is_club_asset)
      };
      this.showEditSite = true;
      this.fleetSections.sites = true;
    },

    updateSiteGps() {
      if (!('geolocation' in navigator)) return alert('Geolocation is not supported on this device.');
      this.gpsUpdating = true;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          this.editSite.lat = Number(pos.coords.latitude.toFixed(6));
          this.editSite.lon = Number(pos.coords.longitude.toFixed(6));
          this.gpsUpdating = false;
          this.notify('Coordinates updated from current GPS');
        },
        (err) => {
          this.gpsUpdating = false;
          alert(err?.message ? `Unable to read GPS: ${err.message}` : 'Unable to read current GPS location.');
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
      );
    },

    async saveSiteEdit() {
      const name = (this.editSite.name || '').trim();
      if (!name) return alert('Please enter a flying site name.');
      const body = {
        name,
        lat: Number(this.editSite.lat),
        lon: Number(this.editSite.lon),
        radius_m: Math.max(50, Math.min(10000, Number(this.editSite.radius_m || 400)))
      };
      if (this.state.user?.role === 'admin') {
        body.is_club_asset = Boolean(this.editSite.is_club_asset);
      }
      const res = await fetch(`/api/locations/${encodeURIComponent(this.editSite.id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to update flying site');
      this.showEditSite = false;
      await this.refreshState();
      this.detectGeofence();
      this.notify('Flying site updated');
    },

    async archiveSite(loc) {
      if (!confirm(`Archive or delete flying site "${loc.name}"?\nSites referenced in flight logs will be archived; unused sites will be deleted.`)) return;
      const res = await fetch(`/api/locations/${encodeURIComponent(loc.id)}`, { method: 'DELETE' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to archive flying site');
      if (this.showEditSite && this.editSite.id === loc.id) this.showEditSite = false;
      await this.refreshState();
      this.notify(data.archived ? `Archived "${loc.name}" (log history preserved)` : `Deleted "${loc.name}"`);
    },

    async restoreSite(loc) {
      const res = await fetch(`/api/locations/${encodeURIComponent(loc.id)}/restore`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to restore flying site');
      await this.refreshState();
      this.notify(`Restored "${loc.name}"`);
    },

    async uploadAssetPhoto(event, targetObj) {
      const file = event.target.files?.[0];
      if (!file) return;
      try {
        const img = await createImageBitmap(file);
        const scale = Math.min(1, 1024 / Math.max(img.width, img.height));
        const canvas = document.createElement('canvas');
        canvas.width = Math.round(img.width * scale);
        canvas.height = Math.round(img.height * scale);
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise(res => canvas.toBlob(res, 'image/jpeg', 0.82));
        const fd = new FormData();
        fd.append('file', blob, 'photo.jpg');
        const res = await fetch('/api/upload-photo', { method: 'POST', body: fd });
        if (res.ok) {
          const data = await res.json();
          targetObj.photo_path = data.photo_path;
          this.notify('Photo attached (EXIF stripped)');
        }
      } finally {
        this.clearPhotoInputs();
      }
    },

    nextFreeClubCode(kind) {
      const prefix = kind === 'batteries' ? 'B' : (kind === 'models' ? 'M' : 'T');
      const items = this.state?.[kind] || [];
      const used = new Set(items.map((x) => (x.short_code || '').trim().toUpperCase()));
      for (let n = 901; n <= 999; n++) {
        const candidate = `${prefix}${n}`;
        if (!used.has(candidate)) return candidate;
      }
      if (!used.has(`${prefix}900`)) return `${prefix}900`;
      return `${prefix}901`;
    },

    onClubAssetToggle(kind, obj) {
      if (!obj || obj.id || !obj.is_club_asset) return;
      const code = (obj.short_code || '').trim().toUpperCase();
      const match = code.match(/^[BMT](\d{2,3})$/);
      const num = match ? Number(match[1]) : NaN;
      if (!code || !Number.isFinite(num) || num < 900 || num > 999) {
        obj.short_code = this.nextFreeClubCode(kind);
      }
    },

    async saveAsset(kind, obj) {
      const res = await fetch(`/api/assets/${kind}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(obj)
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        alert(err.detail || 'Check QR code format (e.g. B01, M01, T01)');
        return false;
      }
      await this.refreshState();
      this.notify('Saved');
      return true;
    },

    stickerPdfUrl() {
      const r = this.stickerRanges;
      const params = new URLSearchParams({
        bat_start: r.bat_start || 1,
        bat_end: r.bat_end || 50,
        mod_start: r.mod_start || 1,
        mod_end: r.mod_end || 30,
        tx_start: r.tx_start || 1,
        tx_end: r.tx_end || 10,
      });
      return `/api/stickers.pdf?${params.toString()}`;
 },

 async downloadStickerPdf() {
   try {
     const res = await fetch(this.stickerPdfUrl(), { credentials: 'same-origin' });
     if (!res.ok) {
       const err = await res.json().catch(() => ({}));
       return this.notify(err.detail || `Sticker PDF failed (${res.status})`);
     }
     const blob = await res.blob();
     const url = URL.createObjectURL(blob);
     const a = document.createElement('a');
     a.href = url;
     a.download = 'rc-qr-stickers-15mm.pdf';
     document.body.appendChild(a);
     a.click();
     a.remove();
     setTimeout(() => URL.revokeObjectURL(url), 5000);
     this.notify('Sticker PDF downloaded');
   } catch (e) {
     this.notify('Offline or network error downloading stickers');
   }
 },

    nextStickerBatch() {
      const start = Math.min(999, Number(this.stickerRanges.bat_start || 1) + 50);
      const end = Math.min(999, start + 49);
      this.stickerRanges.bat_start = start;
      this.stickerRanges.bat_end = end;
    },

    async addAssetRule(assetType, assetId) {
      const title = (this.assetRuleForm.title || '').trim();
      const flights = this.assetRuleForm.interval_flights ? Number(this.assetRuleForm.interval_flights) : null;
      const hours = this.assetRuleForm.interval_hours ? Number(this.assetRuleForm.interval_hours) : null;
      const days = this.assetRuleForm.interval_days ? Number(this.assetRuleForm.interval_days) : null;
      if (!title) return alert('Please enter a check title.');
      if (!flights && !hours && !days) return alert('Set at least one interval threshold (flights/cycles, hours, or days).');
      const res = await fetch('/api/maintenance/rules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          asset_type: assetType,
          asset_id: assetId,
          title,
          interval_flights: flights,
          interval_hours: hours,
          interval_days: days
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return alert(data.detail || 'Unable to save maintenance interval');
      this.assetRuleForm = { title: '', interval_flights: null, interval_hours: null, interval_days: null };
      this.showAssetRuleForm = false;
      await this.refreshState();
      this.notify('Maintenance interval added');
    },

    async markRuleDone(ruleId) {
      const res = await fetch(`/api/maintenance/rules/${ruleId}/done`, { method: 'POST' });
      if (!res.ok) return alert('Unable to mark check complete');
      await this.refreshState();
      this.notify('Check marked complete');
    },

    async deleteRule(ruleId) {
      if (!confirm('Remove this scheduled maintenance interval?')) return;
      const res = await fetch(`/api/maintenance/rules/${ruleId}`, { method: 'DELETE' });
      if (!res.ok) return alert('Unable to remove interval');
      await this.refreshState();
      this.notify('Maintenance interval removed');
    },

    async addAssetServiceLog(assetType, assetId) {
      const summary = (this.assetServiceForm.summary || '').trim();
      if (!summary) return alert('Please enter a service summary.');
      const category = this.assetServiceForm.category || 'General';
      const res = await fetch('/api/maintenance/logs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          asset_type: assetType,
          asset_id: assetId,
          category,
          summary
        })
      });
      if (!res.ok) return alert('Unable to record service entry');
      this.assetServiceForm.summary = '';
      this.showAssetServiceForm = false;
      await this.refreshState();
      if (category.toLowerCase() === 'fault') {
        if (assetType === 'battery' && this.newBat.id === assetId) this.newBat.active_fault = summary;
        if (assetType === 'model' && this.newMod.id === assetId) this.newMod.active_fault = summary;
        if (assetType === 'transmitter' && this.newTx.id === assetId) this.newTx.active_fault = summary;
      }
      this.notify(category.toLowerCase() === 'fault' ? 'Fault reported' : 'Service entry recorded');
    },

    async createPairLink() {
      const res = await fetch('/api/pair-device', { method: 'POST' });
      if (res.ok) this.pairUrl = (await res.json()).pair_url;
    },

    async revokeSession(prefix) {
      await fetch(`/api/sessions/${prefix}`, { method: 'DELETE' });
      await this.refreshState();
      this.notify('Device signed out');
    },

    isInviteExpired(inv) {
      if (!inv) return false;
      if (inv.is_expired) return true;
      if (!inv.expires_at) return false;
      const ms = new Date(inv.expires_at).getTime();
      return Number.isFinite(ms) && ms <= Date.now();
    },

    formatInviteValidity(inv) {
      if (!inv || !inv.expires_at) return 'Never expires';
      const diffMs = new Date(inv.expires_at).getTime() - Date.now();
      if (!Number.isFinite(diffMs) || diffMs <= 0) return 'Expired';
      const mins = Math.ceil(diffMs / 60000);
      if (mins < 60) return `Expires in ${mins}m`;
      const hrs = Math.floor(mins / 60);
      if (hrs < 24) return `Expires in ${hrs}h`;
      const days = Math.floor(hrs / 24);
      const remHrs = hrs % 24;
      return remHrs > 0 ? `Expires in ${days}d ${remHrs}h` : `Expires in ${days}d`;
    },

    async generateInvite() {
      const expires_hours = this.inviteExpiresHours ? Number(this.inviteExpiresHours) : null;
      const res = await fetch('/api/invites', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: this.inviteLabel, role: this.inviteRole, expires_hours })
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        return alert(data.detail || 'Unable to create invite');
      }
      this.generatedInvite = (await res.json()).invite_url;
      await this.loadPendingInvites();
    },

    async loadPendingInvites() {
      const res = await fetch('/api/invites');
      if (res.ok) this.pendingInvites = (await res.json()).invites || [];
    },

    async reissueInvite(inv) {
      const res = await fetch(`/api/invites/${inv.token_hash}/reissue`, { method: 'POST' });
      if (!res.ok) return alert('Unable to reissue invite');
      const data = await res.json();
      this.generatedInvite = data.invite_url;
      await this.copyText(data.invite_url, 'New invite link copied');
      await this.loadPendingInvites();
    },

    async cancelInvite(inv) {
      if (!confirm(`Cancel pending invite${inv.label ? ' for ' + inv.label : ''}?`)) return;
      const res = await fetch(`/api/invites/${inv.token_hash}`, { method: 'DELETE' });
      if (!res.ok) return alert('Unable to cancel invite');
      await this.loadPendingInvites();
      this.notify('Invite cancelled');
    },

    async reissueUserLink(u) {
      const res = await fetch(`/api/admin/users/${u.id}/reissue-link`, { method: 'POST' });
      if (!res.ok) return alert('Unable to create member link');
      const data = await res.json();
      this.reissuedUserLink = data.invite_url;
      this.reissuedUserName = u.display_name;
      await this.copyText(data.invite_url, `Login link copied for ${u.display_name}`);
      await this.loadPendingInvites();
    },

    async shareLink(url, title = 'RC Logger Link') {
      if (!url) return;
      if (navigator.share) {
        try {
          await navigator.share({ title, url });
          return;
        } catch (e) {}
      }
      await this.copyText(url, 'Link copied');
    },

    async loadAdminSupport() {
      const res = await fetch('/api/admin/support');
      if (res.ok) this.supportRequests = (await res.json()).requests || [];
    },

    async resolveSupport(req) {
      const res = await fetch(`/api/admin/support/${req.id}/resolve`, { method: 'POST' });
      if (!res.ok) return alert('Unable to mark resolved');
      await this.loadAdminSupport();
      this.notify('Support request marked resolved');
    },

    async submitSupportRequest() {
      const msg = (this.supportForm.message || '').trim();
      if (msg.length < 10 || msg.length > 2000) {
        return alert('Please enter a message between 10 and 2000 characters.');
      }
      this.supportSubmitting = true;
      try {
        const res = await fetch('/api/support', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ category: this.supportForm.category, message: msg })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) return alert(data.detail || 'Unable to submit request');
        this.supportForm.message = '';
        this.notify('Request submitted — thank you');
      } finally {
        this.supportSubmitting = false;
      }
    },

    formatAge(iso) {
      if (!iso) return '';
      const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
      if (mins < 60) return `${mins}m ago`;
      const hrs = Math.floor(mins / 60);
      if (hrs < 24) return `${hrs}h ago`;
      return `${Math.floor(hrs / 24)}d ago`;
    },

    formatLogDateTime(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso);
      return d.toLocaleString('en-GB', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false
      });
    },

    eventBadgeClass(evType) {
      const ev = (evType || '').toUpperCase();
      if (ev === 'FLIGHT') return 'ev-flight';
      if (ev === 'CHARGE') return 'ev-charge';
      if (ev === 'STORAGE') return 'ev-storage';
      if (ev === 'DISCHARGE') return 'ev-discharge';
      if (ev === 'FAULT') return 'ev-fault';
      if (ev === 'MAINTENANCE' || ev === 'REPAIR') return 'ev-maint';
      return 'ev-discharge';
    },

    eventBadgeLabel(evType) {
      const ev = (evType || '').toUpperCase();
      if (ev === 'MAINTENANCE') return 'MAINT';
      if (ev === 'IR_CHECK') return 'IR CHECK';
      return ev || 'LOG';
    },

    formatOverrideTag(note) {
      const raw = (note || '').trim();
      if (!raw) return '';
      const low = raw.toLowerCase();
      if (low === 'silent missed charge') return 'Auto-logged charge';
      if (low === 'silent prior discharge') return 'Auto-logged prior flight';
      return raw;
    },

    activityAssetLabel(l) {
      if (!l) return '';
      if (l.bat_code && l.model_name) return `${l.bat_code} → ${l.model_name}`;
      if (l.bat_code) return l.bat_code;
      if (l.model_name) return l.model_code ? `${l.model_code} · ${l.model_name}` : l.model_name;
      if (l.tx_code || l.tx_name) return [l.tx_code, l.tx_name].filter(Boolean).join(' · ');
      return '';
    },

    async loadAnalytics() {
      try {
        const res = await fetch('/api/analytics');
        if (res.ok) this.analytics = await res.json();
      } catch (e) {}
    },

    filteredLogs() {
      const ev = (this.logFilterEvent || 'ALL').toUpperCase();
      const q = (this.logFilterAsset || '').trim().toLowerCase();
      return (this.state.logs || [])
        .filter((l) => {
          if (ev !== 'ALL' && (l.event_type || '').toUpperCase() !== ev) return false;
          if (q) {
            const hay = `${l.model_code || ''} ${l.model_name || ''} ${l.bat_code || ''} ${l.tx_code || ''} ${l.tx_name || ''} ${l.notes || ''} ${l.location_name || ''} ${l.weather_summary || ''} ${l.override_note || ''}`.toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        })
        .slice(0, 50);
    },

    svgSparkline(values, strokeColor = '#38bdf8') {
      if (!Array.isArray(values) || values.length < 2) return '';
      const nums = values.map(Number).filter(v => Number.isFinite(v));
      if (nums.length < 2) return '';
      const w = 96;
      const h = 24;
      const pad = 3;
      const min = Math.min(...nums);
      const max = Math.max(...nums);
      const span = max - min || 1;
      const pts = nums.map((v, i) => {
        const x = pad + (i / (nums.length - 1)) * (w - pad * 2);
        const y = pad + (1 - (v - min) / span) * (h - pad * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      });
      const lastPt = pts[pts.length - 1].split(',');
      return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="vertical-align:middle;overflow:visible" aria-hidden="true"><polyline fill="none" stroke="${strokeColor}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${pts.join(' ')}" /><circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="2.4" fill="${strokeColor}" /></svg>`;
    },

    clubAllAssetItems() {
      const ca = this.analytics?.club_assets;
      if (!ca) return [];
      const out = [];
      for (const m of (ca.models || [])) {
        const cells = m.min_cells ? ` · ${m.min_cells}${m.max_cells && m.max_cells !== m.min_cells ? '-' + m.max_cells : ''}S` : '';
        out.push({
          type: 'model',
          type_label: 'MODEL',
          id: m.id,
          short_code: m.short_code,
          name: m.name,
          fault: m.active_fault || '',
          meta: `${m.total_flights} ${m.total_flights === 1 ? 'flight' : 'flights'} · ${m.total_hours} hrs${cells}`,
          status_text: m.power_source || '',
          status_cls: 'badge-maint-ok',
          service_badge: this.clubAssetServiceBadge(m)
        });
      }
      for (const b of (ca.batteries || [])) {
        const par = b.parallel_count > 1 ? `${b.parallel_count}P` : '';
        const sorties = b.pack_role !== 'flight' ? ` · ${b.flights_since_charge}/${b.max_flights_per_charge} sorties` : '';
        const stText = b.rx_due ? 'Charge Due' : (b.over_48h_full ? '48h+ Full' : (b.status === 'DISCHARGED' ? 'NEEDS CHARGE' : b.status));
        const stCls = b.rx_due ? 'badge-due' : (b.over_48h_full ? 'DISCHARGED' : b.status);
        out.push({
          type: 'battery',
          type_label: 'BATTERY',
          id: b.id,
          short_code: b.short_code,
          name: b.label,
          fault: b.active_fault || '',
          meta: `${b.chemistry} ${b.cell_count}S${par} ${b.capacity_mah}mAh · ${b.cycle_count} ${b.cycle_count === 1 ? 'cycle' : 'cycles'}${sorties}`,
          status_text: stText,
          status_cls: stCls,
          service_badge: this.clubAssetServiceBadge(b)
        });
      }
      for (const t of (ca.transmitters || [])) {
        out.push({
          type: 'transmitter',
          type_label: 'TX',
          id: t.id,
          short_code: t.short_code,
          name: t.name,
          fault: t.active_fault || '',
          meta: `${t.protocol ? t.protocol + ' · ' : ''}${t.total_hours} hrs`,
          status_text: '',
          status_cls: '',
          service_badge: this.clubAssetServiceBadge(t)
        });
      }
      return out;
    },

    clubFaultyAssets() {
      return this.clubAllAssetItems().filter((x) => Boolean(x.fault));
    },

    clubHealthyAssets() {
      return this.clubAllAssetItems().filter((x) => !x.fault);
    },

    clubAssetServiceBadge(item) {
      if (!item || !item.service_label) return null;
      if (item.service_due) return { cls: 'badge-due', text: `Service due · ${item.service_label}` };
      if (item.service_near_due) return { cls: 'badge-near-due', text: item.service_label };
      return { cls: 'badge-maint-ok', text: item.service_label };
    },

    clubInsightsTotalActiveFaults() {
      const c = this.analytics?.club_insights?.active_fault_counts;
      if (!c) return 0;
      return (c.models || 0) + (c.batteries || 0) + (c.transmitters || 0);
    },

    clubInsightsActiveFaultLine() {
      const c = this.analytics?.club_insights?.active_fault_counts;
      if (!c) return '';
      const parts = [];
      if (c.models > 0) parts.push(`${c.models} ${c.models === 1 ? 'model' : 'models'}`);
      if (c.batteries > 0) parts.push(`${c.batteries} ${c.batteries === 1 ? 'pack' : 'packs'}`);
      if (c.transmitters > 0) parts.push(`${c.transmitters} ${c.transmitters === 1 ? 'transmitter' : 'transmitters'}`);
      return parts.length ? `Active club-wide: ${parts.join(' · ')}` : '';
    },

    jumpToFleetAsset(assetType, shortCode) {
      const code = (shortCode || '').trim();
      this.tab = 'fleet';
      if (assetType === 'model') {
        this.fleetSections.models = true;
        this.modFilter = 'all';
        this.modSearch = code;
      } else if (assetType === 'battery') {
        this.fleetSections.batteries = true;
        this.batFilter = 'all';
        this.batSearch = code;
      } else if (assetType === 'transmitter') {
        this.fleetSections.transmitters = true;
        this.txFilter = 'all';
        this.txSearch = code;
      }
    },

    toggleMemberRow(uid) {
      this.expandedMemberId = this.expandedMemberId === uid ? null : uid;
    },

    filteredAdminUsers() {
      const q = (this.memberSearch || '').trim().toLowerCase();
      const list = this.adminUsers || [];
      if (!q) return list;
      return list.filter((u) => {
        const hay = `${u.display_name || ''} ${u.role || 'member'}`.toLowerCase();
        return hay.includes(q);
      });
    },

    formatMemberMeta(u) {
      if (!u) return '';
      const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
      const active = u.inactive_days === 0 ? 'Active today' : `Active ${u.inactive_days}d ago`;
      return `${plural(u.model_count || 0, 'model')} · ${plural(u.battery_count || 0, 'pack')} · ${plural(u.log_count || 0, 'log')} · ${plural(u.session_count || 0, 'device')} · ${active}`;
    },

    async loadAdminUsers() {
      const res = await fetch('/api/admin/users');
      if (res.ok) this.adminUsers = (await res.json()).users;
      await this.loadPendingInvites();
      await this.loadAdminSupport();
    },

    async updateUserRole(u, nextRole, selectEl = null) {
      if (!nextRole || nextRole === u.role) return;
      if (!confirm(`Change ${u.display_name} to ${nextRole.toUpperCase()}?`)) {
        if (selectEl) selectEl.value = u.role || 'member';
        return;
      }
      const res = await fetch(`/api/admin/users/${u.id}/role`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role: nextRole })
      });
      if (!res.ok) {
        if (selectEl) selectEl.value = u.role || 'member';
        return alert((await res.json()).detail || 'Unable to update role');
      }
      await this.loadAdminUsers();
      this.notify(`Updated ${u.display_name} to ${nextRole}`);
    },

    async revokeUserSessions(u) {
      if (!confirm(`Sign out all devices for ${u.display_name}?`)) return;
      const res = await fetch(`/api/admin/users/${u.id}/sessions/revoke-all`, { method: 'POST' });
      if (res.ok) {
        await this.loadAdminUsers();
        this.notify(`Signed out devices for ${u.display_name}`);
      }
    },

    async adminDeleteUser(u) {
      if (!confirm(`Permanently remove ${u.display_name} and delete all their models, batteries, logs, and photos?`)) return;
      const res = await fetch(`/api/admin/users/${u.id}`, { method: 'DELETE' });
      if (!res.ok) return alert((await res.json()).detail || 'Unable to remove member');
      await this.loadAdminUsers();
      this.notify(`Removed ${u.display_name}`);
    },

    async importMyBackup(event) {
      const file = event.target.files[0];
      event.target.value = '';
      if (!file) return;
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch('/api/import/json', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) return alert(data.detail || 'Backup import failed');
      await this.refreshState();
      const s = data.summary;
      const renameMsg = s.code_renames.length ? ` (Renamed codes: ${s.code_renames.join(', ')})` : '';
      this.notify(`Restored ${s.models} models, ${s.batteries} packs, ${s.logs} logs${renameMsg}`);
    },

    async adminImportForUser(event, u) {
      const file = event.target.files[0];
      event.target.value = '';
      if (!file) return;
      const fd = new FormData();
      fd.append('file', file);
      const res = await fetch(`/api/admin/users/${u.id}/import`, { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) return alert(data.detail || 'Backup import failed');
      await this.loadAdminUsers();
      const s = data.summary;
      this.notify(`Restored ${s.models} models, ${s.batteries} packs & ${s.logs} logs into ${u.display_name}`);
    },

    async startClearLogsFlow() {
      if (this.clearLogsBusy) return;
      this.clearLogsBusy = true;
      try {
        const res = await fetch('/api/export/json', { credentials: 'same-origin' });
        if (!res.ok) {
          alert('Unable to download pre-reset backup. Reset cancelled for safety.');
          return;
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        const dateTag = new Date().toISOString().slice(0, 10);
        a.href = url;
        a.download = `rc-pre-reset-backup-${dateTag}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
        this.clearLogsConfirmText = '';
        this.showClearLogsConfirm = true;
        this.notify('Pre-reset JSON backup downloaded');
      } catch (e) {
        alert('Network error downloading pre-reset backup. Reset cancelled for safety.');
      } finally {
        this.clearLogsBusy = false;
      }
    },

    cancelClearLogsFlow() {
      this.showClearLogsConfirm = false;
      this.clearLogsConfirmText = '';
    },

    async confirmClearLogs() {
      if (this.clearLogsBusy || this.clearLogsConfirmText.trim() !== 'RESET') return;
      this.clearLogsBusy = true;
      try {
        const res = await fetch('/api/account/clear-logs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ confirm: 'RESET' })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) return alert(data.detail || 'Unable to clear logs');
        this.showClearLogsConfirm = false;
        this.clearLogsConfirmText = '';
        await this.refreshState();
        await this.loadAnalytics();
        this.notify(`Cleared ${data.logs_deleted || 0} log(s) and reset ${data.batteries_reset || 0} personal pack(s)`);
      } catch (e) {
        alert('Offline or network error while clearing logs.');
      } finally {
        this.clearLogsBusy = false;
      }
    },

    async deleteAccount() {
      if (!confirm('Permanently delete your account, flight logs, assets, and photos? This cannot be undone.')) return;
      await fetch('/api/account', { method: 'DELETE' });
      localStorage.clear();
      window.location.href = '/';
    }
  };
}

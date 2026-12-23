window.trainingMixin = function () {
  return {
    trainingOverview: {
      milestones: [],
      in_training: false,
      my_progress: null,
      is_instructor: false,
      trainees: []
    },
    trainingLoading: false,
    trainingOffline: false,
    trainingSyncedAt: '',
    selectedTraineeId: '',
    selectedTraineeDetail: null,
    traineeDetailLoading: false,
    sessionSaving: false,
    sessionForm: {
      session_date: new Date().toISOString().slice(0, 10),
      location_name: '',
      model_id: '',
      flight_count: 0,
      milestones: {},
      notes: ''
    },

    // Buddy-Box / Training flight controls used on Scan & Log
    isDualFlight: false,
    dualInstructorId: '',
    dualTraineeId: '',
    dualTraineeLabel: '',

    isStaffRole() {
      const r = this.state?.user?.role;
      return r === 'instructor' || r === 'admin';
    },

    trainingCacheKey() {
      const uid = this.state?.user?.id;
      return uid ? `rc_logger_training_overview_${uid}` : null;
    },

    saveCachedTrainingOverview(data) {
      const key = this.trainingCacheKey();
      if (!key || !data || typeof data !== 'object') return;
      const syncedAt = new Date().toISOString();
      this.trainingSyncedAt = syncedAt;
      try {
        localStorage.setItem(key, JSON.stringify({ data, syncedAt }));
      } catch (e) { /* Ignore storage quota errors */ }
    },

    restoreCachedTrainingOverview() {
      const key = this.trainingCacheKey();
      if (!key) return false;
      try {
        const raw = localStorage.getItem(key);
        if (!raw) return false;
        const parsed = JSON.parse(raw);
        const data = parsed?.data || (parsed?.milestones ? parsed : null);
        if (data && typeof data === 'object') {
          this.trainingOverview = data;
          this.trainingSyncedAt = parsed?.syncedAt || '';
          return true;
        }
      } catch (e) { /* Ignore storage read/parse errors */ }
      return false;
    },

    async loadTrainingOverview() {
      if (!this.online || navigator.onLine === false) {
        this.restoreCachedTrainingOverview();
        this.trainingOffline = true;
        return;
      }
      this.trainingLoading = true;
      try {
        const res = await fetch('/api/training/overview');
        if (!res.ok) {
          this.restoreCachedTrainingOverview();
          this.trainingOffline = true;
          return;
        }
        const data = await res.json();
        this.trainingOverview = data;
        this.trainingOffline = false;
        this.saveCachedTrainingOverview(data);
        if (this.selectedTraineeId) {
          const stillListed = (data.trainees || []).some(t => t.id === this.selectedTraineeId);
          if (stillListed) {
            await this.loadTraineeDetail(this.selectedTraineeId);
          } else {
            this.selectedTraineeId = '';
            this.selectedTraineeDetail = null;
          }
        }
      } catch (e) {
        this.restoreCachedTrainingOverview();
        this.trainingOffline = true;
      } finally {
        this.trainingLoading = false;
      }
    },

    async toggleTrainingOptIn(nextValue) {
      const targetVal = Boolean(nextValue);
      try {
        const res = await fetch('/api/training/opt-in', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ in_training: targetVal })
        });
        if (!res.ok) {
          alert('Unable to update training opt-in preference.');
          await this.loadTrainingOverview();
          return;
        }
        const data = await res.json();
        const actualVal = Boolean(data.in_training);
        this.trainingOverview.in_training = actualVal;
        if (this.state.user) this.state.user.in_training = actualVal;
        if (!actualVal && this.tab === 'training') {
          this.tab = 'scan';
        }
        if (actualVal || this.isStaffRole()) {
          await this.loadTrainingOverview();
        } else {
          this.trainingOverview.my_progress = null;
        }
        this.notify(actualVal ? 'BMFA training tracking enabled' : 'BMFA training tracking disabled');
      } catch (e) {
        alert('Offline or network error updating training preference.');
      }
    },

    async selectTrainee(traineeId) {
      this.selectedTraineeId = traineeId || '';
      if (!this.selectedTraineeId) {
        this.selectedTraineeDetail = null;
        return;
      }
      await this.loadTraineeDetail(this.selectedTraineeId);
    },

    async loadTraineeDetail(traineeId) {
      if (!traineeId || !this.online) return;
      this.traineeDetailLoading = true;
      try {
        const res = await fetch(`/api/training/trainees/${encodeURIComponent(traineeId)}`);
        if (!res.ok) {
          this.selectedTraineeDetail = null;
          return;
        }
        this.selectedTraineeDetail = await res.json();
        this.initSessionFormFromDetail();
      } catch (e) {
        /* Offline fallback */
      } finally {
        this.traineeDetailLoading = false;
      }
    },

    initSessionFormFromDetail() {
      const detail = this.selectedTraineeDetail;
      const milestones = {};
      const list = (detail?.milestones && detail.milestones.length)
        ? detail.milestones
        : (this.trainingOverview.milestones || []);
      for (const m of list) {
        const cur = detail?.current_ratings?.[m.key];
        milestones[m.key] = (cur === 1 || cur === 2) ? cur : 0;
      }
      this.sessionForm = {
        session_date: new Date().toISOString().slice(0, 10),
        location_name: this.detectedLocation || '',
        model_id: this.selectedModelId || '',
        flight_count: detail?.unlinked_dual_flights_today || 0,
        milestones,
        notes: ''
      };
    },

    setMilestoneRating(key, rating) {
      this.sessionForm.milestones = {
        ...this.sessionForm.milestones,
        [key]: Number(rating)
      };
    },

    async submitTrainingSession() {
      if (!this.selectedTraineeId || this.sessionSaving) return;
      this.sessionSaving = true;
      try {
        const payload = {
          trainee_id: this.selectedTraineeId,
          session_date: this.sessionForm.session_date || new Date().toISOString().slice(0, 10),
          location_name: (this.sessionForm.location_name || '').trim(),
          model_id: this.sessionForm.model_id || null,
          flight_count: Number(this.sessionForm.flight_count || 0),
          milestones: this.sessionForm.milestones,
          notes: (this.sessionForm.notes || '').trim()
        };
        const res = await fetch('/api/training/sessions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          alert(data.detail || 'Unable to save training sign-off.');
          return;
        }
        const linkedTxt = data.linked_flights ? ` (${data.linked_flights} dual flight${data.linked_flights === 1 ? '' : 's'} linked)` : '';
        this.notify(`Session sign-off saved${linkedTxt} — AI briefing queued`);
        await this.loadTrainingOverview();
        if (this.selectedTraineeId) {
          await this.loadTraineeDetail(this.selectedTraineeId);
        }
      } catch (e) {
        alert('Offline or network error saving training sign-off.');
      } finally {
        this.sessionSaving = false;
      }
    },

    milestoneRatingLabel(val) {
      if (val === 2) return 'Proficient';
      if (val === 1) return 'Practising';
      return 'Not Covered';
    },

    milestoneBadgeClass(val) {
      if (val === 2) return 'ms-2';
      if (val === 1) return 'ms-1';
      return 'ms-0';
    },

    sessionMilestoneSummary(sess) {
      const ms = sess?.milestones || {};
      const list = this.trainingOverview.milestones || [];
      const prof = [];
      const prac = [];
      for (const m of list) {
        if (ms[m.key] === 2) prof.push(m.code);
        else if (ms[m.key] === 1) prac.push(m.code);
      }
      const parts = [];
      if (prof.length) parts.push(`Proficient: ${prof.join(', ')}`);
      if (prac.length) parts.push(`Practising: ${prac.join(', ')}`);
      return parts.join(' · ');
    },

    briefingLines(text) {
      if (!text) return [];
      return String(text)
        .split(/\r?\n/)
        .map(line => line.replace(/^\s*[-•*]\s*/, '').trim())
        .filter(Boolean);
    }
  };
};

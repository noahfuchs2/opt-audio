(() => {
  "use strict";

  const state = {
    meta: null,
    tracks: [],
    selectedIds: new Set(),
    activePresetId: "ult900n_hifi_3d",
    previewTrackId: null,
    eqCurve: null,
    previewSpectrumBefore: null,
    previewSpectrumAfter: null,
    // Folder browser target input id
    folderTargetInput: null,
    folderCurrentPath: null,
    folderParentPath: null,
    // Synchronized A/B audio elements
    audioA: new Audio(),
    audioB: new Audio(),
    abMode: "B", // "A" or "B"
    abPlaying: false,
    abReady: false,
  };

  state.audioA.preload = "auto";
  state.audioB.preload = "auto";

  const $ = (id) => document.getElementById(id);

  const fmtTime = (sec) => {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  };

  const fmtSize = (bytes) => {
    if (!bytes) return "";
    const mb = bytes / (1024 * 1024);
    return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
  };

  const fmtDb = (v) => `${v >= 0 ? "+" : ""}${Number(v).toFixed(1)} dB`;

  async function api(url, options = {}) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        msg = j.detail || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  function readConfigFromUI() {
    return {
      eq_profile: $("eqProfile").value,
      eq_strength: parseFloat($("eqStrength").value),
      sub_bass_db: parseFloat($("subBassDb").value),
      bass_warmth_db: parseFloat($("bassWarmthDb").value),
      vocal_clarity_db: parseFloat($("vocalClarityDb").value),
      treble_air_db: parseFloat($("trebleAirDb").value),
      spatial_mode: $("spatialMode").value,
      spatial_depth: parseFloat($("spatialDepth").value),
      stereo_width: parseFloat($("stereoWidth").value),
      crossfeed: parseFloat($("crossfeed").value),
      bass_mono_hz: parseFloat($("bassMonoHz").value),
      declip_enabled: $("declipEnabled").checked,
      air_exciter: parseFloat($("airExciter").value),
      subsonic_cleanup: $("subsonicCleanup").checked,
      normalize_loudness: $("normalizeLoudness").checked,
      target_lufs: parseFloat($("targetLufs").value),
      true_peak_db: parseFloat($("truePeakDb").value),
      output_format: $("outputFormat").value,
      output_bitrate_kbps: parseInt($("outputBitrate").value, 10),
      target_sample_rate: 48000,
    };
  }

  function applyConfigToUI(cfg) {
    $("eqProfile").value = cfg.eq_profile;
    $("eqStrength").value = cfg.eq_strength;
    $("subBassDb").value = cfg.sub_bass_db;
    $("bassWarmthDb").value = cfg.bass_warmth_db;
    $("vocalClarityDb").value = cfg.vocal_clarity_db;
    $("trebleAirDb").value = cfg.treble_air_db;
    $("spatialMode").value = cfg.spatial_mode;
    $("spatialDepth").value = cfg.spatial_depth;
    $("stereoWidth").value = cfg.stereo_width;
    $("crossfeed").value = cfg.crossfeed;
    $("bassMonoHz").value = cfg.bass_mono_hz;
    $("declipEnabled").checked = cfg.declip_enabled;
    $("airExciter").value = cfg.air_exciter;
    $("subsonicCleanup").checked = cfg.subsonic_cleanup;
    $("normalizeLoudness").checked = cfg.normalize_loudness;
    $("targetLufs").value = cfg.target_lufs;
    $("truePeakDb").value = cfg.true_peak_db;
    $("outputFormat").value = cfg.output_format;
    $("outputBitrate").value = String(cfg.output_bitrate_kbps || 256);

    updateSliderLabels();
    updateProfileDesc();
    scheduleEqCurveFetch();
  }

  function updateSliderLabels() {
    $("valEqStrength").textContent = `${Math.round(parseFloat($("eqStrength").value) * 100)}%`;
    $("valSubBass").textContent = fmtDb($("subBassDb").value);
    $("valBassWarmth").textContent = fmtDb($("bassWarmthDb").value);
    $("valVocal").textContent = fmtDb($("vocalClarityDb").value);
    $("valTreble").textContent = fmtDb($("trebleAirDb").value);
    $("valSpatialDepth").textContent = `${Math.round(parseFloat($("spatialDepth").value) * 100)}%`;
    $("valStereoWidth").textContent = `${Math.round(parseFloat($("stereoWidth").value) * 100)}%`;
    $("valCrossfeed").textContent = `${Math.round(parseFloat($("crossfeed").value) * 100)}%`;
    const bm = parseInt($("bassMonoHz").value, 10);
    $("valBassMono").textContent = bm > 0 ? `${bm} Hz` : "Aus";
    $("valAirExciter").textContent = `${Math.round(parseFloat($("airExciter").value) * 100)}%`;
    $("valTargetLufs").textContent = `${Number($("targetLufs").value).toFixed(1)} LUFS`;
    $("valTruePeak").textContent = `${Number($("truePeakDb").value).toFixed(1)} dBTP`;
  }

  function updateProfileDesc() {
    if (!state.meta) return;
    const p = state.meta.eq_profiles[$("eqProfile").value];
    $("eqProfileDesc").textContent = p ? `${p.description} (${p.source})` : "";
  }

  // ---- EQ & Spectrum Canvas ----
  let eqTimer = null;
  function scheduleEqCurveFetch() {
    clearTimeout(eqTimer);
    eqTimer = setTimeout(fetchEqCurve, 50);
  }

  async function fetchEqCurve() {
    try {
      const cfg = readConfigFromUI();
      const data = await api("/api/eq-curve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cfg),
      });
      state.eqCurve = data;
      $("eqMetaBadge").textContent = `Auto-Preamp: ${data.preamp_db.toFixed(1)} dB · ${data.filter_count} Biquads`;
      drawEqCanvas();
    } catch (err) {
      console.error("EQ curve error:", err);
    }
  }

  function drawEqCanvas() {
    const canvas = $("eqCanvas");
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(300, Math.round(rect.width));
    const h = Math.max(180, Math.round(rect.height));
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const padL = 44;
    const padR = 16;
    const padT = 16;
    const padB = 26;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    const minF = 20;
    const maxF = 20000;
    const minDb = -15;
    const maxDb = 15;

    const xOfFreq = (f) => {
      const t = (Math.log10(Math.max(minF, f)) - Math.log10(minF)) / (Math.log10(maxF) - Math.log10(minF));
      return padL + t * plotW;
    };
    const yOfDb = (db) => {
      const clamped = Math.max(minDb, Math.min(maxDb, db));
      const t = (maxDb - clamped) / (maxDb - minDb);
      return padT + t * plotH;
    };

    ctx.fillStyle = "#090d14";
    ctx.fillRect(0, 0, w, h);

    // Grid: horizontal dB lines
    ctx.font = "11px Inter, system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const db of [-12, -6, 0, 6, 12]) {
      const y = yOfDb(db);
      ctx.strokeStyle = db === 0 ? "rgba(148,163,184,0.4)" : "rgba(51,65,85,0.45)";
      ctx.lineWidth = db === 0 ? 1.2 : 1;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(w - padR, y);
      ctx.stroke();

      ctx.fillStyle = "#64748b";
      ctx.fillText(`${db > 0 ? "+" : ""}${db}`, padL - 7, y);
    }

    // Grid: vertical frequency ticks
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const freqTicks = [
      [20, "20"],
      [50, "50"],
      [100, "100"],
      [200, "200"],
      [500, "500"],
      [1000, "1k"],
      [2000, "2k"],
      [5000, "5k"],
      [10000, "10k"],
      [20000, "20k"],
    ];
    for (const [f, label] of freqTicks) {
      const x = xOfFreq(f);
      ctx.strokeStyle = "rgba(51,65,85,0.4)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, padT);
      ctx.lineTo(x, h - padB);
      ctx.stroke();
      ctx.fillStyle = "#64748b";
      ctx.fillText(label, x, h - padB + 6);
    }

    // Optional Before / After FFT Spectrum overlay (normalized around 0 dB center for comparison)
    const drawSpectrum = (spec, strokeStyle) => {
      if (!spec || !spec.freqs || !spec.db || spec.freqs.length < 2) return;
      const med = [...spec.db].sort((a, b) => a - b)[Math.floor(spec.db.length * 0.5)] || -40;
      ctx.save();
      ctx.strokeStyle = strokeStyle;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      spec.freqs.forEach((f, idx) => {
        const x = xOfFreq(f);
        const relDb = (spec.db[idx] - med) * 0.45;
        const y = yOfDb(relDb);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    };

    drawSpectrum(state.previewSpectrumBefore, "rgba(148, 163, 184, 0.5)");
    drawSpectrum(state.previewSpectrumAfter, "rgba(52, 211, 153, 0.7)");

    // Main EQ Curve
    if (state.eqCurve && state.eqCurve.freqs.length > 1) {
      const { freqs, gain_db } = state.eqCurve;
      const y0 = yOfDb(0);

      // Filled gradient area relative to 0 dB
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(xOfFreq(freqs[0]), y0);
      freqs.forEach((f, i) => ctx.lineTo(xOfFreq(f), yOfDb(gain_db[i])));
      ctx.lineTo(xOfFreq(freqs[freqs.length - 1]), y0);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, padT, 0, h - padB);
      grad.addColorStop(0, "rgba(56, 189, 248, 0.30)");
      grad.addColorStop(0.5, "rgba(56, 189, 248, 0.05)");
      grad.addColorStop(1, "rgba(129, 140, 248, 0.25)");
      ctx.fillStyle = grad;
      ctx.fill();

      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      freqs.forEach((f, i) => {
        const x = xOfFreq(f);
        const y = yOfDb(gain_db[i]);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.restore();
    }
  }

  // ---- Tracks Rendering ----
  function renderTracks() {
    const list = $("trackList");
    $("trackCount").textContent = `${state.tracks.length} Track${state.tracks.length === 1 ? "" : "s"}`;
    $("selectedCount").textContent = String(state.selectedIds.size);

    if (state.tracks.length === 0) {
      list.innerHTML = `<div class="empty-state">Noch keine Musik geladen. Ziehe MP3s rein oder wähle einen Ordner.</div>`;
      if (!state.previewTrackId) {
        $("previewTrackName").textContent = "Kein Track gewählt";
      }
      return;
    }

    if (!state.previewTrackId || !state.tracks.some((t) => t.id === state.previewTrackId)) {
      state.previewTrackId = state.tracks[0].id;
    }
    const activePreviewTrack = state.tracks.find((t) => t.id === state.previewTrackId);
    $("previewTrackName").textContent = activePreviewTrack ? activePreviewTrack.name : "Kein Track gewählt";

    list.innerHTML = "";
    for (const track of state.tracks) {
      const row = document.createElement("div");
      row.className = "track-item" + (track.id === state.previewTrackId ? " active-preview" : "");

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = state.selectedIds.has(track.id);
      chk.addEventListener("change", () => {
        if (chk.checked) state.selectedIds.add(track.id);
        else state.selectedIds.delete(track.id);
        $("selectedCount").textContent = String(state.selectedIds.size);
      });

      const meta = document.createElement("div");
      meta.className = "track-meta";
      const subParts = [
        (track.extension || "").toUpperCase(),
        track.duration_sec ? fmtTime(track.duration_sec) : "",
        track.bitrate_kbps ? `${track.bitrate_kbps}k` : "",
        fmtSize(track.size_bytes),
      ].filter(Boolean);
      meta.innerHTML = `
        <div class="track-name" title="${escapeHtml(track.name)}">${escapeHtml(track.name)}</div>
        <div class="track-sub">${escapeHtml(subParts.join(" · "))}</div>
      `;

      const btns = document.createElement("div");
      btns.className = "track-btns";

      const btnPrev = document.createElement("button");
      btnPrev.type = "button";
      btnPrev.className = "btn btn-xs btn-secondary";
      btnPrev.textContent = "A/B";
      btnPrev.title = "Diesen Track als A/B-Vorschau laden";
      btnPrev.addEventListener("click", () => {
        state.previewTrackId = track.id;
        renderTracks();
        renderABPreview();
      });

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "btn btn-xs btn-ghost danger";
      btnDel.textContent = "✕";
      btnDel.title = "Aus Liste entfernen";
      btnDel.addEventListener("click", async () => {
        await api(`/api/tracks/${track.id}`, { method: "DELETE" });
        state.selectedIds.delete(track.id);
        if (state.previewTrackId === track.id) state.previewTrackId = null;
        await refreshTracks();
      });

      btns.append(btnPrev, btnDel);
      row.append(chk, meta, btns);
      list.appendChild(row);
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function refreshTracks() {
    const data = await api("/api/tracks");
    state.tracks = data.tracks || [];
    // Clean deleted ids from selection
    const existing = new Set(state.tracks.map((t) => t.id));
    for (const id of [...state.selectedIds]) {
      if (!existing.has(id)) state.selectedIds.delete(id);
    }
    renderTracks();
  }

  async function uploadFiles(fileList) {
    if (!fileList || fileList.length === 0) return;
    const fd = new FormData();
    for (const f of fileList) fd.append("files", f);
    const drop = $("dropZone");
    drop.classList.add("dragover");
    try {
      const res = await api("/api/tracks/upload", { method: "POST", body: fd });
      for (const t of res.added || []) state.selectedIds.add(t.id);
      if (res.added && res.added.length > 0 && !state.previewTrackId) {
        state.previewTrackId = res.added[0].id;
      }
      await refreshTracks();
      if (res.skipped && res.skipped.length > 0) {
        alert(`Übersprungen (nicht unterstütztes Format): ${res.skipped.join(", ")}`);
      }
    } catch (err) {
      alert(`Upload-Fehler: ${err.message}`);
    } finally {
      drop.classList.remove("dragover");
    }
  }

  // ---- Synchronized A/B Preview Player ----
  function stopAB() {
    state.audioA.pause();
    state.audioB.pause();
    state.abPlaying = false;
    $("btnPlayPause").textContent = "▶";
  }

  function setABMode(mode) {
    state.abMode = mode;
    state.audioA.muted = mode !== "A";
    state.audioB.muted = mode !== "B";
    $("btnModeA").classList.toggle("active", mode === "A");
    $("btnModeB").classList.toggle("active", mode === "B");
  }

  async function renderABPreview() {
    if (!state.previewTrackId) {
      alert("Bitte zuerst mindestens eine Audio-Datei laden oder auswählen.");
      return;
    }
    stopAB();
    const btn = $("btnRenderPreview");
    btn.disabled = true;
    btn.textContent = "⏳ Rendere A/B...";

    try {
      const cfg = readConfigFromUI();
      const payload = {
        track_id: state.previewTrackId,
        config: cfg,
        start_sec: parseFloat($("previewStart").value),
        duration_sec: 35.0,
        loudness_match_original: $("chkLoudnessMatch").checked,
      };
      const data = await api("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      state.audioA.src = data.original_url;
      state.audioB.src = data.optimized_url;
      state.audioA.currentTime = 0;
      state.audioB.currentTime = 0;
      state.abReady = true;

      $("abPlayer").classList.remove("disabled");
      $("btnPlayPause").disabled = false;
      $("btnModeA").disabled = false;
      $("btnModeB").disabled = false;
      $("abSeek").disabled = false;
      $("abDuration").textContent = fmtTime(data.duration_sec);
      $("abCurrent").textContent = "0:00";
      $("abSeek").value = "0";
      setABMode("B");

      // Plot before/after spectrum overlay
      state.previewSpectrumBefore = {
        freqs: data.before.spectrum_freqs,
        db: data.before.spectrum_db,
      };
      state.previewSpectrumAfter = {
        freqs: data.after.spectrum_freqs,
        db: data.after.spectrum_db,
      };
      drawEqCanvas();

      // Render metrics cards
      const b = data.before;
      const a = data.after;
      const mEl = $("abMetrics");
      mEl.classList.remove("hidden");
      mEl.innerHTML = `
        <div class="metric-card">
          <div class="metric-label">Lautheit (LUFS)</div>
          <div class="metric-val">${b.lufs.toFixed(1)} → <span class="metric-good">${a.lufs.toFixed(1)} LUFS</span></div>
        </div>
        <div class="metric-card">
          <div class="metric-label">True Peak (dBTP)</div>
          <div class="metric-val">${b.true_peak_db.toFixed(1)} → <span class="metric-good">${a.true_peak_db.toFixed(1)} dBTP</span></div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Clipping-Samples</div>
          <div class="metric-val">${b.clipped_samples} → <span class="metric-good">${a.clipped_samples}</span></div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Stereo-Bühne (S/M)</div>
          <div class="metric-val">${(b.stereo_width_ratio * 100).toFixed(0)}% → <span class="metric-good">${(a.stereo_width_ratio * 100).toFixed(0)}%</span></div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Spektral-Cutoff (MP3)</div>
          <div class="metric-val">${(b.spectral_cutoff_hz / 1000).toFixed(1)} → <span class="metric-good">${(a.spectral_cutoff_hz / 1000).toFixed(1)} kHz</span></div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Rechenzeit (CPU)</div>
          <div class="metric-val metric-good">${data.elapsed_sec.toFixed(2)} s</div>
        </div>
      `;
    } catch (err) {
      alert(`Vorschau-Fehler: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "▶ A/B Vorschau rendern";
    }
  }

  state.audioB.addEventListener("timeupdate", () => {
    const dur = state.audioB.duration || 1;
    const cur = state.audioB.currentTime || 0;
    $("abSeek").value = String((cur / dur) * 100);
    $("abCurrent").textContent = fmtTime(cur);
    $("abDuration").textContent = fmtTime(dur);
    // Keep A locked tightly to B
    if (Math.abs(state.audioA.currentTime - cur) > 0.06) {
      state.audioA.currentTime = cur;
    }
  });

  state.audioB.addEventListener("ended", () => {
    stopAB();
  });

  // ---- Batch Job Poller ----
  function renderJobBox(container, job) {
    container.classList.remove("hidden");
    const pct = Math.round((job.progress || 0) * 100);
    let html = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <strong>${escapeHtml(job.message)}</strong>
        <span class="badge-soft">${pct}%</span>
      </div>
      <div class="progress-bar"><div class="progress-fill" style="width:${pct}%"></div></div>
    `;

    if (job.status === "done" && job.output_dir) {
      html += `<div class="muted" style="margin-top:6px">Gespeichert in: <code>${escapeHtml(job.output_dir)}</code></div>`;
    }

    if (job.status === "done" && job.items && job.items.length > 1) {
      html += `<div style="margin-top:8px"><a class="btn btn-xs btn-primary" href="/api/jobs/${job.id}/download-zip">⬇ Alle als ZIP herunterladen</a></div>`;
    }

    if (job.items && job.items.length > 0) {
      html += `<div class="job-items">`;
      for (const it of job.items) {
        let stats = it.stage || it.status;
        if (it.status === "done" && it.before && it.after) {
          stats = `${it.before.lufs.toFixed(1)} → ${it.after.lufs.toFixed(1)} LUFS · Peak ${it.after.true_peak_db.toFixed(1)} dBTP · ${it.elapsed_sec}s`;
        } else if (it.error) {
          stats = `Fehler: ${it.error}`;
        }
        const dlBtn =
          it.status === "done" && it.output_path
            ? `<a class="btn btn-xs btn-secondary" href="/api/jobs/${job.id}/download/${it.index}">⬇ Laden</a>`
            : `<span class="badge-soft">${Math.round((it.progress || 0) * 100)}%</span>`;

        html += `
          <div class="job-row">
            <div class="job-row-meta">
              <div class="job-row-name">${escapeHtml(it.output_name || it.name)}</div>
              <div class="job-row-sub">${escapeHtml(stats)}</div>
            </div>
            ${dlBtn}
          </div>
        `;
      }
      html += `</div>`;
    }

    container.innerHTML = html;
  }

  async function pollJob(jobId, container, onDone) {
    const step = async () => {
      try {
        const job = await api(`/api/jobs/${jobId}`);
        renderJobBox(container, job);
        if (job.status === "running" || job.status === "pending") {
          setTimeout(step, 500);
        } else if (onDone) {
          onDone(job);
        }
      } catch (err) {
        container.innerHTML = `<div class="muted">Fehler beim Status-Abruf: ${escapeHtml(err.message)}</div>`;
      }
    };
    step();
  }

  // ---- Visual Folder Picker Modal ----
  async function openFolderModal(targetInputId) {
    state.folderTargetInput = targetInputId;
    const startPath = $(targetInputId).value.trim() || (state.meta ? state.meta.home_dir : "");
    $("folderModal").classList.remove("hidden");
    await loadFolderModalPath(startPath);
  }

  async function loadFolderModalPath(path) {
    const q = path ? `?path=${encodeURIComponent(path)}` : "";
    const data = await api(`/api/fs/browse${q}`);
    state.folderCurrentPath = data.current;
    state.folderParentPath = data.parent;
    $("modalCurrentPath").textContent = data.current;
    $("modalAudioCount").textContent = `${data.audio_count} Audio-Datei(en)`;
    $("btnFolderUp").disabled = !data.parent;

    const list = $("modalDirList");
    list.innerHTML = "";
    if (!data.directories.length) {
      list.innerHTML = `<div class="empty-state">Keine Unterordner</div>`;
      return;
    }
    for (const d of data.directories) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dir-item";
      btn.textContent = `📁 ${d.name}`;
      btn.addEventListener("click", () => loadFolderModalPath(d.path));
      list.appendChild(btn);
    }
  }

  // ---- Init & Event Wiring ----
  async function init() {
    state.meta = await api("/api/meta");

    // Populate EQ profile dropdown
    const eqSel = $("eqProfile");
    eqSel.innerHTML = "";
    for (const p of Object.values(state.meta.eq_profiles)) {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.name;
      eqSel.appendChild(opt);
    }

    // Populate Preset Cards
    const grid = $("presetGrid");
    grid.innerHTML = "";
    for (const preset of Object.values(state.meta.presets)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "preset-card" + (preset.id === state.activePresetId ? " active" : "");
      btn.dataset.presetId = preset.id;
      btn.title = preset.description;
      btn.innerHTML = `
        <div class="preset-name">${escapeHtml(preset.name)}</div>
        <div class="preset-sub">${escapeHtml(preset.subtitle)}</div>
      `;
      btn.addEventListener("click", () => {
        state.activePresetId = preset.id;
        document.querySelectorAll(".preset-card").forEach((el) => {
          el.classList.toggle("active", el.dataset.presetId === preset.id);
        });
        applyConfigToUI(preset.config);
      });
      grid.appendChild(btn);
    }

    // Apply default preset
    const defPreset = state.meta.presets[state.activePresetId];
    if (defPreset) applyConfigToUI(defPreset.config);

    // Tabs
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".tab-content").forEach((c) => {
          c.classList.toggle("active", c.id === `tab-${target}`);
        });
      });
    });

    // Dropzone & File Input
    const dropZone = $("dropZone");
    const fileInput = $("fileInput");
    $("btnPickFiles").addEventListener("click", (e) => {
      e.stopPropagation();
      fileInput.click();
    });
    dropZone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      uploadFiles(fileInput.files);
      fileInput.value = "";
    });
    dropZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("dragover");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragover");
      uploadFiles(e.dataTransfer.files);
    });

    // Local Folder Scan
    $("btnScanFolder").addEventListener("click", async () => {
      const folderPath = $("folderPath").value.trim();
      if (!folderPath) {
        alert("Bitte zuerst einen Ordnerpfad eingeben oder per 📂 auswählen.");
        return;
      }
      try {
        const res = await api("/api/tracks/scan-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            folder_path: folderPath,
            recursive: $("chkRecursive").checked,
          }),
        });
        for (const t of res.added || []) state.selectedIds.add(t.id);
        await refreshTracks();
        if (res.found === 0) {
          alert("Keine unterstützten Audio-Dateien in diesem Ordner gefunden.");
        }
      } catch (err) {
        alert(`Ordner-Scan fehlgeschlagen: ${err.message}`);
      }
    });

    // Selection buttons
    $("btnSelectAll").addEventListener("click", () => {
      state.tracks.forEach((t) => state.selectedIds.add(t.id));
      renderTracks();
    });
    $("btnSelectNone").addEventListener("click", () => {
      state.selectedIds.clear();
      renderTracks();
    });
    $("btnClearTracks").addEventListener("click", async () => {
      await api("/api/tracks/clear", { method: "POST" });
      state.selectedIds.clear();
      state.previewTrackId = null;
      await refreshTracks();
    });

    // Spatial mode quick-fill sliders
    $("spatialMode").addEventListener("change", () => {
      const mode = $("spatialMode").value;
      const m = state.meta.spatial_modes[mode];
      if (m) {
        $("spatialDepth").value = m.depth;
        $("stereoWidth").value = m.stereo_width;
        $("crossfeed").value = m.crossfeed;
        updateSliderLabels();
      }
    });

    // Slider & EQ change listeners
    const eqAffectingIds = [
      "eqProfile",
      "eqStrength",
      "subBassDb",
      "bassWarmthDb",
      "vocalClarityDb",
      "trebleAirDb",
    ];
    for (const id of eqAffectingIds) {
      $(id).addEventListener("input", () => {
        updateSliderLabels();
        updateProfileDesc();
        scheduleEqCurveFetch();
      });
    }
    for (const id of ["spatialDepth", "stereoWidth", "crossfeed", "bassMonoHz", "airExciter", "targetLufs", "truePeakDb"]) {
      $(id).addEventListener("input", () => {
        if (["spatialDepth", "stereoWidth", "crossfeed"].includes(id) && $("spatialMode").value === "off") {
          $("spatialMode").value = "custom";
        }
        updateSliderLabels();
      });
    }

    // A/B Player controls
    $("btnRenderPreview").addEventListener("click", renderABPreview);
    $("btnModeA").addEventListener("click", () => setABMode("A"));
    $("btnModeB").addEventListener("click", () => setABMode("B"));
    $("btnPlayPause").addEventListener("click", async () => {
      if (!state.abReady) return;
      if (state.abPlaying) {
        stopAB();
      } else {
        try {
          state.audioA.currentTime = state.audioB.currentTime;
          setABMode(state.abMode);
          await Promise.all([state.audioA.play(), state.audioB.play()]);
          state.abPlaying = true;
          $("btnPlayPause").textContent = "⏸";
        } catch (err) {
          console.error(err);
        }
      }
    });
    $("abSeek").addEventListener("input", () => {
      const dur = state.audioB.duration || 0;
      const target = (parseFloat($("abSeek").value) / 100) * dur;
      state.audioA.currentTime = target;
      state.audioB.currentTime = target;
    });

    // Batch Optimize
    $("btnOptimizeBatch").addEventListener("click", async () => {
      const ids = [...state.selectedIds];
      if (ids.length === 0) {
        alert("Bitte wähle links mindestens einen Track aus.");
        return;
      }
      const btn = $("btnOptimizeBatch");
      btn.disabled = true;
      try {
        const res = await api("/api/jobs/optimize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            track_ids: ids,
            config: readConfigFromUI(),
            output_dir: $("outputDir").value.trim() || null,
          }),
        });
        pollJob(res.job_id, $("batchJobBox"), () => {
          btn.disabled = false;
        });
      } catch (err) {
        alert(`Start fehlgeschlagen: ${err.message}`);
        btn.disabled = false;
      }
    });

    // YouTube yt-dlp Download
    $("btnStartYoutube").addEventListener("click", async () => {
      const url = $("ytUrl").value.trim();
      if (!url) {
        alert("Bitte eine YouTube- oder YouTube-Music-URL einfügen.");
        return;
      }
      const btn = $("btnStartYoutube");
      btn.disabled = true;
      try {
        const res = await api("/api/jobs/download", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url,
            output_dir: $("ytOutDir").value.trim() || null,
            auto_optimize: $("ytAutoOptimize").checked,
            keep_original: $("ytKeepOriginal").checked,
            config: readConfigFromUI(),
          }),
        });
        pollJob(res.job_id, $("ytStatusBox"), async () => {
          btn.disabled = false;
          await refreshTracks();
        });
      } catch (err) {
        alert(`yt-dlp Fehler: ${err.message}`);
        btn.disabled = false;
      }
    });

    // Folder Modal bindings
    $("btnBrowseSource").addEventListener("click", () => openFolderModal("folderPath"));
    $("btnBrowseOutput").addEventListener("click", () => openFolderModal("outputDir"));
    $("btnBrowseYt").addEventListener("click", () => openFolderModal("ytOutDir"));
    $("btnFolderUp").addEventListener("click", () => {
      if (state.folderParentPath) loadFolderModalPath(state.folderParentPath);
    });
    const closeFolderModal = () => $("folderModal").classList.add("hidden");
    $("btnCloseFolderModal").addEventListener("click", closeFolderModal);
    $("btnCancelFolder").addEventListener("click", closeFolderModal);
    $("btnConfirmFolder").addEventListener("click", () => {
      if (state.folderTargetInput && state.folderCurrentPath) {
        $(state.folderTargetInput).value = state.folderCurrentPath;
      }
      closeFolderModal();
    });

    // Tips Modal
    const closeTips = () => $("tipsModal").classList.add("hidden");
    $("btnTips").addEventListener("click", () => $("tipsModal").classList.remove("hidden"));
    $("btnCloseTips").addEventListener("click", closeTips);
    $("btnOkTips").addEventListener("click", closeTips);

    window.addEventListener("resize", drawEqCanvas);
    await refreshTracks();
  }

  init().catch((err) => console.error("Init failed:", err));
})();

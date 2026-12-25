/**
 * app.js — Quota Warmup Local Web UI Controller
 *
 * Ownership: Logic, state management, API communication, and DOM data-binding.
 * All DOM hooks use `data-qw-*` attributes so visual styling & HTML structure
 * can be redesigned freely without touching this script. See web/CONTRACT.md.
 */

(() => {
  "use strict";

  const PROVIDER_IDS = ["agy-gemini", "agy-3p", "claude", "codex"];
  const DAY_PRESETS = {
    daily: [0, 1, 2, 3, 4, 5, 6],
    weekdays: [1, 2, 3, 4, 5],
    weekends: [0, 6],
  };

  const state = {
    token: "",
    configExists: false,
    config: null,
    plan: null,
    timeline: null,
    doctor: null,
    wake: null,
    liveQuota: null,
    history: [],
    mode: "buffer", // 'buffer' | 'refresh' | 'trigger'
    selectedDays: [0, 1, 2, 3, 4, 5, 6],
    scheduleBackend: "launchd",
    schedulePreview: null,
    dirty: false,
    busy: false,
    countdownTimer: null,
    planDebounceTimer: null,
  };

  // -------------------------------------------------------------------------
  // DOM Helpers
  // -------------------------------------------------------------------------

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function setText(key, value) {
    for (const el of $$(`[data-qw-out="${key}"]`)) {
      el.textContent = value == null || value === "" ? "—" : String(value);
    }
  }

  function setCmdText(key, value) {
    for (const el of $$(`[data-qw-cmd="${key}"]`)) {
      el.textContent = value || "";
    }
  }

  function shellQuote(arg) {
    const s = String(arg);
    if (s === "") return "''";
    if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(s)) return s;
    return `'${s.replace(/'/g, "'\"'\"'")}'`;
  }

  function formatDurationSec(totalSec) {
    if (totalSec == null || totalSec < 0) return "";
    const hrs = Math.floor(totalSec / 3600);
    const mins = Math.floor((totalSec % 3600) / 60);
    const secs = totalSec % 60;
    if (hrs > 0) return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`;
    return `${mins}m ${String(secs).padStart(2, "0")}s`;
  }

  function emitEvent(name, detail) {
    window.dispatchEvent(new CustomEvent(name, { detail }));
  }

  function computeUnshiftedRefresh(sched) {
    if (!sched || !sched.work_start || !sched.buffer_minutes) return null;
    const parts = String(sched.work_start).split(":");
    if (parts.length !== 2) return null;
    const h = Number(parts[0]);
    const m = Number(parts[1]);
    if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
    const total = (((h * 60 + m + Number(sched.buffer_minutes)) % 1440) + 1440) % 1440;
    return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
  }

  function updateConfigStateDisplay() {
    let label;
    if (state.dirty) {
      label = state.configExists ? "有未保存修改" : "尚未保存（有未保存修改）";
    } else {
      label = state.configExists ? "已保存" : "尚未保存（当前为推荐默认值）";
    }
    setText("config_state", label);
    for (const el of $$('[data-qw-out="config_state"], [data-qw-action="save-config"]')) {
      el.dataset.dirty = String(state.dirty);
    }
  }

  function markDirty() {
    if (!state.dirty) {
      state.dirty = true;
      updateConfigStateDisplay();
    }
  }

  function toast(message, tone = "info") {
    const stack = $("[data-qw-toast-stack]");
    if (!stack) return;
    const item = document.createElement("div");
    item.className = "qw-toast";
    item.dataset.tone = tone;
    item.textContent = message;
    stack.appendChild(item);
    window.setTimeout(() => {
      item.dataset.leaving = "true";
      window.setTimeout(() => item.remove(), 260);
    }, 3600);
  }

  async function copyText(text, label = "命令") {
    if (!text) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      toast(`已复制${label}到剪贴板`, "ok");
    } catch {
      toast("复制失败，请手动选中复制", "warn");
    }
  }

  // -------------------------------------------------------------------------
  // API Client
  // -------------------------------------------------------------------------

  async function apiGet(path) {
    const res = await fetch(path, {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (${res.status})`);
    }
    return data;
  }

  async function apiPost(path, body = {}) {
    const res = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Requested-With": "quota-warmup-ui",
        "X-QW-Token": state.token,
      },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (${res.status})`);
    }
    return data;
  }

  // -------------------------------------------------------------------------
  // Form Collection & Hydration
  // -------------------------------------------------------------------------

  function getInputValue(name, fallback = "") {
    const el = $(`[data-qw-input="${name}"]`);
    if (!el) return fallback;
    if (el.type === "checkbox") return el.checked;
    return el.value;
  }

  function setInputValue(name, value) {
    const el = $(`[data-qw-input="${name}"]`);
    if (!el) return;
    if (el.type === "checkbox") {
      el.checked = Boolean(value);
    } else if (value !== undefined && value !== null) {
      el.value = String(value);
    } else {
      el.value = "";
    }
  }

  function collectSchedulePayload() {
    return {
      mode: state.mode,
      work_start: String(getInputValue("work_start", "11:00")).trim(),
      buffer_minutes: Number(getInputValue("buffer_minutes", 60)) || 60,
      refresh_at: String(getInputValue("refresh_at", "12:00")).trim(),
      trigger_at: String(getInputValue("trigger_at", "07:02")).trim(),
      window_hours: Number(getInputValue("window_hours", 5)) || 5,
      safety_offset_minutes: Number(getInputValue("safety_offset_minutes", 2)),
      wake_lead_minutes: Number(getInputValue("wake_lead_minutes", 2)),
      days: [...state.selectedDays],
    };
  }

  function collectFullConfigPayload() {
    const sched = collectSchedulePayload();
    const providers = {};
    for (const pid of PROVIDER_IDS) {
      const card = $(`[data-qw-provider="${pid}"]`);
      if (!card) continue;
      const enabledEl = $(`[data-qw-field="enabled"]`, card);
      const modelEl = $(`[data-qw-field="model"]`, card);
      const effortEl = $(`[data-qw-field="effort"]`, card);
      const skipEl = $(`[data-qw-field="skip_if_active"]`, card);
      const verifyEl = $(`[data-qw-field="verify_after"]`, card);
      const entry = {
        enabled: enabledEl ? enabledEl.checked : false,
        model: modelEl ? modelEl.value.trim() || null : null,
        effort: effortEl ? effortEl.value : "low",
      };
      if (skipEl) entry.skip_if_active = skipEl.checked;
      if (verifyEl) entry.verify_after = verifyEl.checked;
      providers[pid] = entry;
    }
    return {
      ...sched,
      timezone: String(getInputValue("timezone", state.doctor?.timezone || "Asia/Shanghai")).trim(),
      providers,
      runtime: {
        wait_network_seconds: Number(getInputValue("wait_network_seconds", 45)),
        debounce_minutes: Number(getInputValue("debounce_minutes", 15)),
      },
    };
  }

  function setMode(nextMode, triggerRecalc = true) {
    state.mode = nextMode;
    for (const btn of $$("[data-qw-mode]")) {
      const active = btn.dataset.qwMode === nextMode;
      btn.setAttribute("aria-pressed", String(active));
      btn.dataset.active = String(active);
    }
    for (const panel of $$("[data-qw-mode-panel]")) {
      const visible = panel.dataset.qwModePanel === nextMode;
      panel.hidden = !visible;
      panel.dataset.visible = String(visible);
    }
    if (triggerRecalc) schedulePlanRecalc();
  }

  function syncDayButtons() {
    const set = new Set(state.selectedDays);
    for (const btn of $$("[data-qw-day]")) {
      const d = Number(btn.dataset.qwDay);
      const active = set.has(d);
      btn.setAttribute("aria-pressed", String(active));
      btn.dataset.active = String(active);
    }
    const sorted = [...set].sort((a, b) => a - b).join(",");
    for (const btn of $$("[data-qw-day-preset]")) {
      const preset = DAY_PRESETS[btn.dataset.qwDayPreset] || [];
      const active = [...preset].sort((a, b) => a - b).join(",") === sorted;
      btn.dataset.active = String(active);
    }
  }

  function hydrateFormFromConfig(cfg, plan) {
    const sched = cfg.schedule || {};
    const uiMode = sched.ui_mode || "buffer";
    setInputValue("work_start", sched.work_start || "11:00");
    setInputValue("buffer_minutes", sched.buffer_minutes ?? 60);
    setInputValue(
      "refresh_at",
      sched.ui_refresh_at || computeUnshiftedRefresh(sched) || sched.refresh_target || "12:00"
    );
    setInputValue("trigger_at", sched.trigger_time || "07:02");
    setInputValue("window_hours", sched.window_hours ?? 5);
    setInputValue("safety_offset_minutes", sched.safety_offset_minutes ?? 2);
    setInputValue("wake_lead_minutes", sched.wake_lead_minutes ?? 2);
    setInputValue("timezone", cfg.timezone || state.doctor?.timezone || "Asia/Shanghai");

    const rt = cfg.runtime || {};
    setInputValue("wait_network_seconds", rt.wait_network_seconds ?? 45);
    setInputValue("debounce_minutes", rt.debounce_minutes ?? 15);

    const baseDays = Array.isArray(sched.ui_base_days)
      ? sched.ui_base_days
      : Array.isArray(sched.trigger_days)
      ? sched.trigger_days
      : [0, 1, 2, 3, 4, 5, 6];
    state.selectedDays = [...new Set(baseDays.map(Number))];
    syncDayButtons();
    setMode(uiMode, false);

    // Hydrate provider cards
    const provs = cfg.providers || {};
    for (const pid of PROVIDER_IDS) {
      const card = $(`[data-qw-provider="${pid}"]`);
      if (!card) continue;
      const p = provs[pid] || {};
      const enabledEl = $(`[data-qw-field="enabled"]`, card);
      const modelEl = $(`[data-qw-field="model"]`, card);
      const effortEl = $(`[data-qw-field="effort"]`, card);
      const skipEl = $(`[data-qw-field="skip_if_active"]`, card);
      const verifyEl = $(`[data-qw-field="verify_after"]`, card);

      if (enabledEl) enabledEl.checked = Boolean(p.enabled);
      card.dataset.enabled = String(Boolean(p.enabled));
      if (modelEl) modelEl.value = p.model || "";
      if (effortEl && p.effort) effortEl.value = p.effort;
      if (skipEl) skipEl.checked = p.skip_if_active !== false;
      if (verifyEl) verifyEl.checked = p.verify_after !== false;
    }

    state.dirty = false;
    updateConfigStateDisplay();

    if (plan) {
      renderPlanAndTimeline(plan, state.timeline, state.wake?.commands);
    }
  }

  // -------------------------------------------------------------------------
  // Renderers
  // -------------------------------------------------------------------------

  function renderPlanAndTimeline(plan, timeline, wakeCommands) {
    if (!plan) return;
    state.plan = plan;
    if (timeline) state.timeline = timeline;

    setText("trigger_time", plan.trigger_time);
    setText("refresh_target", plan.refresh_target);
    setText("wake_time", plan.wake_time);
    setText("work_start", plan.work_start || "未设开工锚点");
    setText("window_hours", `${plan.window_hours}h`);
    setText("round2_end", timeline ? timeline.round2_end_time : "—");
    setText("trigger_days_human", timeline ? timeline.trigger_days_human : "");
    setText("wake_days_human", timeline ? timeline.wake_days_human : "");

    if (plan.usable_round1_minutes != null) {
      const offsetNote =
        plan.safety_offset_minutes > 0 ? `，含 +${plan.safety_offset_minutes} 分钟安全偏移` : "";
      setText(
        "round1_summary",
        plan.usable_round1_minutes > 0
          ? `首轮可用约 ${plan.usable_round1_minutes} 分钟（${plan.work_start} → ${plan.refresh_target}${offsetNote}），随后无缝接第二轮`
          : "首轮在开工前已过期（0 分钟可用）"
      );
    } else {
      setText("round1_summary", `${plan.trigger_time} 起表，${plan.refresh_target} 刷新`);
    }

    // Render warnings
    const warnWrap = $("[data-qw-warnings]");
    if (warnWrap) {
      warnWrap.innerHTML = "";
      const list = Array.isArray(plan.warnings) ? plan.warnings : [];
      warnWrap.dataset.empty = String(list.length === 0);
      for (const msg of list) {
        const div = document.createElement("div");
        div.className = "qw-warning-item";
        div.textContent = msg;
        warnWrap.appendChild(div);
      }
    }

    // Render 24h visual timeline track
    const track = $("[data-qw-timeline-track]");
    if (track && timeline) {
      track.innerHTML = "";
      const addSegments = (segments, cls, label) => {
        for (const seg of segments || []) {
          const el = document.createElement("div");
          el.className = `qw-seg ${cls}`;
          el.style.setProperty("--start", `${seg.start_pct}%`);
          el.style.setProperty("--width", `${seg.width_pct}%`);
          el.title = label;
          track.appendChild(el);
        }
      };
      addSegments(timeline.round1_segments, "qw-seg--round1", `第一轮预热窗口 (${plan.trigger_time} ~ ${plan.refresh_target})`);
      addSegments(timeline.overlap_segments, "qw-seg--overlap", `起床首轮高强度干活 (${plan.work_start} ~ ${plan.refresh_target})`);
      addSegments(timeline.round2_segments, "qw-seg--round2", `第二轮无缝满额 (${plan.refresh_target} ~ ${timeline.round2_end_time})`);

      const addPin = (pct, cls, label, timeStr) => {
        if (pct == null) return;
        const pin = document.createElement("div");
        pin.className = `qw-pin ${cls}`;
        pin.style.setProperty("--pos", `${pct}%`);
        const tag = document.createElement("span");
        tag.className = "qw-pin-label";
        tag.textContent = `${label} ${timeStr}`;
        pin.appendChild(tag);
        track.appendChild(pin);
      };
      addPin(timeline.trigger_pct, "qw-pin--trigger", "预热", plan.trigger_time);
      if (timeline.work_pct != null && plan.work_start) {
        addPin(timeline.work_pct, "qw-pin--work", "开工", plan.work_start);
      }
      addPin(timeline.refresh_pct, "qw-pin--refresh", "刷新", plan.refresh_target);
    }

    if (wakeCommands) {
      setCmdText("pmset_enable", wakeCommands.enable);
      setCmdText("pmset_wakeorpoweron", wakeCommands.enable_wakeorpoweron);
      setCmdText("pmset_cancel", wakeCommands.cancel);
      setCmdText("pmset_check", wakeCommands.check);
    }

    emitEvent("qw:plan-updated", { plan, timeline, wake_commands: wakeCommands });
  }

  function renderDoctor(doctor) {
    if (!doctor) return;
    state.doctor = doctor;

    setText("env_os", `${doctor.os} ${doctor.os_release} · Python ${doctor.python_version}`);
    setText("env_tz", doctor.timezone);
    setText("config_path", doctor.config_path);
    state.configExists = Boolean(doctor.config_exists);
    updateConfigStateDisplay();
    setText("launchd_status", doctor.launchd_detail);
    setText("power_status", doctor.power_status);
    setText("existing_pmset", doctor.pmset_sched || "当前未设置任何定时唤醒");

    for (const badge of $$("[data-qw-launchd-badge]")) {
      badge.dataset.state = doctor.launchd_loaded ? "active" : "idle";
      badge.textContent = doctor.launchd_loaded ? "定时已生效" : "未注册定时";
    }

    // Mark binary availability on provider cards & doctor pills
    const bins = doctor.binaries || {};
    const binMap = {
      "agy-gemini": bins.agy,
      "agy-3p": bins.agy,
      claude: bins.claude,
      codex: bins.codex,
    };
    for (const pid of PROVIDER_IDS) {
      const card = $(`[data-qw-provider="${pid}"]`);
      if (!card) continue;
      const detected = Boolean(binMap[pid]);
      card.dataset.installed = String(detected);
      const statusEl = $("[data-qw-provider-bin]", card);
      if (statusEl) {
        statusEl.textContent = detected ? binMap[pid] : "未检测到该 CLI";
      }
    }

    for (const el of $$("[data-qw-cli-badge]")) {
      const cli = el.dataset.qwCliBadge;
      const found = Boolean(bins[cli]);
      el.dataset.installed = String(found);
      el.textContent = found ? `${cli} 就绪` : `${cli} 未安装`;
    }
  }

  function renderLiveQuota(quota) {
    state.liveQuota = quota;
    const container = $("[data-qw-quota-list]");
    const loading = $("[data-qw-quota-loading]");
    if (loading) loading.hidden = true;
    if (!container) return;

    if (state.countdownTimer) {
      clearInterval(state.countdownTimer);
      state.countdownTimer = null;
    }

    container.innerHTML = "";
    if (!quota || !quota.available) {
      const empty = document.createElement("div");
      empty.className = "qw-empty";
      empty.textContent = quota?.error || "暂无法获取 Antigravity 实时额度";
      container.appendChild(empty);
      return;
    }

    setText("quota_checked_at", quota.checked_at_local || "");

    const countdownEls = [];
    for (const b of quota.buckets || []) {
      const item = document.createElement("div");
      item.className = "qw-quota-card";
      item.dataset.bucketId = b.id;
      item.dataset.active = String(Boolean(b.active));
      item.style.setProperty("--pct", `${b.remaining_pct}%`);

      const head = document.createElement("div");
      head.className = "qw-quota-head";

      const title = document.createElement("span");
      title.className = "qw-quota-name";
      title.textContent = `${b.group_name} · ${b.id.includes("weekly") ? "周额度" : "5 小时池"}`;

      const pct = document.createElement("strong");
      pct.className = "qw-quota-pct";
      pct.textContent = `${b.remaining_pct}%`;

      head.append(title, pct);

      const bar = document.createElement("div");
      bar.className = "qw-quota-bar";
      const fill = document.createElement("div");
      fill.className = "qw-quota-bar-fill";
      fill.style.width = `${b.remaining_pct}%`;
      bar.appendChild(fill);

      const meta = document.createElement("div");
      meta.className = "qw-quota-meta";
      if (b.active && b.reset_time_local) {
        const span = document.createElement("span");
        span.textContent = `窗口进行中 · 刷新于 ${b.reset_time_local}`;
        const cd = document.createElement("span");
        cd.className = "qw-quota-countdown";
        if (b.remaining_seconds != null) {
          cd.dataset.remSec = String(b.remaining_seconds);
          cd.textContent = `剩余 ${formatDurationSec(b.remaining_seconds)}`;
          countdownEls.push(cd);
        }
        meta.append(span, cd);
      } else {
        meta.textContent = b.id.includes("5h") ? "满血待机（尚未起表）" : "满血待机";
      }

      item.append(head, bar, meta);
      container.appendChild(item);
    }

    if (countdownEls.length > 0) {
      state.countdownTimer = window.setInterval(() => {
        for (const el of countdownEls) {
          const cur = Math.max(0, Number(el.dataset.remSec || 0) - 1);
          el.dataset.remSec = String(cur);
          el.textContent = cur > 0 ? `剩余 ${formatDurationSec(cur)}` : "即将刷新";
        }
      }, 1000);
    }

    emitEvent("qw:quota-updated", quota);
  }

  function renderRunResults(results, isDryRun) {
    const container = $("[data-qw-run-results]");
    if (!container) return;
    container.innerHTML = "";
    container.dataset.empty = String(!results || results.length === 0);

    for (const r of results || []) {
      const card = document.createElement("div");
      card.className = "qw-result-item";
      card.dataset.status = r.status || "unknown";

      const head = document.createElement("div");
      head.className = "qw-result-head";

      const prov = document.createElement("strong");
      prov.textContent = r.provider;

      const pill = document.createElement("span");
      pill.className = "qw-status-pill";
      pill.dataset.status = r.status || "unknown";
      const labelMap = {
        warmed: "已激活",
        dry_run: "干跑预览",
        skipped_already_active: "活跃已跳过",
        skipped_debounced: "防抖已跳过",
        failed: "失败",
      };
      pill.textContent = labelMap[r.status] || r.status;

      const dur = document.createElement("span");
      dur.className = "qw-result-dur";
      dur.textContent = r.duration_seconds != null ? `${r.duration_seconds}s` : "";

      head.append(prov, pill, dur);
      card.appendChild(head);

      const detail = document.createElement("div");
      detail.className = "qw-result-detail";
      if (r.status === "dry_run" && Array.isArray(r.command)) {
        const code = document.createElement("code");
        code.textContent = r.command.map(shellQuote).join(" ");
        detail.appendChild(code);
      } else if (r.status === "warmed") {
        const parts = [`预计刷新：${r.expected_reset_local || "—"}`];
        if (r.reply) parts.push(`回复：${r.reply}`);
        if (r.usage) parts.push(`usage: ${JSON.stringify(r.usage)}`);
        detail.textContent = parts.join(" · ");
      } else {
        detail.textContent = r.reason || r.error || (isDryRun ? "干跑完成" : "执行完成");
      }
      card.appendChild(detail);
      container.appendChild(card);
    }
  }

  function renderHistory(records) {
    state.history = records || [];
    const container = $("[data-qw-history-list]");
    if (!container) return;
    container.innerHTML = "";
    container.dataset.empty = String(state.history.length === 0);

    if (state.history.length === 0) {
      const empty = document.createElement("div");
      empty.className = "qw-empty";
      empty.textContent = "暂无预热历史记录（完成首次实测或定时唤醒后会显示在这里）";
      container.appendChild(empty);
      return;
    }

    for (const rec of state.history) {
      const row = document.createElement("div");
      row.className = "qw-history-row";
      row.dataset.status = rec.status || "unknown";

      const timeEl = document.createElement("span");
      timeEl.className = "qw-history-time";
      timeEl.textContent = rec.timestamp_local || rec.timestamp_utc || "—";

      const provEl = document.createElement("span");
      provEl.className = "qw-history-provider";
      provEl.textContent = rec.provider || "?";

      const stEl = document.createElement("span");
      stEl.className = "qw-status-pill";
      stEl.dataset.status = rec.status || "unknown";
      stEl.textContent = rec.status || "?";

      const noteEl = document.createElement("span");
      noteEl.className = "qw-history-note";
      noteEl.textContent = rec.expected_reset_local || rec.reason || rec.error || "";

      row.append(timeEl, provEl, stEl, noteEl);
      container.appendChild(row);
    }
  }

  function renderSchedulePreview(preview) {
    state.schedulePreview = preview;
    setText("schedule_target_path", preview.target_path || "");
    const codeEl = $("[data-qw-schedule-code]");
    if (codeEl) codeEl.textContent = preview.content || "";

    const noteEl = $("[data-qw-schedule-note]");
    if (noteEl) {
      noteEl.textContent = preview.note || "";
      noteEl.hidden = !preview.note;
    }

    const installBtn = $('[data-qw-action="install-schedule"]');
    if (installBtn) {
      installBtn.disabled = !preview.can_install;
      installBtn.textContent =
        preview.backend === "launchd"
          ? "安装并启用 macOS 定时任务"
          : preview.backend === "antigravity-sidecar"
          ? "写入 Antigravity Automation 配置"
          : "请复制上方命令到 crontab -e";
    }

    for (const tab of $$("[data-qw-backend-tab]")) {
      const active = tab.dataset.qwBackendTab === preview.backend;
      tab.dataset.active = String(active);
      tab.setAttribute("aria-pressed", String(active));
    }
  }

  function populateModelDatalists(models) {
    const gList = $("#qw-models-gemini");
    const pList = $("#qw-models-3p");
    if (!gList && !pList) return;
    if (gList) gList.innerHTML = "";
    if (pList) pList.innerHTML = "";
    for (const m of models || []) {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.label = m.label;
      if (m.pool === "agy-gemini" && gList) gList.appendChild(opt);
      else if (pList) pList.appendChild(opt);
    }
  }

  // -------------------------------------------------------------------------
  // Actions & Live Interactions
  // -------------------------------------------------------------------------

  async function recalcPlanNow() {
    try {
      const payload = collectSchedulePayload();
      const data = await apiPost("/api/plan", payload);
      renderPlanAndTimeline(data.plan, data.timeline, data.wake_commands);
    } catch (err) {
      const warnWrap = $("[data-qw-warnings]");
      if (warnWrap) {
        warnWrap.innerHTML = "";
        warnWrap.dataset.empty = "false";
        const div = document.createElement("div");
        div.className = "qw-warning-item";
        div.textContent = err.message;
        warnWrap.appendChild(div);
      }
    }
  }

  function schedulePlanRecalc() {
    if (state.planDebounceTimer) clearTimeout(state.planDebounceTimer);
    state.planDebounceTimer = window.setTimeout(recalcPlanNow, 150);
  }

  async function refreshSchedulePreview(backend = state.scheduleBackend) {
    state.scheduleBackend = backend;
    try {
      const data = await apiGet(`/api/schedule?backend=${encodeURIComponent(backend)}`);
      renderSchedulePreview(data);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function refreshLiveQuota(force = false) {
    const loading = $("[data-qw-quota-loading]");
    if (loading) loading.hidden = false;
    try {
      const data = await apiGet(`/api/live-quota?refresh=${force ? "1" : "0"}`);
      renderLiveQuota(data);
    } catch (err) {
      renderLiveQuota({ available: false, error: err.message });
    }
  }

  async function handleSaveConfig() {
    try {
      const payload = collectFullConfigPayload();
      const data = await apiPost("/api/config", payload);
      state.config = data.config;
      state.configExists = true;
      state.dirty = false;
      renderDoctor(data.doctor);
      renderPlanAndTimeline(data.plan, data.timeline, data.wake?.commands);
      await refreshSchedulePreview(state.scheduleBackend);
      toast("配置已保存到 ~/.quota-warmup/config.json", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function handleRun(dryRun) {
    if (state.busy) return;
    if (!dryRun) {
      const ok = window.confirm(
        "即将向已启用的 AI 平台发送极小 token 请求（Reply with OK only）以启动 5 小时窗口。\n" +
          "（Antigravity 若窗口已在运行会自动跳过）确认立即执行吗？"
      );
      if (!ok) return;
    }

    state.busy = true;
    const btns = $$('[data-qw-action="dry-run"], [data-qw-action="real-run"]');
    btns.forEach((b) => (b.disabled = true));
    try {
      // Auto-save latest edits before running so user never runs stale settings
      const cfgPayload = collectFullConfigPayload();
      const saved = await apiPost("/api/config", cfgPayload);
      state.config = saved.config;
      state.configExists = true;
      state.dirty = false;
      renderDoctor(saved.doctor);
      renderPlanAndTimeline(saved.plan, saved.timeline, saved.wake?.commands);
      await refreshSchedulePreview(state.scheduleBackend);

      const force = Boolean(getInputValue("force_run", false));
      toast(dryRun ? "正在执行零消耗干跑探测..." : "正在发送极简预热请求...", "info");
      const data = await apiPost("/api/run", { dry_run: dryRun, force });
      renderRunResults(data.results, dryRun);
      renderHistory(data.history);
      emitEvent("qw:run-finished", data);

      const failedCount = (data.results || []).filter((r) => r.status === "failed").length;
      if (failedCount > 0) {
        toast(`执行完成，有 ${failedCount} 项失败，请查看下方详情`, "warn");
      } else {
        toast(dryRun ? "干跑验证全部通过（零 token 消耗）" : "预热执行完成！", "ok");
      }
      if (!dryRun) refreshLiveQuota(true);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      state.busy = false;
      btns.forEach((b) => (b.disabled = false));
    }
  }

  async function handleInstallSchedule() {
    try {
      // Save latest config first so plist/sidecar matches current UI
      const saved = await apiPost("/api/config", collectFullConfigPayload());
      state.config = saved.config;
      state.configExists = true;
      state.dirty = false;
      renderDoctor(saved.doctor);
      renderPlanAndTimeline(saved.plan, saved.timeline, saved.wake?.commands);

      const data = await apiPost("/api/schedule/install", { backend: state.scheduleBackend });
      if (data.doctor) renderDoctor(data.doctor);
      await refreshSchedulePreview(state.scheduleBackend);
      toast(data.message || "定时任务已安装", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function handleUninstallSchedule() {
    try {
      const data = await apiPost("/api/schedule/uninstall", {});
      if (data.doctor) renderDoctor(data.doctor);
      toast(data.message || "定时任务已卸载", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Event Wiring & Bootstrap
  // -------------------------------------------------------------------------

  function bindEvents() {
    // Schedule mode switches
    for (const btn of $$("[data-qw-mode]")) {
      btn.addEventListener("click", () => {
        markDirty();
        setMode(btn.dataset.qwMode, true);
      });
    }

    // Weekday toggle pills
    for (const btn of $$("[data-qw-day]")) {
      btn.addEventListener("click", () => {
        const d = Number(btn.dataset.qwDay);
        const set = new Set(state.selectedDays);
        if (set.has(d)) {
          if (set.size === 1) {
            toast("至少需要保留一天", "warn");
            return;
          }
          set.delete(d);
        } else {
          set.add(d);
        }
        state.selectedDays = [...set].sort((a, b) => a - b);
        syncDayButtons();
        markDirty();
        schedulePlanRecalc();
      });
    }

    // Day presets
    for (const btn of $$("[data-qw-day-preset]")) {
      btn.addEventListener("click", () => {
        const preset = DAY_PRESETS[btn.dataset.qwDayPreset];
        if (!preset) return;
        state.selectedDays = [...preset];
        syncDayButtons();
        markDirty();
        schedulePlanRecalc();
      });
    }

    // Live recalc inputs
    const liveFields = [
      "work_start",
      "buffer_minutes",
      "refresh_at",
      "trigger_at",
      "window_hours",
      "safety_offset_minutes",
      "wake_lead_minutes",
    ];
    for (const name of liveFields) {
      const el = $(`[data-qw-input="${name}"]`);
      if (!el) continue;
      const onEdit = () => {
        markDirty();
        schedulePlanRecalc();
      };
      el.addEventListener("input", onEdit);
      el.addEventListener("change", onEdit);
    }

    // Other config-persisted inputs (runtime / timezone)
    for (const name of ["wait_network_seconds", "debounce_minutes", "timezone"]) {
      const el = $(`[data-qw-input="${name}"]`);
      if (!el) continue;
      el.addEventListener("input", markDirty);
      el.addEventListener("change", markDirty);
    }

    // Provider enabled visual state sync + dirty tracking
    for (const pid of PROVIDER_IDS) {
      const card = $(`[data-qw-provider="${pid}"]`);
      if (!card) continue;
      const toggle = $(`[data-qw-field="enabled"]`, card);
      if (toggle) {
        toggle.addEventListener("change", () => {
          card.dataset.enabled = String(toggle.checked);
          markDirty();
        });
      }
      for (const field of $$("[data-qw-field]", card)) {
        if (field === toggle) continue;
        field.addEventListener("input", markDirty);
        field.addEventListener("change", markDirty);
      }
    }

    // Schedule backend tabs
    for (const tab of $$("[data-qw-backend-tab]")) {
      tab.addEventListener("click", () => refreshSchedulePreview(tab.dataset.qwBackendTab));
    }

    // Primary buttons
    const onAction = (name, fn) => {
      for (const el of $$(`[data-qw-action="${name}"]`)) {
        el.addEventListener("click", fn);
      }
    };
    onAction("save-config", handleSaveConfig);
    onAction("dry-run", () => handleRun(true));
    onAction("real-run", () => handleRun(false));
    onAction("install-schedule", handleInstallSchedule);
    onAction("uninstall-schedule", handleUninstallSchedule);
    onAction("refresh-quota", () => refreshLiveQuota(true));
    onAction("copy-schedule", () => {
      const text = $("[data-qw-schedule-code]")?.textContent || "";
      copyText(text, "定时任务配置");
    });

    // Copy buttons for pmset / commands
    for (const btn of $$("[data-qw-copy]")) {
      btn.addEventListener("click", () => {
        const key = btn.dataset.qwCopy;
        const target = $(`[data-qw-cmd="${key}"]`);
        copyText(target?.textContent?.trim() || "", "终端命令");
      });
    }
  }

  async function bootstrap() {
    bindEvents();
    try {
      const data = await apiGet("/api/bootstrap");
      state.token = data.token;
      state.configExists = data.config_exists;
      state.config = data.config;
      state.plan = data.plan;
      state.timeline = data.timeline;
      state.wake = data.wake;

      renderDoctor(data.doctor);
      hydrateFormFromConfig(data.config, data.plan);
      renderHistory(data.history);

      state.scheduleBackend = data.doctor?.is_macos ? "launchd" : "cron";
      await refreshSchedulePreview(state.scheduleBackend);

      emitEvent("qw:bootstrapped", { ...data });

      // Non-blocking background probes (live 5h quota + available agy models)
      refreshLiveQuota(false);
      apiGet("/api/models")
        .then((res) => {
          if (res.available) populateModelDatalists(res.models);
        })
        .catch(() => {});
    } catch (err) {
      toast(`初始化失败：${err.message}`, "error");
    }
  }

  // Expose read-only inspection API for optional visual enhancements
  window.QuotaWarmupUI = Object.freeze({
    getState: () => ({
      config: state.config,
      plan: state.plan,
      timeline: state.timeline,
      doctor: state.doctor,
      liveQuota: state.liveQuota,
      dirty: state.dirty,
    }),
    recalc: recalcPlanNow,
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();

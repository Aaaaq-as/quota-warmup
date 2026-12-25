/**
 * app.js — Quota Warmup Local Web UI Controller (Bilingual EN/ZH)
 *
 * Ownership: Logic, state management, silky drum wheel pickers, bilingual i18n,
 * multi-platform quota display (Antigravity + Codex + Claude Code), API calls,
 * and DOM data-binding via `data-qw-*` hooks.
 */

(() => {
  "use strict";

  const PROVIDER_IDS = ["agy-gemini", "agy-3p", "claude", "codex"];
  const DAY_PRESETS = {
    daily: [0, 1, 2, 3, 4, 5, 6],
    weekdays: [1, 2, 3, 4, 5],
    weekends: [0, 6],
  };
  const LANG_STORAGE_KEY = "qw_ui_lang";
  const WHEEL_ITEM_H = 34;

  // -------------------------------------------------------------------------
  // Bilingual Dictionary (Default: English)
  // -------------------------------------------------------------------------

  const I18N = {
    en: {
      pageTitle: "Quota Warmup · 5-Hour AI Quota Pre-Warmer",
      skipToRoutine: "Skip to schedule settings",
      brandCaption: "5-Hour AI Quota Pre-Warmer",
      saveConfig: "Save Config",
      metricWake: "Mac Wake",
      metricTrigger: "Warmup Ping",
      metricWork: "Work Start",
      metricRefresh: "Round 2 Reset",
      legendR1: "Round 1 Warmup",
      legendOverlap: "Round 1 Work",
      legendR2Prefix: "Round 2 until ",
      routineTitle: "Routine & Warmup",
      configPrefix: "Config ",
      modeBuffer: "By Round 1 Buffer",
      modeRefresh: "By Target Reset",
      modeTrigger: "Manual Ping Time",
      lblWorkStart: "Work Start",
      lblBuffer: "Round 1 Buffer",
      lblRefreshAt: "Target Reset Time",
      lblTriggerAt: "Warmup Ping Time",
      lblWindow: "Quota Window",
      unitMin: "min",
      unitHr: "hrs",
      unitSec: "sec",
      lblDays: "Active Days",
      presetDaily: "Daily",
      presetWeekdays: "Weekdays",
      presetWeekends: "Weekends",
      day1: "Mon",
      day2: "Tue",
      day3: "Wed",
      day4: "Thu",
      day5: "Fri",
      day6: "Sat",
      day0: "Sun",
      advancedTitle: "Advanced Settings",
      lblSafetyOffset: "Safety Offset",
      lblWakeLead: "Mac Wake Lead",
      lblWaitNet: "Network Wait",
      lblDebounce: "Debounce Window",
      lblTimezone: "Timezone (IANA)",
      safetyNote:
        "Safety offset shifts warmup and reset forward to avoid top-of-hour rounding traps. Not applied in manual ping mode.",
      providersTitle: "AI Platforms",
      poolGemini: "Gemini Pool",
      pool3p: "Claude / GPT Pool",
      cliMissing: "CLI not found",
      lblLightModel: "Lightweight Model",
      lblLightModelReq: "Lightweight Model (Required)",
      lblModelOpt: "Model (Optional)",
      phDefaultModel: "Follow default model",
      lblEffort: "Reasoning Effort",
      chkSkipActive: "Skip if window already active",
      chkVerifyAfter: "Verify reset time after ping",
      quotaTitle: "Live Quota",
      refreshQuota: "Refresh Quota",
      quotaSubhead: "Antigravity · OpenAI Codex · Claude Code",
      quotaLoading: "Probing Antigravity, Codex & Claude Code quota…",
      runTitle: "Verify & Test Warmup",
      runNote:
        "Auto-saves current settings first. Dry-run previews commands with zero tokens; Live Ping sends a minimal request to enabled platforms.",
      btnDryRun: "Dry-Run Check",
      btnRealRun: "Live Ping Now",
      forceRunLabel: "Force execution (ignore active window skip & debounce guard)",
      scheduleTitle: "Scheduler",
      schedPlanned: "Planned ping · ",
      schedWindow: "Window ",
      schedSaveHint: "Click Save Config after edits to refresh the preview before copying.",
      btnCopy: "Copy",
      schedInstallNote: "Installing automatically saves your latest edits first.",
      btnInstallSched: "Install Schedule",
      btnUninstallSched: "Uninstall launchd",
      wakeTitle: "macOS Sleep Wake",
      wakeSuggested: "Recommended wake · ",
      wakeHint:
        "Copy a pmset command and run it in Terminal. Check existing schedules first so nothing important is overwritten.",
      wakeExisting: "Current macOS wake schedule",
      cmdWakeSleep: "Wake from sleep",
      cmdWakePowerOn: "Wake or power on",
      cmdWakeCancel: "Cancel repeating wake",
      historyTitle: "Warmup History",

      // Dynamic UI strings
      stateSaved: "saved",
      stateSavedDirty: "unsaved changes",
      stateDefault: "unsaved (recommended defaults)",
      stateDefaultDirty: "unsaved changes",
      schedBadgeActive: "Schedule Active",
      schedBadgeIdle: "Not Scheduled",
      cliReady: (c) => `${c} ready`,
      cliNotFound: (c) => `${c} missing`,
      cliMissingPath: "CLI not detected",
      workUnset: "No start anchor",
      daysDaily: "Daily",
      daysWeekdays: "Weekdays (Mon–Fri)",
      daysWeekends: "Weekends (Sat–Sun)",
      round1Active: (mins, work, reset, offset) => {
        const note = offset > 0 ? ` (includes +${offset}m safety offset)` : "";
        return `~${mins} min usable in Round 1 (${work} → ${reset}${note}), then seamless Round 2`;
      },
      round1Expired: "Round 1 expires before your work start (0 min usable)",
      round1Manual: (trig, reset) => `Starts at ${trig}, resets at ${reset}`,
      pinTrigger: "Ping",
      pinWork: "Start",
      pinRefresh: "Reset",
      segR1: (a, b) => `Round 1 warmup window (${a} ~ ${b})`,
      segOverlap: (a, b) => `Round 1 work block (${a} ~ ${b})`,
      segR2: (a, b) => `Round 2 full quota (${a} ~ ${b})`,
      quotaUnavailable: "No supported AI CLI quota source detected.",
      quotaWeekly: "Weekly",
      quota5h: "5-Hour Pool",
      quotaTagLive: "Live",
      quotaTagSnapshot: "Local Snapshot",
      quotaTagEstimated: "Estimated",
      quotaActiveReset: (t) => `Active · resets ${t}`,
      quotaIdle5h: "Full / Idle (window not started)",
      quotaIdleWeekly: "Idle / Available",
      quotaEstIdle: "No local activity in current 5h window",
      quotaEstActive: (t) => `Estimated active · resets ~${t}`,
      quotaEstNote: "Official CLI has no % endpoint",
      quotaObserved: (t) => `Snapshot: ${t}`,
      quotaRem: (d) => `${d} left`,
      quotaSoon: "Resetting soon",
      resLabels: {
        warmed: "Warmed",
        dry_run: "Dry-Run",
        skipped_already_active: "Skipped (Active)",
        skipped_debounced: "Skipped (Debounced)",
        failed: "Failed",
      },
      resReset: (t) => `Est. reset: ${t}`,
      resReply: (r) => `Reply: ${r}`,
      resDryDone: "Dry-run complete",
      resDone: "Completed",
      historyEmpty: "No warmup logs yet. Run a live ping or scheduled wake to record history.",
      installBtnLaunchd: "Install & Enable macOS Schedule",
      installBtnSidecar: "Write Antigravity Automation Config",
      installBtnCron: "Copy line above into crontab -e",
      pmsetNone: "No repeating wake schedule set",
      warnMinDay: "Keep at least one active day selected.",
      toastSaved: "Configuration saved to ~/.quota-warmup/config.json",
      toastDryStart: "Running zero-token dry-run checks…",
      toastLiveStart: "Sending minimal warmup ping…",
      toastDryOk: "Dry-run passed (zero tokens used).",
      toastLiveOk: "Warmup completed!",
      toastPartialFail: (n) => `Done with ${n} failure(s). Check details below.`,
      toastCopied: (lbl) => `Copied ${lbl} to clipboard.`,
      toastCopyFail: "Copy failed — please select and copy manually.",
      labelSchedule: "schedule config",
      labelCommand: "command",
      toastBootFail: (m) => `Initialization failed: ${m}`,
      confirmLive:
        "This will send a minimal prompt ('Reply with OK only.') to enabled AI platforms to start their 5-hour quota window.\n" +
        "(Antigravity automatically skips already-active windows.) Proceed?",
      bufferLabel: (m) => {
        if (m < 60) return `${m} min`;
        const h = Math.floor(m / 60);
        const r = m % 60;
        return r === 0 ? `${h}h (${m} min)` : `${h}h ${r}m (${m} min)`;
      },
    },
    zh: {
      pageTitle: "Quota Warmup · AI 额度错峰预热",
      skipToRoutine: "跳到作息设置",
      brandCaption: "AI 额度错峰预热",
      saveConfig: "保存配置",
      metricWake: "Mac 唤醒",
      metricTrigger: "预热激活",
      metricWork: "起床开工",
      metricRefresh: "第二轮刷新",
      legendR1: "第一轮预热",
      legendOverlap: "首轮可用",
      legendR2Prefix: "第二轮至 ",
      routineTitle: "作息与预热",
      configPrefix: "配置文件",
      modeBuffer: "按首轮缓冲",
      modeRefresh: "按刷新时间",
      modeTrigger: "手动预热",
      lblWorkStart: "开工时间",
      lblBuffer: "首轮缓冲",
      lblRefreshAt: "期望刷新时间",
      lblTriggerAt: "预热时间",
      lblWindow: "额度窗口",
      unitMin: "分钟",
      unitHr: "小时",
      unitSec: "秒",
      lblDays: "生效日期",
      presetDaily: "每天",
      presetWeekdays: "工作日",
      presetWeekends: "周末",
      day1: "周一",
      day2: "周二",
      day3: "周三",
      day4: "周四",
      day5: "周五",
      day6: "周六",
      day0: "周日",
      advancedTitle: "高级设置",
      lblSafetyOffset: "安全偏移",
      lblWakeLead: "提前唤醒 Mac",
      lblWaitNet: "等待联网",
      lblDebounce: "防重复触发间隔",
      lblTimezone: "时区（IANA）",
      safetyNote: "安全偏移会顺延预热和刷新时间，防止整点取整误差。手动指定预热时间时不加偏移。",
      providersTitle: "预热平台",
      poolGemini: "Gemini 池",
      pool3p: "Claude / GPT 池",
      cliMissing: "未检测到 CLI",
      lblLightModel: "轻量模型",
      lblLightModelReq: "轻量模型（必填）",
      lblModelOpt: "模型（可留空）",
      phDefaultModel: "跟随默认模型",
      lblEffort: "推理强度",
      chkSkipActive: "窗口活跃时跳过",
      chkVerifyAfter: "预热后核对刷新时间",
      quotaTitle: "实时额度",
      refreshQuota: "刷新额度",
      quotaSubhead: "Antigravity · OpenAI Codex · Claude Code",
      quotaLoading: "正在探测 Antigravity、Codex 与 Claude Code 额度…",
      runTitle: "验证预热",
      runNote: "运行前自动保存配置。干跑只预览命令（零消耗），实测会向已启用的平台发送极简请求。",
      btnDryRun: "干跑验证",
      btnRealRun: "实测预热",
      forceRunLabel: "强制执行（忽略活跃窗口跳过和防重复间隔）",
      scheduleTitle: "定时任务",
      schedPlanned: "计划预热 · ",
      schedWindow: "窗口 ",
      schedSaveHint: "修改后请先点「保存配置」更新预览，再复制内容。",
      btnCopy: "复制",
      schedInstallNote: "安装任务时会自动保存当前修改。",
      btnInstallSched: "安装并启用定时任务",
      btnUninstallSched: "卸载 launchd",
      wakeTitle: "Mac 定时唤醒",
      wakeSuggested: "建议唤醒 · ",
      wakeHint: "复制所需的 pmset 命令，在 Mac 终端中执行。设置前请检查已有计划，以免覆盖。",
      wakeExisting: "当前系统唤醒计划",
      cmdWakeSleep: "定时唤醒",
      cmdWakePowerOn: "定时唤醒或开机",
      cmdWakeCancel: "取消重复计划",
      historyTitle: "预热日志",

      stateSaved: "已保存",
      stateSavedDirty: "有未保存修改",
      stateDefault: "尚未保存（当前为推荐默认值）",
      stateDefaultDirty: "尚未保存（有未保存修改）",
      schedBadgeActive: "定时已生效",
      schedBadgeIdle: "未注册定时",
      cliReady: (c) => `${c} 就绪`,
      cliNotFound: (c) => `${c} 未安装`,
      cliMissingPath: "未检测到该 CLI",
      workUnset: "未设开工锚点",
      daysDaily: "每天 (Daily)",
      daysWeekdays: "工作日 (Mon-Fri)",
      daysWeekends: "周末 (Sat-Sun)",
      round1Active: (mins, work, reset, offset) => {
        const note = offset > 0 ? `，含 +${offset} 分钟安全偏移` : "";
        return `首轮可用约 ${mins} 分钟（${work} → ${reset}${note}），随后无缝衔接第二轮`;
      },
      round1Expired: "首轮在开工前已过期（0 分钟可用）",
      round1Manual: (trig, reset) => `${trig} 起表，${reset} 刷新`,
      pinTrigger: "预热",
      pinWork: "开工",
      pinRefresh: "刷新",
      segR1: (a, b) => `第一轮预热窗口 (${a} ~ ${b})`,
      segOverlap: (a, b) => `起床首轮高强度干活 (${a} ~ ${b})`,
      segR2: (a, b) => `第二轮无缝满额 (${a} ~ ${b})`,
      quotaUnavailable: "暂未检测到可用的 AI 额度来源。",
      quotaWeekly: "周额度",
      quota5h: "5 小时池",
      quotaTagLive: "官方实时",
      quotaTagSnapshot: "本地快照",
      quotaTagEstimated: "本地估算",
      quotaActiveReset: (t) => `窗口进行中 · 刷新于 ${t}`,
      quotaIdle5h: "满血待机（尚未起表）",
      quotaIdleWeekly: "满血可用",
      quotaEstIdle: "最近 5 小时内无本地活动记录",
      quotaEstActive: (t) => `估算进行中 · 约 ${t} 刷新`,
      quotaEstNote: "官方 CLI 暂未开放剩余百分比接口",
      quotaObserved: (t) => `快照观测：${t}`,
      quotaRem: (d) => `剩余 ${d}`,
      quotaSoon: "即将刷新",
      resLabels: {
        warmed: "已激活",
        dry_run: "干跑预览",
        skipped_already_active: "活跃已跳过",
        skipped_debounced: "防抖已跳过",
        failed: "失败",
      },
      resReset: (t) => `预计刷新：${t}`,
      resReply: (r) => `回复：${r}`,
      resDryDone: "干跑完成",
      resDone: "执行完成",
      historyEmpty: "暂无预热历史记录（完成首次实测或定时唤醒后会显示在这里）",
      installBtnLaunchd: "安装并启用 macOS 定时任务",
      installBtnSidecar: "写入 Antigravity Automation 配置",
      installBtnCron: "请复制上方命令到 crontab -e",
      pmsetNone: "当前未设置任何定时唤醒",
      warnMinDay: "至少需要保留一天",
      toastSaved: "配置已保存到 ~/.quota-warmup/config.json",
      toastDryStart: "正在执行零消耗干跑探测…",
      toastLiveStart: "正在发送极简预热请求…",
      toastDryOk: "干跑验证全部通过（零 token 消耗）",
      toastLiveOk: "预热执行完成！",
      toastPartialFail: (n) => `执行完成，有 ${n} 项失败，请查看下方详情`,
      toastCopied: (lbl) => `已复制${lbl}到剪贴板`,
      toastCopyFail: "复制失败，请手动选中复制",
      labelSchedule: "定时任务配置",
      labelCommand: "终端命令",
      toastBootFail: (m) => `初始化失败：${m}`,
      confirmLive:
        "即将向已启用的 AI 平台发送极小 token 请求（Reply with OK only）以启动 5 小时窗口。\n" +
        "（Antigravity 若窗口已在运行会自动跳过）确认立即执行吗？",
      bufferLabel: (m) => {
        if (m < 60) return `${m} 分钟`;
        const h = Math.floor(m / 60);
        const r = m % 60;
        return r === 0 ? `${h} 小时 (${m} 分)` : `${h} 小时 ${r} 分 (${m} 分)`;
      },
    },
  };

  function getSavedLang() {
    try {
      const saved = window.localStorage.getItem(LANG_STORAGE_KEY);
      if (saved === "zh" || saved === "en") return saved;
    } catch {
      // ignore storage restrictions
    }
    return "en";
  }

  const state = {
    lang: getSavedLang(),
    token: "",
    configExists: false,
    config: null,
    plan: null,
    timeline: null,
    doctor: null,
    wake: null,
    liveQuota: null,
    history: [],
    lastRunResults: null,
    lastRunDry: true,
    mode: "buffer",
    selectedDays: [0, 1, 2, 3, 4, 5, 6],
    scheduleBackend: "launchd",
    schedulePreview: null,
    dirty: false,
    busy: false,
    countdownTimer: null,
    planDebounceTimer: null,
  };

  const t = () => I18N[state.lang] || I18N.en;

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

  function formatDaysLocal(days) {
    if (!Array.isArray(days) || days.length === 0) return "—";
    const uniq = [...new Set(days.map(Number))].sort((a, b) => a - b);
    const key = uniq.join(",");
    if (key === "0,1,2,3,4,5,6") return t().daysDaily;
    if (key === "1,2,3,4,5") return t().daysWeekdays;
    if (key === "0,6") return t().daysWeekends;
    const dict = t();
    return uniq.map((d) => dict[`day${d}`] || String(d)).join(state.lang === "zh" ? "、" : ", ");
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

  async function copyText(text, label) {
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
        const ok = document.execCommand("copy");
        ta.remove();
        if (!ok) throw new Error("execCommand failed");
      }
      toast(t().toastCopied(label), "ok");
    } catch {
      toast(t().toastCopyFail, "warn");
    }
  }

  // -------------------------------------------------------------------------
  // Silky Drum Wheel Pickers (scroll-snap + rAF 3D curve + drag inertia)
  // -------------------------------------------------------------------------

  const wheelRegistry = [];

  function createWheelColumn(items, initialValue, onSelect) {
    const col = document.createElement("div");
    col.className = "qw-wheel-col";
    col.setAttribute("role", "listbox");
    col.tabIndex = 0;

    const itemEls = items.map((it, idx) => {
      const el = document.createElement("div");
      el.className = "qw-wheel-item";
      el.setAttribute("role", "option");
      el.dataset.value = String(it.value);
      el.dataset.index = String(idx);
      el.textContent = it.label;
      el.addEventListener("click", () => {
        scrollToIndex(idx, true, true);
      });
      col.appendChild(el);
      return el;
    });

    let selectedIdx = Math.max(
      0,
      items.findIndex((it) => String(it.value) === String(initialValue))
    );
    let rafId = 0;
    let settleTimer = 0;
    let silentSync = false;
    let dragging = false;
    let dragStartY = 0;
    let dragStartScroll = 0;
    let lastY = 0;
    let lastT = 0;
    let velocity = 0;
    let inertiaRaf = 0;

    function maxScroll() {
      return Math.max(0, (items.length - 1) * WHEEL_ITEM_H);
    }

    function paintCurve() {
      rafId = 0;
      const st = col.scrollTop;
      const centerFloat = st / WHEEL_ITEM_H;
      for (let i = 0; i < itemEls.length; i++) {
        const el = itemEls[i];
        const dist = Math.abs(i - centerFloat);
        const clamped = Math.min(dist, 2.5);
        const scale = 1 - clamped * 0.1;
        const opacity = Math.max(0.24, 1 - clamped * 0.36);
        const isSel = Math.round(centerFloat) === i;
        el.style.transform = `scale(${scale.toFixed(3)})`;
        el.style.opacity = opacity.toFixed(3);
        el.dataset.selected = String(isSel);
        el.setAttribute("aria-selected", String(isSel));
      }
    }

    function schedulePaint() {
      if (!rafId) rafId = window.requestAnimationFrame(paintCurve);
    }

    function commitFromScroll() {
      const idx = Math.max(0, Math.min(items.length - 1, Math.round(col.scrollTop / WHEEL_ITEM_H)));
      const changed = idx !== selectedIdx;
      selectedIdx = idx;
      paintCurve();
      if (changed && !silentSync) {
        onSelect(items[idx].value, idx);
      }
      silentSync = false;
    }

    function scrollToIndex(idx, smooth = false, emit = false) {
      const safe = Math.max(0, Math.min(items.length - 1, idx));
      if (inertiaRaf) {
        cancelAnimationFrame(inertiaRaf);
        inertiaRaf = 0;
      }
      const targetTop = safe * WHEEL_ITEM_H;
      if (!emit) silentSync = true;
      selectedIdx = emit ? selectedIdx : safe;
      if (smooth) {
        col.scrollTo({ top: targetTop, behavior: "smooth" });
        if (settleTimer) clearTimeout(settleTimer);
        settleTimer = window.setTimeout(() => {
          if (emit) commitFromScroll();
          else {
            silentSync = false;
            paintCurve();
          }
        }, 260);
      } else {
        col.scrollTop = targetTop;
        paintCurve();
        if (emit) commitFromScroll();
        else silentSync = false;
      }
    }

    col.addEventListener(
      "scroll",
      () => {
        schedulePaint();
        if (dragging || inertiaRaf) return;
        if (settleTimer) clearTimeout(settleTimer);
        settleTimer = window.setTimeout(commitFromScroll, 90);
      },
      { passive: true }
    );

    // Desktop pointer drag with smooth velocity inertia
    col.addEventListener("pointerdown", (ev) => {
      if (ev.pointerType !== "mouse" || ev.button !== 0) return;
      if (inertiaRaf) {
        cancelAnimationFrame(inertiaRaf);
        inertiaRaf = 0;
      }
      dragging = true;
      dragStartY = ev.clientY;
      dragStartScroll = col.scrollTop;
      lastY = ev.clientY;
      lastT = performance.now();
      velocity = 0;
      col.classList.add("is-dragging");
      try {
        col.setPointerCapture(ev.pointerId);
      } catch {
        // ignore capture issues
      }
    });

    col.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const dy = ev.clientY - dragStartY;
      col.scrollTop = Math.max(0, Math.min(maxScroll(), dragStartScroll - dy));
      const now = performance.now();
      const dt = Math.max(8, now - lastT);
      velocity = (lastY - ev.clientY) / dt; // px per ms
      lastY = ev.clientY;
      lastT = now;
      schedulePaint();
    });

    function endDrag(ev) {
      if (!dragging) return;
      dragging = false;
      col.classList.remove("is-dragging");
      try {
        col.releasePointerCapture(ev.pointerId);
      } catch {
        // ignore
      }
      // Apply smooth exponential deceleration if flicked
      if (Math.abs(velocity) > 0.15) {
        let prev = performance.now();
        const step = (now) => {
          const dt = Math.min(32, now - prev);
          prev = now;
          velocity *= Math.pow(0.92, dt / 16);
          const next = Math.max(0, Math.min(maxScroll(), col.scrollTop + velocity * dt));
          col.scrollTop = next;
          paintCurve();
          if (Math.abs(velocity) < 0.04 || next <= 0 || next >= maxScroll()) {
            inertiaRaf = 0;
            const snapIdx = Math.round(col.scrollTop / WHEEL_ITEM_H);
            scrollToIndex(snapIdx, true, true);
            return;
          }
          inertiaRaf = requestAnimationFrame(step);
        };
        inertiaRaf = requestAnimationFrame(step);
      } else {
        const snapIdx = Math.round(col.scrollTop / WHEEL_ITEM_H);
        scrollToIndex(snapIdx, true, true);
      }
    }

    col.addEventListener("pointerup", endDrag);
    col.addEventListener("pointercancel", endDrag);

    // Keyboard stepping
    col.addEventListener("keydown", (ev) => {
      let next = -1;
      if (ev.key === "ArrowDown") next = selectedIdx + 1;
      else if (ev.key === "ArrowUp") next = selectedIdx - 1;
      else if (ev.key === "Home") next = 0;
      else if (ev.key === "End") next = items.length - 1;
      if (next >= 0) {
        ev.preventDefault();
        scrollToIndex(next, true, true);
      }
    });

    // Initial position
    window.requestAnimationFrame(() => scrollToIndex(selectedIdx, false, false));

    return {
      el: col,
      setValue(val) {
        const idx = items.findIndex((it) => String(it.value) === String(val));
        if (idx >= 0) {
          selectedIdx = idx;
          scrollToIndex(idx, false, false);
        }
      },
      refresh() {
        scrollToIndex(selectedIdx, false, false);
      },
      updateLabels(labelFn) {
        items.forEach((it, idx) => {
          const next = labelFn(it.value);
          it.label = next;
          itemEls[idx].textContent = next;
        });
      },
    };
  }

  function initWheelPickers() {
    const hours = Array.from({ length: 24 }, (_, h) => ({
      value: String(h).padStart(2, "0"),
      label: String(h).padStart(2, "0"),
    }));
    const minutes = Array.from({ length: 60 }, (_, m) => ({
      value: String(m).padStart(2, "0"),
      label: String(m).padStart(2, "0"),
    }));
    const bufferValues = [];
    for (let m = 10; m <= 240; m += 5) {
      bufferValues.push({ value: m, label: t().bufferLabel(m) });
    }

    for (const host of $$("[data-qw-wheel]")) {
      const kind = host.dataset.qwWheel;
      const targetName = host.dataset.qwTarget;
      const hiddenInput = $(`[data-qw-input="${targetName}"]`);
      if (!hiddenInput) continue;
      host.innerHTML = "";

      if (kind === "time") {
        const [initH, initM] = (hiddenInput.value || "11:00").split(":");
        let curH = (initH || "11").padStart(2, "0");
        let curM = (initM || "00").padStart(2, "0");

        const emitTime = () => {
          hiddenInput.value = `${curH}:${curM}`;
          hiddenInput.dispatchEvent(new Event("input", { bubbles: true }));
        };

        const hCol = createWheelColumn(hours, curH, (v) => {
          curH = String(v).padStart(2, "0");
          emitTime();
        });
        const sep = document.createElement("span");
        sep.className = "qw-wheel-sep";
        sep.textContent = ":";
        sep.setAttribute("aria-hidden", "true");
        const mCol = createWheelColumn(minutes, curM, (v) => {
          curM = String(v).padStart(2, "0");
          emitTime();
        });

        host.append(hCol.el, sep, mCol.el);
        wheelRegistry.push({
          targetName,
          setValue(hhmm) {
            const parts = String(hhmm || "11:00").split(":");
            if (parts.length !== 2) return;
            curH = parts[0].padStart(2, "0");
            curM = parts[1].padStart(2, "0");
            hCol.setValue(curH);
            mCol.setValue(curM);
          },
          refresh() {
            hCol.refresh();
            mCol.refresh();
          },
          updateLocale() {},
        });
      } else if (kind === "buffer") {
        const initVal = Number(hiddenInput.value || 60);
        const snapped = Math.max(10, Math.min(240, Math.round(initVal / 5) * 5));
        const bCol = createWheelColumn(
          bufferValues.map((x) => ({ ...x })),
          snapped,
          (v) => {
            hiddenInput.value = String(v);
            hiddenInput.dispatchEvent(new Event("input", { bubbles: true }));
          }
        );
        host.appendChild(bCol.el);
        wheelRegistry.push({
          targetName,
          setValue(v) {
            const num = Number(v || 60);
            const snap = Math.max(10, Math.min(240, Math.round(num / 5) * 5));
            bCol.setValue(snap);
          },
          refresh() {
            bCol.refresh();
          },
          updateLocale() {
            bCol.updateLabels((val) => t().bufferLabel(Number(val)));
          },
        });
      }
    }
  }

  function syncWheelValue(targetName, value) {
    for (const w of wheelRegistry) {
      if (w.targetName === targetName) w.setValue(value);
    }
  }

  function refreshVisibleWheels() {
    window.requestAnimationFrame(() => {
      for (const w of wheelRegistry) w.refresh();
    });
  }

  // -------------------------------------------------------------------------
  // Language Switching (EN default / ZH toggle)
  // -------------------------------------------------------------------------

  function applyLanguage(lang, persist = true) {
    state.lang = lang === "zh" ? "zh" : "en";
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
    document.title = t().pageTitle;

    if (persist) {
      try {
        window.localStorage.setItem(LANG_STORAGE_KEY, state.lang);
      } catch {
        // ignore
      }
    }

    for (const btn of $$("[data-qw-lang]")) {
      const active = btn.dataset.qwLang === state.lang;
      btn.dataset.active = String(active);
      btn.setAttribute("aria-pressed", String(active));
    }

    const dict = t();
    for (const el of $$("[data-i18n]")) {
      const k = el.dataset.i18n;
      if (typeof dict[k] === "string") el.textContent = dict[k];
    }
    for (const el of $$("[data-i18n-placeholder]")) {
      const k = el.dataset.i18nPlaceholder;
      if (typeof dict[k] === "string") el.placeholder = dict[k];
    }

    for (const w of wheelRegistry) w.updateLocale();

    // Re-render dynamic blocks cleanly
    updateConfigStateDisplay();
    if (state.plan) renderPlanAndTimeline(state.plan, state.timeline, state.wake?.commands);
    if (state.doctor) renderDoctor(state.doctor);
    if (state.liveQuota) renderLiveQuota(state.liveQuota);
    if (state.schedulePreview) renderSchedulePreview(state.schedulePreview);
    if (state.lastRunResults) renderRunResults(state.lastRunResults, state.lastRunDry);
    renderHistory(state.history);

    emitEvent("qw:lang-changed", { lang: state.lang });
  }

  // -------------------------------------------------------------------------
  // State Flags & API Client
  // -------------------------------------------------------------------------

  function updateConfigStateDisplay() {
    const dict = t();
    let label;
    if (state.dirty) {
      label = state.configExists ? dict.stateSavedDirty : dict.stateDefaultDirty;
    } else {
      label = state.configExists ? dict.stateSaved : dict.stateDefault;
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

  async function apiGet(path) {
    const res = await fetch(path, {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `Request failed (${res.status})`);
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
      throw new Error(data.error || `Request failed (${res.status})`);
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
    syncWheelValue(name, el.value);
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
    refreshVisibleWheels();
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
      btn.dataset.active = String([...preset].sort((a, b) => a - b).join(",") === sorted);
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
    const dict = t();
    state.plan = plan;
    if (timeline) state.timeline = timeline;

    setText("trigger_time", plan.trigger_time);
    setText("refresh_target", plan.refresh_target);
    setText("wake_time", plan.wake_time);
    setText("work_start", plan.work_start || dict.workUnset);
    setText("window_hours", `${plan.window_hours}h`);
    setText("round2_end", timeline ? timeline.round2_end_time : "—");
    setText("trigger_days_human", formatDaysLocal(plan.trigger_days));
    setText("wake_days_human", formatDaysLocal(plan.wake_days));

    if (plan.usable_round1_minutes != null) {
      setText(
        "round1_summary",
        plan.usable_round1_minutes > 0
          ? dict.round1Active(
              plan.usable_round1_minutes,
              plan.work_start,
              plan.refresh_target,
              plan.safety_offset_minutes
            )
          : dict.round1Expired
      );
    } else {
      setText("round1_summary", dict.round1Manual(plan.trigger_time, plan.refresh_target));
    }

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
      addSegments(timeline.round1_segments, "qw-seg--round1", dict.segR1(plan.trigger_time, plan.refresh_target));
      addSegments(timeline.overlap_segments, "qw-seg--overlap", dict.segOverlap(plan.work_start, plan.refresh_target));
      addSegments(
        timeline.round2_segments,
        "qw-seg--round2",
        dict.segR2(plan.refresh_target, timeline.round2_end_time)
      );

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
      addPin(timeline.trigger_pct, "qw-pin--trigger", dict.pinTrigger, plan.trigger_time);
      if (timeline.work_pct != null && plan.work_start) {
        addPin(timeline.work_pct, "qw-pin--work", dict.pinWork, plan.work_start);
      }
      addPin(timeline.refresh_pct, "qw-pin--refresh", dict.pinRefresh, plan.refresh_target);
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
    const dict = t();
    state.doctor = doctor;

    setText("env_os", `${doctor.os} ${doctor.os_release} · Python ${doctor.python_version}`);
    setText("env_tz", doctor.timezone);
    setText("config_path", doctor.config_path);
    state.configExists = Boolean(doctor.config_exists);
    updateConfigStateDisplay();
    setText("launchd_status", doctor.launchd_detail);
    setText("power_status", doctor.power_status);
    setText("existing_pmset", doctor.pmset_sched || dict.pmsetNone);

    for (const badge of $$("[data-qw-launchd-badge]")) {
      badge.dataset.state = doctor.launchd_loaded ? "active" : "idle";
      badge.textContent = doctor.launchd_loaded ? dict.schedBadgeActive : dict.schedBadgeIdle;
    }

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
        statusEl.textContent = detected ? binMap[pid] : dict.cliMissingPath;
      }
    }

    for (const el of $$("[data-qw-cli-badge]")) {
      const cli = el.dataset.qwCliBadge;
      const found = Boolean(bins[cli]);
      el.dataset.installed = String(found);
      el.textContent = found ? dict.cliReady(cli) : dict.cliNotFound(cli);
    }
  }

  function renderLiveQuota(quota) {
    const dict = t();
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
    if (!quota || !quota.available || !Array.isArray(quota.buckets) || quota.buckets.length === 0) {
      const empty = document.createElement("div");
      empty.className = "qw-empty";
      empty.textContent = quota?.error || dict.quotaUnavailable;
      container.appendChild(empty);
      return;
    }

    setText("quota_checked_at", quota.checked_at_local || "");

    const countdownEls = [];
    for (const b of quota.buckets) {
      const precision = b.precision || "live";
      const hasPct = typeof b.remaining_pct === "number";
      const item = document.createElement("div");
      item.className = "qw-quota-card";
      item.dataset.bucketId = b.id;
      item.dataset.source = b.source || "agy";
      item.dataset.precision = precision;
      item.dataset.active = String(Boolean(b.active));
      item.style.setProperty("--pct", hasPct ? `${b.remaining_pct}%` : b.active ? "100%" : "0%");

      const head = document.createElement("div");
      head.className = "qw-quota-head";

      const titleWrap = document.createElement("span");
      titleWrap.className = "qw-quota-name";
      const isWeekly = b.kind === "weekly" || String(b.id).includes("weekly");
      titleWrap.textContent = `${b.group_name} · ${isWeekly ? dict.quotaWeekly : dict.quota5h}`;

      const badge = document.createElement("span");
      badge.className = "qw-quota-tag";
      badge.dataset.precision = precision;
      badge.textContent =
        precision === "snapshot"
          ? dict.quotaTagSnapshot
          : precision === "estimated"
          ? dict.quotaTagEstimated
          : dict.quotaTagLive;
      titleWrap.appendChild(badge);

      const pct = document.createElement("strong");
      pct.className = "qw-quota-pct";
      pct.textContent = hasPct ? `${b.remaining_pct}%` : "N/A";

      head.append(titleWrap, pct);

      const bar = document.createElement("div");
      bar.className = "qw-quota-bar";
      const fill = document.createElement("div");
      fill.className = "qw-quota-bar-fill";
      fill.style.width = hasPct ? `${b.remaining_pct}%` : b.active ? "100%" : "0%";
      bar.appendChild(fill);

      const meta = document.createElement("div");
      meta.className = "qw-quota-meta";
      if (b.active && b.reset_time_local) {
        const span = document.createElement("span");
        span.textContent =
          precision === "estimated"
            ? dict.quotaEstActive(b.reset_time_local)
            : dict.quotaActiveReset(b.reset_time_local);
        const cd = document.createElement("span");
        cd.className = "qw-quota-countdown";
        if (b.remaining_seconds != null) {
          cd.dataset.remSec = String(b.remaining_seconds);
          cd.textContent = dict.quotaRem(formatDurationSec(b.remaining_seconds));
          countdownEls.push(cd);
        }
        meta.append(span, cd);
      } else {
        const span = document.createElement("span");
        if (precision === "estimated") {
          span.textContent = `${dict.quotaEstIdle} · ${dict.quotaEstNote}`;
        } else {
          span.textContent = isWeekly ? dict.quotaIdleWeekly : dict.quotaIdle5h;
        }
        meta.appendChild(span);
      }

      if (b.observed_at_local && precision === "snapshot") {
        const obs = document.createElement("span");
        obs.textContent = dict.quotaObserved(b.observed_at_local);
        meta.appendChild(obs);
      } else if (precision === "estimated" && b.active) {
        const estNote = document.createElement("span");
        estNote.textContent = dict.quotaEstNote;
        meta.appendChild(estNote);
      }

      item.append(head, bar, meta);
      container.appendChild(item);
    }

    if (countdownEls.length > 0) {
      state.countdownTimer = window.setInterval(() => {
        for (const el of countdownEls) {
          const cur = Math.max(0, Number(el.dataset.remSec || 0) - 1);
          el.dataset.remSec = String(cur);
          el.textContent = cur > 0 ? t().quotaRem(formatDurationSec(cur)) : t().quotaSoon;
        }
      }, 1000);
    }

    emitEvent("qw:quota-updated", quota);
  }

  function renderRunResults(results, isDryRun) {
    const dict = t();
    state.lastRunResults = results;
    state.lastRunDry = isDryRun;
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
      pill.textContent = dict.resLabels[r.status] || r.status;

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
        const parts = [dict.resReset(r.expected_reset_local || "—")];
        if (r.reply) parts.push(dict.resReply(r.reply));
        if (r.usage) parts.push(`usage: ${JSON.stringify(r.usage)}`);
        detail.textContent = parts.join(" · ");
      } else {
        detail.textContent = r.reason || r.error || (isDryRun ? dict.resDryDone : dict.resDone);
      }
      card.appendChild(detail);
      container.appendChild(card);
    }
  }

  function renderHistory(records) {
    const dict = t();
    state.history = records || [];
    const container = $("[data-qw-history-list]");
    if (!container) return;
    container.innerHTML = "";
    container.dataset.empty = String(state.history.length === 0);

    if (state.history.length === 0) {
      const empty = document.createElement("div");
      empty.className = "qw-empty";
      empty.textContent = dict.historyEmpty;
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
      stEl.textContent = dict.resLabels[rec.status] || rec.status || "?";

      const noteEl = document.createElement("span");
      noteEl.className = "qw-history-note";
      noteEl.textContent = rec.expected_reset_local || rec.reason || rec.error || "";

      row.append(timeEl, provEl, stEl, noteEl);
      container.appendChild(row);
    }
  }

  function renderSchedulePreview(preview) {
    const dict = t();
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
          ? dict.installBtnLaunchd
          : preview.backend === "antigravity-sidecar"
          ? dict.installBtnSidecar
          : dict.installBtnCron;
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
    state.planDebounceTimer = window.setTimeout(recalcPlanNow, 120);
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
      toast(t().toastSaved, "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function handleRun(dryRun) {
    if (state.busy) return;
    if (!dryRun && !window.confirm(t().confirmLive)) return;

    state.busy = true;
    const btns = $$('[data-qw-action="dry-run"], [data-qw-action="real-run"]');
    btns.forEach((b) => (b.disabled = true));
    try {
      const saved = await apiPost("/api/config", collectFullConfigPayload());
      state.config = saved.config;
      state.configExists = true;
      state.dirty = false;
      renderDoctor(saved.doctor);
      renderPlanAndTimeline(saved.plan, saved.timeline, saved.wake?.commands);
      await refreshSchedulePreview(state.scheduleBackend);

      const force = Boolean(getInputValue("force_run", false));
      toast(dryRun ? t().toastDryStart : t().toastLiveStart, "info");
      const data = await apiPost("/api/run", { dry_run: dryRun, force });
      renderRunResults(data.results, dryRun);
      renderHistory(data.history);
      emitEvent("qw:run-finished", data);

      const failedCount = (data.results || []).filter((r) => r.status === "failed").length;
      if (failedCount > 0) toast(t().toastPartialFail(failedCount), "warn");
      else toast(dryRun ? t().toastDryOk : t().toastLiveOk, "ok");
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
      const saved = await apiPost("/api/config", collectFullConfigPayload());
      state.config = saved.config;
      state.configExists = true;
      state.dirty = false;
      renderDoctor(saved.doctor);
      renderPlanAndTimeline(saved.plan, saved.timeline, saved.wake?.commands);

      const data = await apiPost("/api/schedule/install", { backend: state.scheduleBackend });
      if (data.doctor) renderDoctor(data.doctor);
      await refreshSchedulePreview(state.scheduleBackend);
      toast(data.message || "Schedule installed", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function handleUninstallSchedule() {
    try {
      const data = await apiPost("/api/schedule/uninstall", {});
      if (data.doctor) renderDoctor(data.doctor);
      toast(data.message || "Schedule uninstalled", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Event Wiring & Bootstrap
  // -------------------------------------------------------------------------

  function bindEvents() {
    // Top-left language switcher
    for (const btn of $$("[data-qw-lang]")) {
      btn.addEventListener("click", () => applyLanguage(btn.dataset.qwLang, true));
    }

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
            toast(t().warnMinDay, "warn");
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

    // Live recalc inputs (both hidden wheel-backed inputs and number inputs)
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

    for (const name of ["wait_network_seconds", "debounce_minutes", "timezone"]) {
      const el = $(`[data-qw-input="${name}"]`);
      if (!el) continue;
      el.addEventListener("input", markDirty);
      el.addEventListener("change", markDirty);
    }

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

    for (const tab of $$("[data-qw-backend-tab]")) {
      tab.addEventListener("click", () => refreshSchedulePreview(tab.dataset.qwBackendTab));
    }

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
      copyText(text, t().labelSchedule);
    });

    for (const btn of $$("[data-qw-copy]")) {
      btn.addEventListener("click", () => {
        const key = btn.dataset.qwCopy;
        const target = $(`[data-qw-cmd="${key}"]`);
        copyText(target?.textContent?.trim() || "", t().labelCommand);
      });
    }
  }

  async function bootstrap() {
    initWheelPickers();
    bindEvents();
    applyLanguage(state.lang, false);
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

      refreshLiveQuota(false);
      apiGet("/api/models")
        .then((res) => {
          if (res.available) populateModelDatalists(res.models);
        })
        .catch(() => {});
    } catch (err) {
      toast(t().toastBootFail(err.message), "error");
    }
  }

  window.QuotaWarmupUI = Object.freeze({
    getState: () => ({
      lang: state.lang,
      config: state.config,
      plan: state.plan,
      timeline: state.timeline,
      doctor: state.doctor,
      liveQuota: state.liveQuota,
      dirty: state.dirty,
    }),
    setLang: (lang) => applyLanguage(lang, true),
    recalc: recalcPlanNow,
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();

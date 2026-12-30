#!/usr/bin/env python3
"""
quota_warmup_server.py — Local interactive Web UI server for Quota Warmup.

Zero third-party dependencies (Python 3.9+ stdlib only).
Strictly binds to 127.0.0.1 with Host/Origin/CSRF token guards.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import platform
import plistlib
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import quota_warmup as qw  # noqa: E402

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18765
DEFAULT_WEB_DIR = SCRIPTS_DIR.parent / "web"
UI_EDITABLE_PROVIDERS = ("agy-gemini", "agy-3p", "claude", "codex")
VALID_EFFORTS = ("none", "low", "medium", "high")


# ---------------------------------------------------------------------------
# Timeline Geometry Helper (24h visual bar coordinates, midnight-safe)
# ---------------------------------------------------------------------------


def _split_day_span(start_min: int, duration_min: int) -> List[Dict[str, float]]:
    """Split an interval [start_min, start_min + duration_min) across midnight into 0..100% segments."""
    if duration_min <= 0:
        return []
    start = start_min % 1440
    clamped = min(duration_min, 1440)
    end = start + clamped
    if end <= 1440:
        return [
            {
                "start_min": start,
                "end_min": end,
                "start_pct": round(start / 1440.0 * 100.0, 3),
                "width_pct": round(clamped / 1440.0 * 100.0, 3),
            }
        ]
    first = 1440 - start
    second = end - 1440
    return [
        {
            "start_min": start,
            "end_min": 1440,
            "start_pct": round(start / 1440.0 * 100.0, 3),
            "width_pct": round(first / 1440.0 * 100.0, 3),
        },
        {
            "start_min": 0,
            "end_min": second,
            "start_pct": 0.0,
            "width_pct": round(second / 1440.0 * 100.0, 3),
        },
    ]


def build_timeline_model(plan: qw.SchedulePlan) -> Dict[str, Any]:
    """Compute exact 24-hour visual coordinates for Round 1, overlap, and Round 2."""
    window_min = int(round(plan.window_hours * 60))
    th, tm = qw.parse_hhmm(plan.trigger_time)
    trig_min = th * 60 + tm
    wh_wake, wm_wake = qw.parse_hhmm(plan.wake_time)
    wake_min = wh_wake * 60 + wm_wake
    refresh_min = (trig_min + window_min) % 1440

    work_min: Optional[int] = None
    overlap_segments: List[Dict[str, float]] = []
    if plan.work_start:
        wh, wm = qw.parse_hhmm(plan.work_start)
        work_min = wh * 60 + wm
        if plan.usable_round1_minutes and plan.usable_round1_minutes > 0:
            overlap_segments = _split_day_span(work_min, plan.usable_round1_minutes)

    return {
        "window_minutes": window_min,
        "wake_min": wake_min,
        "wake_pct": round(wake_min / 1440.0 * 100.0, 3),
        "trigger_min": trig_min,
        "trigger_pct": round(trig_min / 1440.0 * 100.0, 3),
        "work_min": work_min,
        "work_pct": round(work_min / 1440.0 * 100.0, 3) if work_min is not None else None,
        "refresh_min": refresh_min,
        "refresh_pct": round(refresh_min / 1440.0 * 100.0, 3),
        "round1_segments": _split_day_span(trig_min, window_min),
        "overlap_segments": overlap_segments,
        "round2_segments": _split_day_span(refresh_min, window_min),
        "round2_end_time": qw.format_hhmm(refresh_min + window_min),
        "trigger_days_human": qw.days_to_human(plan.trigger_days),
        "wake_days_human": qw.days_to_human(plan.wake_days),
    }


# ---------------------------------------------------------------------------
# Runtime State & Fast Local Probes
# ---------------------------------------------------------------------------


def collect_fast_doctor(config_path: Path, plist_path: Path) -> Dict[str, Any]:
    """Fast local environment inspection (<150ms, never blocks on network)."""
    env = qw.build_augmented_env()
    bins: Dict[str, Optional[str]] = {}
    for cli in ("agy", "claude", "codex", "pmset", "launchctl"):
        bins[cli] = qw.resolve_binary(cli, env)

    loaded, launchd_detail = qw.get_launchd_status()
    is_macos = platform.system() == "Darwin"

    power_status = "Unknown"
    on_ac_power: Optional[bool] = None
    pmset_sched = ""
    if is_macos:
        try:
            batt = subprocess.run(
                ["pmset", "-g", "batt"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=3,
            )
            lines = [ln.strip() for ln in (batt.stdout or "").splitlines() if ln.strip()]
            if lines:
                power_status = lines[0]
                on_ac_power = "AC Power" in lines[0]
        except (OSError, subprocess.TimeoutExpired):
            pass

        try:
            sched_proc = subprocess.run(
                ["pmset", "-g", "sched"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=3,
            )
            pmset_sched = (sched_proc.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            pass

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "is_macos": is_macos,
        "python_version": platform.python_version(),
        "timezone": qw.detect_iana_timezone(),
        "binaries": bins,
        "launchd_loaded": loaded,
        "launchd_detail": launchd_detail,
        "plist_path": str(plist_path),
        "plist_exists": plist_path.exists(),
        "config_path": str(config_path),
        "config_exists": config_path.exists(),
        "power_status": power_status,
        "on_ac_power": on_ac_power,
        "pmset_sched": pmset_sched,
    }


def fetch_agy_models_list(env: Dict[str, str], timeout_sec: int = 20) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """Run `agy models` and parse into [{id, label, pool}]."""
    agy_bin = qw.resolve_binary("agy", env)
    if not agy_bin:
        return [], "未安装 agy CLI"
    try:
        proc = subprocess.run(
            [agy_bin, "models"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"查询 agy models 失败: {exc}"

    if proc.returncode != 0:
        return [], (proc.stderr or proc.stdout).strip()[:200] or f"退出码 {proc.returncode}"

    models: List[Dict[str, str]] = []
    for line in proc.stdout.splitlines():
        if "\t" not in line:
            continue
        mid, label = line.split("\t", 1)
        mid = mid.strip()
        label = label.strip()
        if not mid:
            continue
        pool = "agy-gemini" if mid.lower().startswith("gemini") else "agy-3p"
        models.append({"id": mid, "label": label, "pool": pool})
    return models, None


def _days_arg_from_payload(raw_days: Any) -> str:
    """Normalize either a list of weekday ints [0..6] or string spec into parse_days input."""
    if raw_days is None:
        return "daily"
    if isinstance(raw_days, list):
        if not raw_days:
            raise ValueError("请至少选择一天")
        return ",".join(str(int(d)) for d in raw_days)
    return str(raw_days)


def plan_from_payload(payload: Dict[str, Any]) -> qw.SchedulePlan:
    """Build SchedulePlan from a JSON payload."""
    mode = str(payload.get("mode") or "buffer").strip().lower()
    work_start = (payload.get("work_start") or "").strip() or None
    days_spec = _days_arg_from_payload(payload.get("days"))
    window_hours = float(payload.get("window_hours", 5.0))
    safety_offset = int(payload.get("safety_offset_minutes", 2))
    wake_lead = int(payload.get("wake_lead_minutes", 2))

    if mode == "trigger":
        trigger_at = (payload.get("trigger_at") or "").strip()
        if not trigger_at:
            raise ValueError("手动模式必须填写预热激活时间 (trigger_at)")
        return qw.compute_schedule(
            work_start=work_start,
            trigger_at=trigger_at,
            window_hours=window_hours,
            safety_offset_minutes=safety_offset,
            wake_lead_minutes=wake_lead,
            days_spec=days_spec,
        )
    if mode == "refresh":
        refresh_at = (payload.get("refresh_at") or "").strip()
        if not refresh_at:
            raise ValueError("刷新时间模式必须填写期望刷新时间 (refresh_at)")
        return qw.compute_schedule(
            work_start=work_start,
            refresh_at=refresh_at,
            window_hours=window_hours,
            safety_offset_minutes=safety_offset,
            wake_lead_minutes=wake_lead,
            days_spec=days_spec,
        )

    buffer_minutes = int(payload.get("buffer_minutes", 60))
    return qw.compute_schedule(
        work_start=work_start,
        buffer_minutes=buffer_minutes,
        window_hours=window_hours,
        safety_offset_minutes=safety_offset,
        wake_lead_minutes=wake_lead,
        days_spec=days_spec,
    )


def plan_from_saved_config(cfg: Dict[str, Any]) -> qw.SchedulePlan:
    """Reconstruct SchedulePlan from an already saved config dict."""
    sched = cfg.get("schedule", {})
    work_start = sched.get("work_start")
    trigger_days = sched.get("trigger_days", [0, 1, 2, 3, 4, 5, 6])
    window_hours = float(sched.get("window_hours", 5.0))
    safety_offset = int(sched.get("safety_offset_minutes", 2))
    wake_lead = int(sched.get("wake_lead_minutes", 2))

    if work_start and sched.get("buffer_minutes"):
        # Recover base work days by reversing day shift if needed
        return qw.SchedulePlan(
            work_start=work_start,
            refresh_target=str(sched.get("refresh_target", "12:02")),
            trigger_time=str(sched.get("trigger_time", "07:02")),
            trigger_days=[int(d) for d in trigger_days],
            trigger_day_shift=0,
            wake_time=str(sched.get("wake_time", "07:00")),
            wake_days=[int(d) for d in sched.get("wake_days", trigger_days)],
            wake_day_shift=0,
            window_hours=window_hours,
            buffer_minutes=int(sched.get("buffer_minutes", 60)),
            safety_offset_minutes=safety_offset,
            wake_lead_minutes=wake_lead,
            usable_round1_minutes=int(sched.get("buffer_minutes", 60)) + safety_offset,
            warnings=[],
        )

    return qw.compute_schedule(
        work_start=work_start,
        trigger_at=str(sched.get("trigger_time", "07:02")),
        window_hours=window_hours,
        safety_offset_minutes=safety_offset,
        wake_lead_minutes=wake_lead,
        days_spec=",".join(str(int(d)) for d in trigger_days),
    )


class WarmupAppState:
    """Holds server configuration, CSRF token, and short-lived async probe caches."""

    def __init__(
        self,
        *,
        config_path: Path,
        history_path: Path,
        plist_path: Path,
        sidecar_path: Path,
        web_dir: Path,
        host: str,
        port: int,
    ) -> None:
        self.config_path = config_path
        self.history_path = history_path
        self.plist_path = plist_path
        self.sidecar_path = sidecar_path
        self.web_dir = web_dir.resolve()
        self.host = host
        self.port = port
        self.csrf_token = secrets.token_urlsafe(24)
        self._lock = threading.Lock()
        self._quota_cache: Optional[Tuple[float, Dict[str, Any]]] = None
        self._models_cache: Optional[Tuple[float, Dict[str, Any]]] = None

    def load_or_default_config(self) -> Tuple[Dict[str, Any], bool]:
        if self.config_path.exists():
            return qw.load_config(self.config_path), True
        default_plan = qw.compute_schedule(
            work_start="11:00",
            buffer_minutes=60,
            window_hours=5.0,
            safety_offset_minutes=2,
            wake_lead_minutes=2,
            days_spec="daily",
        )
        env = qw.build_augmented_env()
        detected: List[str] = []
        if qw.resolve_binary("agy", env):
            detected.append("agy-gemini")
        if qw.resolve_binary("claude", env):
            detected.append("claude")
        if qw.resolve_binary("codex", env):
            detected.append("codex")
        if not detected:
            detected = ["agy-gemini", "claude", "codex"]

        cfg = qw.default_config(
            default_plan,
            providers=["agy-gemini", "agy-3p", "claude", "codex"],
            timezone_name=qw.detect_iana_timezone(),
        )
        cfg["runtime"]["sandbox_dir"] = str(self.config_path.parent / "sandbox")
        for p_name, p_cfg in cfg["providers"].items():
            p_cfg["enabled"] = p_name in detected
        return cfg, False

    def save_config_from_ui(self, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], qw.SchedulePlan]:
        """Validate UI payload and persist ~/.quota-warmup/config.json safely (no arbitrary shell injection)."""
        plan = plan_from_payload(payload)
        existing_cfg: Dict[str, Any] = {}
        if self.config_path.exists():
            existing_cfg = qw.load_config(self.config_path)

        tz_name = str(payload.get("timezone") or existing_cfg.get("timezone") or qw.detect_iana_timezone()).strip()
        if not tz_name or len(tz_name) > 64:
            raise ValueError("时区格式无效")

        raw_providers = payload.get("providers")
        if not isinstance(raw_providers, dict):
            raise ValueError("providers 字段必须是对象")

        sanitized_providers: Dict[str, Any] = {}
        any_enabled = False
        for pname in UI_EDITABLE_PROVIDERS:
            incoming = raw_providers.get(pname)
            if not isinstance(incoming, dict):
                incoming = existing_cfg.get("providers", {}).get(pname, {"enabled": False})
            enabled = bool(incoming.get("enabled", False))
            if enabled:
                any_enabled = True

            model_val = incoming.get("model")
            if isinstance(model_val, str):
                model_val = model_val.strip() or None
            else:
                model_val = None

            effort = str(incoming.get("effort") or "low").strip().lower()
            if effort not in VALID_EFFORTS:
                effort = "low"

            timeout_sec = int(incoming.get("timeout_seconds", 60))
            timeout_sec = max(15, min(timeout_sec, 180))

            prompt_txt = str(incoming.get("prompt") or "Reply with OK only.").strip()[:200] or "Reply with OK only."

            entry: Dict[str, Any] = {
                "enabled": enabled,
                "model": model_val,
                "effort": effort,
                "timeout_seconds": timeout_sec,
            }
            if pname in ("agy-gemini", "agy-3p"):
                entry["prompt"] = prompt_txt
                entry["skip_if_active"] = bool(incoming.get("skip_if_active", True))
                entry["verify_after"] = bool(incoming.get("verify_after", True))
                if pname == "agy-3p" and enabled and not model_val:
                    raise ValueError("启用 agy-3p 时必须指定 Claude/GPT 模型名（例如 claude-sonnet-5-5-low）")
            elif pname == "codex":
                entry["prompt"] = prompt_txt

            sanitized_providers[pname] = entry

        # Preserve any hand-edited `custom` provider from disk (never editable over HTTP for security)
        if "custom" in existing_cfg.get("providers", {}):
            sanitized_providers["custom"] = existing_cfg["providers"]["custom"]
            if sanitized_providers["custom"].get("enabled"):
                any_enabled = True

        if not any_enabled:
            raise ValueError("请至少启用一个 AI 平台")

        runtime_in = payload.get("runtime") if isinstance(payload.get("runtime"), dict) else {}
        existing_runtime = existing_cfg.get("runtime", {})
        wait_net = int(runtime_in.get("wait_network_seconds", existing_runtime.get("wait_network_seconds", 45)))
        debounce = int(runtime_in.get("debounce_minutes", existing_runtime.get("debounce_minutes", 15)))
        wait_net = max(0, min(wait_net, 180))
        debounce = max(0, min(debounce, 240))

        ui_mode = str(payload.get("mode") or "buffer").strip().lower()
        ui_refresh_at: Optional[str] = None
        if ui_mode == "refresh" and (payload.get("refresh_at") or "").strip():
            ui_refresh_at = (payload.get("refresh_at") or "").strip()
        elif plan.work_start and plan.buffer_minutes > 0:
            wh, wm = qw.parse_hhmm(plan.work_start)
            ui_refresh_at = qw.format_hhmm(wh * 60 + wm + plan.buffer_minutes)

        sandbox_dir = Path(
            existing_runtime.get("sandbox_dir") or (self.config_path.parent / "sandbox")
        ).expanduser()
        cfg = {
            "version": 1,
            "timezone": tz_name,
            "schedule": {
                "work_start": plan.work_start,
                "refresh_target": plan.refresh_target,
                "trigger_time": plan.trigger_time,
                "trigger_days": plan.trigger_days,
                "wake_time": plan.wake_time,
                "wake_days": plan.wake_days,
                "window_hours": plan.window_hours,
                "buffer_minutes": plan.buffer_minutes,
                "safety_offset_minutes": plan.safety_offset_minutes,
                "wake_lead_minutes": plan.wake_lead_minutes,
                "ui_mode": ui_mode,
                "ui_refresh_at": ui_refresh_at,
                "ui_base_days": qw.parse_days(_days_arg_from_payload(payload.get("days"))),
            },
            "runtime": {
                "wait_network_seconds": wait_net,
                "debounce_minutes": debounce,
                "sandbox_dir": str(sandbox_dir),
            },
            "providers": sanitized_providers,
        }
        qw.save_config(self.config_path, cfg)
        sandbox_dir.mkdir(parents=True, exist_ok=True)
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        return cfg, plan

    def get_live_quota(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if not force_refresh and self._quota_cache and (now - self._quota_cache[0]) < 20.0:
                return self._quota_cache[1]

        env = qw.build_augmented_env()
        now_utc = qw.datetime.now(qw.timezone.utc)
        buckets: List[Dict[str, Any]] = []
        sources: Dict[str, Dict[str, Any]] = {}

        def append_bucket(b: qw.QuotaBucketStatus) -> None:
            reset_dt = qw.parse_iso_utc(b.reset_time_iso or "") if b.reset_time_iso else None
            obs_dt = qw.parse_iso_utc(b.observed_time_iso or "") if b.observed_time_iso else None
            remaining_sec = (
                max(0, int((reset_dt - now_utc).total_seconds()))
                if (reset_dt and b.active)
                else None
            )
            rem_pct = (
                round(b.remaining_fraction * 100.0, 1)
                if b.remaining_fraction is not None
                else None
            )
            buckets.append(
                {
                    "id": b.bucket_id,
                    "source": b.source,
                    "kind": b.kind,
                    "precision": b.precision,
                    "group_name": b.group_name,
                    "remaining_pct": rem_pct,
                    "active": b.active,
                    "reset_time_utc": b.reset_time_iso,
                    "reset_time_local": qw.format_local_dt(reset_dt) if reset_dt else None,
                    "observed_at_local": qw.format_local_dt(obs_dt) if obs_dt else None,
                    "remaining_seconds": remaining_sec,
                    "description": b.description,
                }
            )

        # 1. Antigravity official live usage probe
        agy_bin = qw.resolve_binary("agy", env)
        if not agy_bin:
            sources["agy"] = {"available": False, "error": "agy CLI not detected"}
        else:
            usage_map, err = qw.fetch_agy_usage(agy_bin, env)
            if usage_map is None:
                sources["agy"] = {"available": False, "error": err or "probe failed"}
            else:
                sources["agy"] = {"available": True}
                seen = set()
                for key in ("gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly"):
                    if key in usage_map and usage_map[key].bucket_id not in seen:
                        seen.add(usage_map[key].bucket_id)
                        append_bucket(usage_map[key])

        # 2. Codex passive local rate_limits snapshot (zero network, zero tokens)
        codex_buckets, codex_err = qw.fetch_codex_local_quota(now_utc=now_utc)
        if codex_buckets:
            sources["codex"] = {"available": True, "precision": "snapshot"}
            for b in codex_buckets:
                append_bucket(b)
        else:
            sources["codex"] = {"available": False, "error": codex_err or "unavailable"}

        # 3. Claude Code local activity window estimator (honest, no fabricated %)
        win_hours = 5.0
        if self.config_path.exists():
            try:
                win_hours = float(qw.load_config(self.config_path).get("schedule", {}).get("window_hours", 5.0))
            except Exception:
                win_hours = 5.0
        claude_buckets, claude_err = qw.fetch_claude_local_quota(
            history_path=self.history_path,
            window_hours=win_hours,
            now_utc=now_utc,
        )
        if claude_buckets:
            sources["claude"] = {"available": True, "precision": "estimated"}
            for b in claude_buckets:
                append_bucket(b)
        else:
            sources["claude"] = {"available": False, "error": claude_err or "unavailable"}

        payload = {
            "available": len(buckets) > 0,
            "checked_at_local": qw.format_local_dt(now_utc),
            "sources": sources,
            "buckets": buckets,
            "error": None if buckets else "No supported AI CLI quota source detected",
        }

        with self._lock:
            self._quota_cache = (time.monotonic(), payload)
        return payload

    def get_agy_models(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if not force_refresh and self._models_cache and (now - self._models_cache[0]) < 300.0:
                return self._models_cache[1]
        env = qw.build_augmented_env()
        models, err = fetch_agy_models_list(env)
        payload = {"available": err is None, "error": err, "models": models}
        with self._lock:
            self._models_cache = (time.monotonic(), payload)
        return payload

    def build_schedule_preview(self, backend: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
        sched = cfg["schedule"]
        tz_name = cfg.get("timezone") or qw.detect_iana_timezone()
        env = qw.build_augmented_env(cfg.get("runtime", {}).get("extra_paths"))
        script_path = (SCRIPTS_DIR / "quota_warmup.py").resolve()
        python_bin = sys.executable or qw.resolve_binary("python3", env) or "/usr/bin/python3"

        if backend == "launchd":
            runner_path = qw.get_launchd_runner_path(self.config_path)
            plist_data = qw.build_launchd_plist(
                script_path=runner_path,
                config_path=self.config_path,
                log_dir=self.history_path.parent,
                trigger_time=sched["trigger_time"],
                trigger_days=sched["trigger_days"],
                python_bin=python_bin,
                env_path=env["PATH"],
                history_path=self.history_path,
            )
            return {
                "backend": "launchd",
                "target_path": str(self.plist_path),
                "runner_path": str(runner_path),
                "content": plistlib.dumps(plist_data).decode("utf-8"),
                "can_install": platform.system() == "Darwin",
            }
        if backend == "antigravity-sidecar":
            sidecar = qw.build_antigravity_sidecar(
                timezone_name=tz_name,
                trigger_time=sched["trigger_time"],
                trigger_days=sched["trigger_days"],
            )
            return {
                "backend": "antigravity-sidecar",
                "target_path": str(self.sidecar_path),
                "content": json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n",
                "can_install": True,
                "note": "写入后请到 Antigravity 的 Automations 面板手动启用 'Daily AI Quota Warmup'。",
            }
        if backend == "cron":
            line = qw.build_cron_line(
                script_path=script_path,
                config_path=self.config_path,
                log_dir=self.history_path.parent,
                trigger_time=sched["trigger_time"],
                trigger_days=sched["trigger_days"],
                python_bin=python_bin,
                history_path=self.history_path,
            )
            return {
                "backend": "cron",
                "target_path": "crontab -e",
                "content": line,
                "can_install": False,
            }
        raise ValueError(f"不支持的调度后端: {backend}")


# ---------------------------------------------------------------------------
# HTTP Request Handler
# ---------------------------------------------------------------------------


def make_handler(state: WarmupAppState):
    allowed_hosts = {
        f"127.0.0.1:{state.port}",
        f"localhost:{state.port}",
    }
    allowed_origins = {
        f"http://127.0.0.1:{state.port}",
        f"http://localhost:{state.port}",
    }

    class Handler(BaseHTTPRequestHandler):
        server_version = "QuotaWarmupUI/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output quiet unless verbose env is set
            if os.environ.get("QW_SERVER_VERBOSE"):
                super().log_message(format, *args)

        def _send_json(self, code: int, data: Dict[str, Any]) -> None:
            body = (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _check_host(self) -> bool:
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            if host_hdr not in allowed_hosts:
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"ok": False, "error": f"拒绝非本机 Host 请求: {host_hdr}"},
                )
                return False
            return True

        def _check_post_security(self) -> bool:
            if not self._check_host():
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin and origin not in allowed_origins:
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"ok": False, "error": f"拒绝跨源 Origin 请求: {origin}"},
                )
                return False
            token = (self.headers.get("X-QW-Token") or "").strip()
            if not secrets.compare_digest(token, state.csrf_token):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"ok": False, "error": "缺少或无效的会话安全令牌 (X-QW-Token)，请刷新页面重试"},
                )
                return False
            return True

        def _read_json_body(self) -> Dict[str, Any]:
            raw_len = self.headers.get("Content-Length")
            length = int(raw_len) if raw_len and raw_len.isdigit() else 0
            if length > 256 * 1024:
                raise ValueError("请求体过大")
            if length == 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("JSON 请求体必须是对象")
            return data

        def _serve_static(self, rel_path: str) -> None:
            clean = rel_path.lstrip("/") or "index.html"
            candidate = (state.web_dir / clean).resolve()
            try:
                candidate.relative_to(state.web_dir)
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "禁止目录穿越"})
                return
            if not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"文件不存在: {clean}"})
                return
            ctype, _ = mimetypes.guess_type(str(candidate))
            if not ctype:
                ctype = "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if not self._check_host():
                return
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                if path == "/api/bootstrap":
                    cfg, config_exists = state.load_or_default_config()
                    plan = plan_from_saved_config(cfg)
                    doctor = collect_fast_doctor(state.config_path, state.plist_path)
                    wake_cmds = qw.build_pmset_commands(plan.wake_time, plan.wake_days)
                    history = qw.read_history(state.history_path, limit=20)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "token": state.csrf_token,
                            "config_exists": config_exists,
                            "config": cfg,
                            "plan": asdict(plan),
                            "timeline": build_timeline_model(plan),
                            "doctor": doctor,
                            "wake": {
                                "wake_time": plan.wake_time,
                                "wake_days": plan.wake_days,
                                "wake_days_human": qw.days_to_human(plan.wake_days),
                                "commands": wake_cmds,
                                "existing_pmset": doctor["pmset_sched"],
                            },
                            "history": list(reversed(history)),
                        },
                    )
                    return

                if path == "/api/live-quota":
                    force = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
                    self._send_json(HTTPStatus.OK, {"ok": True, **state.get_live_quota(force_refresh=force)})
                    return

                if path == "/api/models":
                    force = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
                    self._send_json(HTTPStatus.OK, {"ok": True, **state.get_agy_models(force_refresh=force)})
                    return

                if path == "/api/schedule":
                    cfg, _ = state.load_or_default_config()
                    backend = qs.get("backend", ["launchd" if platform.system() == "Darwin" else "cron"])[0]
                    preview = state.build_schedule_preview(backend, cfg)
                    self._send_json(HTTPStatus.OK, {"ok": True, **preview})
                    return

                if path == "/api/wake":
                    cfg, _ = state.load_or_default_config()
                    sched = cfg["schedule"]
                    doctor = collect_fast_doctor(state.config_path, state.plist_path)
                    cmds = qw.build_pmset_commands(sched["wake_time"], sched["wake_days"])
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "wake_time": sched["wake_time"],
                            "wake_days": sched["wake_days"],
                            "wake_days_human": qw.days_to_human(sched["wake_days"]),
                            "trigger_time": sched["trigger_time"],
                            "wake_lead_minutes": sched.get("wake_lead_minutes", 2),
                            "commands": cmds,
                            "existing_pmset": doctor["pmset_sched"],
                            "on_ac_power": doctor["on_ac_power"],
                            "power_status": doctor["power_status"],
                        },
                    )
                    return

                if path == "/api/history":
                    limit = int(qs.get("limit", ["20"])[0])
                    limit = max(1, min(limit, 100))
                    recs = qw.read_history(state.history_path, limit=limit)
                    self._send_json(HTTPStatus.OK, {"ok": True, "history": list(reversed(recs))})
                    return

                if path.startswith("/api/"):
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"未知接口: {path}"})
                    return

                self._serve_static(path)
            except Exception as exc:  # noqa: BLE001
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            if not self._check_post_security():
                return
            path = urlparse(self.path).path

            try:
                body = self._read_json_body()

                if path == "/api/plan":
                    plan = plan_from_payload(body)
                    wake_cmds = qw.build_pmset_commands(plan.wake_time, plan.wake_days)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "plan": asdict(plan),
                            "timeline": build_timeline_model(plan),
                            "wake_commands": wake_cmds,
                        },
                    )
                    return

                if path == "/api/config":
                    cfg, plan = state.save_config_from_ui(body)
                    doctor = collect_fast_doctor(state.config_path, state.plist_path)
                    wake_cmds = qw.build_pmset_commands(plan.wake_time, plan.wake_days)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "config": cfg,
                            "plan": asdict(plan),
                            "timeline": build_timeline_model(plan),
                            "doctor": doctor,
                            "wake": {
                                "wake_time": plan.wake_time,
                                "wake_days": plan.wake_days,
                                "wake_days_human": qw.days_to_human(plan.wake_days),
                                "commands": wake_cmds,
                                "existing_pmset": doctor["pmset_sched"],
                            },
                        },
                    )
                    return

                if path == "/api/run":
                    cfg, _ = state.load_or_default_config()
                    dry_run = bool(body.get("dry_run", True))
                    force = bool(body.get("force", False))
                    skip_precheck = bool(body.get("skip_precheck", False))
                    requested = body.get("providers")
                    cfg_provs: Dict[str, Any] = cfg.get("providers", {})
                    if isinstance(requested, list) and requested:
                        targets = [str(p) for p in requested if str(p) in cfg_provs]
                    else:
                        targets = [name for name, pc in cfg_provs.items() if pc.get("enabled", False)]
                    if not targets:
                        raise ValueError("没有已启用的平台可运行，请先勾选并保存配置")

                    env = qw.build_augmented_env(cfg.get("runtime", {}).get("extra_paths"))
                    sandbox_dir = Path(
                        cfg.get("runtime", {}).get("sandbox_dir") or (state.config_path.parent / "sandbox")
                    ).expanduser()
                    window_hours = float(cfg.get("schedule", {}).get("window_hours", 5.0))
                    debounce = int(cfg.get("runtime", {}).get("debounce_minutes", 15))

                    agy_cache = None
                    if any(p in ("agy-gemini", "agy-3p") for p in targets) and not skip_precheck:
                        agy_bin = qw.resolve_binary("agy", env)
                        if agy_bin:
                            agy_cache, _ = qw.fetch_agy_usage(agy_bin, env)

                    results: List[Dict[str, Any]] = []
                    for prov in targets:
                        pcfg = dict(cfg_provs.get(prov, {"enabled": True}))
                        if skip_precheck:
                            pcfg["skip_if_active"] = False
                            pcfg["verify_after"] = False
                        res = qw.run_provider_warmup(
                            prov,
                            pcfg,
                            sandbox_dir=sandbox_dir,
                            history_path=state.history_path,
                            env=env,
                            window_hours=window_hours,
                            debounce_minutes=debounce,
                            dry_run=dry_run,
                            force=force,
                            agy_usage_cache=agy_cache,
                        )
                        results.append(res)
                        if not dry_run:
                            qw.append_history(state.history_path, res)

                    if not dry_run:
                        # Invalidate live quota cache after real run
                        with state._lock:
                            state._quota_cache = None

                    history = qw.read_history(state.history_path, limit=20)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "dry_run": dry_run,
                            "results": results,
                            "history": list(reversed(history)),
                        },
                    )
                    return

                if path == "/api/schedule/install":
                    if not state.config_path.exists():
                        raise ValueError("请先点击「保存配置」，再安装定时任务")
                    cfg = qw.load_config(state.config_path)
                    backend = str(body.get("backend") or "launchd")
                    preview = state.build_schedule_preview(backend, cfg)

                    if backend == "launchd":
                        if platform.system() != "Darwin":
                            raise ValueError("launchd 安装仅支持 macOS")
                        state.history_path.parent.mkdir(parents=True, exist_ok=True)
                        state.plist_path.parent.mkdir(parents=True, exist_ok=True)
                        runner_path = qw.get_launchd_runner_path(state.config_path)
                        qw.stage_launchd_runner((SCRIPTS_DIR / "quota_warmup.py").resolve(), runner_path)
                        uid = os.getuid()
                        subprocess.run(
                            ["launchctl", "bootout", f"gui/{uid}/{qw.LAUNCHD_LABEL}"],
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                        )
                        state.plist_path.write_text(preview["content"], encoding="utf-8")
                        proc = subprocess.run(
                            ["launchctl", "bootstrap", f"gui/{uid}", str(state.plist_path)],
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                        )
                        if proc.returncode != 0:
                            raise RuntimeError(f"launchctl bootstrap 失败: {(proc.stderr or proc.stdout).strip()}")
                        doctor = collect_fast_doctor(state.config_path, state.plist_path)
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "backend": "launchd",
                                "target_path": str(state.plist_path),
                                "message": f"macOS LaunchAgent 已安装并生效：{state.plist_path}",
                                "doctor": doctor,
                            },
                        )
                        return

                    if backend == "antigravity-sidecar":
                        state.sidecar_path.parent.mkdir(parents=True, exist_ok=True)
                        state.sidecar_path.write_text(preview["content"], encoding="utf-8")
                        self._send_json(
                            HTTPStatus.OK,
                            {
                                "ok": True,
                                "backend": "antigravity-sidecar",
                                "target_path": str(state.sidecar_path),
                                "message": "已写入 Antigravity Automation 配置，请前往 Automations 面板手动开启 'Daily AI Quota Warmup'。",
                            },
                        )
                        return

                    raise ValueError(f"后端 '{backend}' 不支持自动安装，请复制生成的命令手动配置")

                if path == "/api/schedule/uninstall":
                    if platform.system() == "Darwin":
                        uid = os.getuid()
                        subprocess.run(
                            ["launchctl", "bootout", f"gui/{uid}/{qw.LAUNCHD_LABEL}"],
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                        )
                    removed = False
                    if state.plist_path.exists():
                        state.plist_path.unlink()
                        removed = True
                    doctor = collect_fast_doctor(state.config_path, state.plist_path)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "removed": removed,
                            "message": "已卸载 macOS LaunchAgent 定时任务（如曾设置 pmset，请手动执行 sudo pmset repeat cancel）",
                            "doctor": doctor,
                        },
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"未知接口: {path}"})
            except Exception as exc:  # noqa: BLE001
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})

    return Handler


# ---------------------------------------------------------------------------
# Server Startup Helpers
# ---------------------------------------------------------------------------


def find_available_port(host: str, preferred_port: int) -> int:
    """Return preferred_port if free, otherwise ask the OS for an ephemeral port."""
    for port_try in (preferred_port, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port_try))
                return int(s.getsockname()[1])
            except OSError:
                continue
    raise RuntimeError("无法在 127.0.0.1 上绑定本地端口")


def create_server(
    *,
    port: int = DEFAULT_PORT,
    config_path: Path = qw.DEFAULT_CONFIG_PATH,
    history_path: Path = qw.DEFAULT_HISTORY_PATH,
    plist_path: Path = qw.DEFAULT_PLIST_PATH,
    sidecar_path: Path = qw.DEFAULT_ANTIGRAVITY_SIDECAR_PATH,
    web_dir: Path = DEFAULT_WEB_DIR,
) -> Tuple[ThreadingHTTPServer, WarmupAppState]:
    """Instantiate a ready-to-serve ThreadingHTTPServer bound strictly to 127.0.0.1."""
    if not (web_dir / "index.html").is_file():
        raise FileNotFoundError(f"未找到前端入口文件: {web_dir / 'index.html'}")
    actual_port = find_available_port(DEFAULT_HOST, port)
    state = WarmupAppState(
        config_path=config_path,
        history_path=history_path,
        plist_path=plist_path,
        sidecar_path=sidecar_path,
        web_dir=web_dir,
        host=DEFAULT_HOST,
        port=actual_port,
    )
    httpd = ThreadingHTTPServer((DEFAULT_HOST, actual_port), make_handler(state))
    httpd.daemon_threads = True
    return httpd, state


def serve(
    *,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    config_path: Path = qw.DEFAULT_CONFIG_PATH,
    history_path: Path = qw.DEFAULT_HISTORY_PATH,
    web_dir: Path = DEFAULT_WEB_DIR,
) -> int:
    httpd, state = create_server(
        port=port,
        config_path=config_path,
        history_path=history_path,
        web_dir=web_dir,
    )
    url = f"http://{state.host}:{state.port}/"
    print(f"[Quota Warmup UI] 本地控制面板已启动: {url}", flush=True)
    print(f"                  静态资源目录      : {state.web_dir}", flush=True)
    print(f"                  配置文件路径      : {state.config_path}", flush=True)
    print("                  按 Ctrl+C 可停止本地服务。", flush=True)
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[Quota Warmup UI] 已停止本地服务。")
    finally:
        httpd.server_close()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="quota_warmup_server.py",
        description="Start the local interactive Web UI server for Quota Warmup.",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"本地监听端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--no-open", action="store_true", help="仅启动服务，不自动调用系统默认浏览器打开")
    parser.add_argument("--config", default=str(qw.DEFAULT_CONFIG_PATH), help="配置文件路径")
    parser.add_argument("--history", default=str(qw.DEFAULT_HISTORY_PATH), help="历史日志路径")
    parser.add_argument("--web-dir", default=str(DEFAULT_WEB_DIR), help="前端静态资源目录")
    args = parser.parse_args(argv)
    return serve(
        port=args.port,
        open_browser=not args.no_open,
        config_path=Path(args.config).expanduser(),
        history_path=Path(args.history).expanduser(),
        web_dir=Path(args.web_dir).expanduser(),
    )


if __name__ == "__main__":
    sys.exit(main())

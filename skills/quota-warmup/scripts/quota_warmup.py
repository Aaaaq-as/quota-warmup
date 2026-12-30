#!/usr/bin/env python3
"""
quota_warmup.py — Multi-platform AI 5-hour quota pre-warming engine.

Triggers a minimal-token request on a user-configured schedule before work starts
so that rolling/fixed 5-hour usage windows begin ticking early and refresh right
after the user's first work block.

Zero third-party dependencies (Python 3.9+ stdlib only).
Supported providers: agy-gemini, agy-3p, claude, codex, custom.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import shlex
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

APP_NAME = "quota-warmup"
VERSION = "0.2.0"
LAUNCHD_LABEL = "dev.quota-warmup.agent"
DEFAULT_STATE_DIR = Path.home() / ".quota-warmup"
DEFAULT_CONFIG_PATH = DEFAULT_STATE_DIR / "config.json"
DEFAULT_LOG_DIR = DEFAULT_STATE_DIR / "logs"
DEFAULT_HISTORY_PATH = DEFAULT_LOG_DIR / "history.jsonl"
DEFAULT_SANDBOX_DIR = DEFAULT_STATE_DIR / "sandbox"
DEFAULT_RUNNER_DIR = DEFAULT_STATE_DIR / "bin"
DEFAULT_PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
DEFAULT_ANTIGRAVITY_SIDECAR_PATH = (
    Path.home() / ".gemini" / "config" / "sidecars" / "quota-warmup" / "sidecar.json"
)

DAY_NAME_TO_NUM = {
    "sun": 0,
    "sunday": 0,
    "mon": 1,
    "monday": 1,
    "tue": 2,
    "tues": 2,
    "tuesday": 2,
    "wed": 3,
    "wednesday": 3,
    "thu": 4,
    "thur": 4,
    "thurs": 4,
    "thursday": 4,
    "fri": 5,
    "friday": 5,
    "sat": 6,
    "saturday": 6,
}
NUM_TO_DAY_SHORT = {
    0: "Sun",
    1: "Mon",
    2: "Tue",
    3: "Wed",
    4: "Thu",
    5: "Fri",
    6: "Sat",
}
NUM_TO_PMSET_LETTER = {
    0: "U",
    1: "M",
    2: "T",
    3: "W",
    4: "R",
    5: "F",
    6: "S",
}
PMSET_ORDER = [1, 2, 3, 4, 5, 6, 0]  # M T W R F S U

ALL_SUPPORTED_PROVIDERS = ("agy-gemini", "agy-3p", "claude", "codex", "custom")


# ---------------------------------------------------------------------------
# Time & Schedule Planning Utilities
# ---------------------------------------------------------------------------


def parse_hhmm(value: str) -> Tuple[int, int]:
    """Parse 'HH:MM' (24-hour) into (hour, minute)."""
    text = value.strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"时间格式无效 '{value}'，请使用 24 小时制 HH:MM（例如 11:00 或 07:02）")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ValueError(f"时间格式无效 '{value}'，小时和分钟必须是整数") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"时间超出范围 '{value}'，小时应为 00-23，分钟应为 00-59")
    return hour, minute


def format_hhmm(total_minutes: int) -> str:
    """Format minute-of-day (modulo 1440) as 'HH:MM'."""
    m = total_minutes % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_days(spec: str) -> List[int]:
    """
    Parse day specification into sorted unique weekday ints (0=Sun .. 6=Sat).

    Supports: daily / all / *, weekdays, weekends, or comma-separated names/ints.
    """
    raw = spec.strip().lower()
    if raw in ("daily", "all", "*", "everyday"):
        return [0, 1, 2, 3, 4, 5, 6]
    if raw in ("weekdays", "workdays", "mon-fri"):
        return [1, 2, 3, 4, 5]
    if raw in ("weekends", "sat-sun"):
        return [0, 6]

    result = set()
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        if tok.isdigit():
            num = int(tok)
            if num == 7:
                num = 0
            if not (0 <= num <= 6):
                raise ValueError(f"星期编号无效 '{tok}'，应为 0(周日)-6(周六)")
            result.add(num)
        elif tok in DAY_NAME_TO_NUM:
            result.add(DAY_NAME_TO_NUM[tok])
        else:
            raise ValueError(
                f"无法识别的星期名称 '{tok}'，支持 daily/weekdays/weekends 或 mon,tue,wed,thu,fri,sat,sun"
            )
    if not result:
        raise ValueError("至少需要指定一个星期")
    return sorted(result)


def shift_days(days: Sequence[int], day_shift: int) -> List[int]:
    """Shift weekday indices by day_shift (e.g., -1 for previous evening)."""
    if len(set(days)) == 7:
        return [0, 1, 2, 3, 4, 5, 6]
    return sorted({(d + day_shift) % 7 for d in days})


def days_to_cron_field(days: Sequence[int]) -> str:
    """Convert weekday list to a compact cron day-of-week field."""
    uniq = sorted(set(days))
    if uniq == [0, 1, 2, 3, 4, 5, 6]:
        return "*"
    if uniq == [1, 2, 3, 4, 5]:
        return "1-5"
    return ",".join(str(d) for d in uniq)


def days_to_pmset_string(days: Sequence[int]) -> str:
    """Convert weekday list to macOS pmset repeat weekday string (e.g. 'MTWRFSU')."""
    uniq = set(days)
    return "".join(NUM_TO_PMSET_LETTER[d] for d in PMSET_ORDER if d in uniq)


def days_to_human(days: Sequence[int]) -> str:
    uniq = sorted(set(days))
    if uniq == [0, 1, 2, 3, 4, 5, 6]:
        return "每天 (Daily)"
    if uniq == [1, 2, 3, 4, 5]:
        return "工作日 (Mon-Fri)"
    if uniq == [0, 6]:
        return "周末 (Sat-Sun)"
    return ", ".join(NUM_TO_DAY_SHORT[d] for d in uniq)


def detect_iana_timezone() -> str:
    """Best-effort detection of host IANA timezone name (e.g. 'Asia/Shanghai')."""
    tz_env = os.environ.get("TZ", "").strip()
    if tz_env and "/" in tz_env and not tz_env.startswith(":"):
        return tz_env

    localtime_path = Path("/etc/localtime")
    if localtime_path.exists():
        try:
            resolved = os.path.realpath(str(localtime_path))
            marker = "zoneinfo/"
            if marker in resolved:
                return resolved.split(marker, 1)[1]
        except OSError:
            pass

    etc_tz = Path("/etc/timezone")
    if etc_tz.exists():
        try:
            val = etc_tz.read_text(encoding="utf-8").strip()
            if val:
                return val
        except OSError:
            pass

    return "UTC"


def parse_iso_utc(ts: str) -> Optional[datetime]:
    """Parse ISO-8601 timestamp (including trailing 'Z') on Python 3.9+."""
    if not ts:
        return None
    normalized = ts.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def format_local_dt(dt_utc: datetime) -> str:
    """Render a UTC datetime in local machine timezone."""
    return dt_utc.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


@dataclass
class SchedulePlan:
    work_start: Optional[str]
    refresh_target: str
    trigger_time: str
    trigger_days: List[int]
    trigger_day_shift: int
    wake_time: str
    wake_days: List[int]
    wake_day_shift: int
    window_hours: float
    buffer_minutes: int
    safety_offset_minutes: int
    wake_lead_minutes: int
    usable_round1_minutes: Optional[int]
    warnings: List[str] = field(default_factory=list)


def compute_schedule(
    *,
    work_start: Optional[str] = None,
    buffer_minutes: Optional[int] = None,
    refresh_at: Optional[str] = None,
    trigger_at: Optional[str] = None,
    window_hours: float = 5.0,
    safety_offset_minutes: int = 2,
    wake_lead_minutes: int = 2,
    days_spec: str = "daily",
) -> SchedulePlan:
    """
    Compute exact pre-warm trigger time and macOS wake time from user's routine.

    Priority:
      1) Explicit `trigger_at` (validates against `work_start` if also given)
      2) `work_start` + `refresh_at`
      3) `work_start` + `buffer_minutes` (default 60 min)
    """
    if window_hours <= 0 or window_hours > 24:
        raise ValueError("window_hours 必须在 (0, 24] 之间")
    if safety_offset_minutes < 0 or safety_offset_minutes > 30:
        raise ValueError("safety_offset_minutes 应在 0 到 30 分钟之间")
    if wake_lead_minutes < 0 or wake_lead_minutes > 30:
        raise ValueError("wake_lead_minutes 应在 0 到 30 分钟之间")

    window_minutes = int(round(window_hours * 60))
    base_days = parse_days(days_spec)
    warnings: List[str] = []

    if trigger_at:
        th, tm = parse_hhmm(trigger_at)
        trig_raw = th * 60 + tm
        trig_day_shift = 0
        expected_refresh_raw = trig_raw + window_minutes
        refresh_str = format_hhmm(expected_refresh_raw)
        usable_round1: Optional[int] = None
        computed_buffer = 0

        if work_start:
            wh, wm = parse_hhmm(work_start)
            work_raw = wh * 60 + wm
            # Distance from trigger to work_start forward in time (0..1439)
            elapsed_before_work = (work_raw - trig_raw) % 1440
            if elapsed_before_work >= window_minutes:
                warnings.append(
                    f"注意：在 {trigger_at} 激活时，{window_hours:g} 小时窗口会在 {refresh_str} 到期，"
                    f"而你 {work_start} 才开始干活——第一轮额度会直接空转过期！"
                    f"建议把激活时间往后调到 {format_hhmm(work_raw + 60 - window_minutes + safety_offset_minutes)} 左右。"
                )
                usable_round1 = 0
            else:
                usable_round1 = window_minutes - elapsed_before_work
                computed_buffer = usable_round1
                if usable_round1 < 20:
                    warnings.append(
                        f"首轮可用缓冲仅有 {usable_round1} 分钟（{work_start} ~ {refresh_str}），"
                        "如果不小心晚起几分钟就容易错过第一轮额度。"
                    )
        else:
            computed_buffer = 60

        wake_raw = trig_raw - wake_lead_minutes
        wake_extra_shift, wake_mod = divmod(wake_raw, 1440)
        total_wake_shift = trig_day_shift + wake_extra_shift
        return SchedulePlan(
            work_start=work_start,
            refresh_target=refresh_str,
            trigger_time=format_hhmm(trig_raw),
            trigger_days=shift_days(base_days, trig_day_shift),
            trigger_day_shift=trig_day_shift,
            wake_time=format_hhmm(wake_mod),
            wake_days=shift_days(base_days, total_wake_shift),
            wake_day_shift=total_wake_shift,
            window_hours=window_hours,
            buffer_minutes=computed_buffer,
            safety_offset_minutes=0,
            wake_lead_minutes=wake_lead_minutes,
            usable_round1_minutes=usable_round1,
            warnings=warnings,
        )

    if not work_start:
        raise ValueError("必须提供 --work-start 或 --trigger-at")

    wh, wm = parse_hhmm(work_start)
    work_raw = wh * 60 + wm

    if refresh_at:
        rh, rm = parse_hhmm(refresh_at)
        refresh_raw = rh * 60 + rm
        delta = (refresh_raw - work_raw) % 1440
        if delta == 0:
            raise ValueError(
                f"期望刷新时间 {refresh_at} 与开工时间 {work_start} 相同，第一轮可用时长为 0，请至少预留 15~60 分钟缓冲。"
            )
        if delta >= window_minutes:
            raise ValueError(
                f"从开工时间 {work_start} 到刷新时间 {refresh_at} 间隔 {delta} 分钟，"
                f"已大于等于窗口长度 {window_minutes} 分钟，无需提前预热。"
            )
        effective_buffer = delta
    else:
        effective_buffer = 60 if buffer_minutes is None else buffer_minutes
        if effective_buffer <= 0:
            raise ValueError("buffer_minutes 必须大于 0（否则第一轮额度在起床前就过期了）")
        if effective_buffer >= window_minutes:
            raise ValueError(
                f"buffer_minutes ({effective_buffer}m) 必须小于窗口总时长 ({window_minutes}m)"
            )

    if effective_buffer < 20:
        warnings.append(
            f"首轮缓冲只有 {effective_buffer} 分钟，建议至少设 45~90 分钟以免稍晚开工错过第一轮额度。"
        )

    # trigger = work_start + buffer - window + safety_offset
    trig_unwrapped = work_raw + effective_buffer - window_minutes + safety_offset_minutes
    trig_day_shift, trig_mod = divmod(trig_unwrapped, 1440)
    expected_refresh_mod = (trig_mod + window_minutes) % 1440

    wake_unwrapped = trig_unwrapped - wake_lead_minutes
    wake_day_shift, wake_mod = divmod(wake_unwrapped, 1440)

    if trig_day_shift < 0:
        warnings.append(
            f"由于开工时间较早（{work_start}），预热触发点跨到了前一天晚上 {format_hhmm(trig_mod)}，"
            "已自动将触发星期整体前移一天。"
        )

    return SchedulePlan(
        work_start=work_start,
        refresh_target=format_hhmm(expected_refresh_mod),
        trigger_time=format_hhmm(trig_mod),
        trigger_days=shift_days(base_days, trig_day_shift),
        trigger_day_shift=trig_day_shift,
        wake_time=format_hhmm(wake_mod),
        wake_days=shift_days(base_days, wake_day_shift),
        wake_day_shift=wake_day_shift,
        window_hours=window_hours,
        buffer_minutes=effective_buffer,
        safety_offset_minutes=safety_offset_minutes,
        wake_lead_minutes=wake_lead_minutes,
        usable_round1_minutes=effective_buffer + safety_offset_minutes,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Environment & Binary Resolution
# ---------------------------------------------------------------------------


def build_augmented_env(extra_paths: Optional[Sequence[str]] = None) -> Dict[str, str]:
    """Return process env with standard user CLI paths injected for launchd/cron."""
    env = os.environ.copy()
    home = str(Path.home())
    candidates = [
        f"{home}/.local/bin",
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    if extra_paths:
        candidates = list(extra_paths) + candidates

    current = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    merged: List[str] = []
    for item in current + candidates:
        if item and item not in merged:
            merged.append(item)
    env["PATH"] = os.pathsep.join(merged)
    return env


def resolve_binary(name: str, env: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Find executable using augmented PATH."""
    use_env = env or build_augmented_env()
    return shutil.which(name, path=use_env.get("PATH"))


def wait_for_network(
    timeout_seconds: int = 45,
    hosts: Sequence[Tuple[str, int]] = (("1.1.1.1", 443), ("8.8.8.8", 443)),
) -> bool:
    """
    Wait until outbound TCP connectivity is available (handles macOS sleep wake delay).
    Returns True if reachable, False on timeout.
    """
    if timeout_seconds <= 0:
        return True
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        for host, port in hosts:
            try:
                with socket.create_connection((host, port), timeout=3):
                    return True
            except OSError:
                continue
        time.sleep(2)
    return False


# ---------------------------------------------------------------------------
# Antigravity Usage Probe (Zero-Token Live 5h Window Check)
# ---------------------------------------------------------------------------


@dataclass
class QuotaBucketStatus:
    bucket_id: str
    group_name: str
    remaining_fraction: Optional[float]
    reset_time_iso: Optional[str]
    active: bool
    description: str = ""
    source: str = "agy"  # 'agy' | 'codex' | 'claude'
    kind: str = "5h"  # '5h' | 'weekly'
    precision: str = "live"  # 'live' | 'snapshot' | 'estimated'
    observed_time_iso: Optional[str] = None


def parse_agy_usage_json(raw_json: str, now_utc: Optional[datetime] = None) -> Dict[str, QuotaBucketStatus]:
    """Parse `agy usage --json` stdout into a map keyed by bucket id ('gemini-5h', '3p-5h', etc.)."""
    now = now_utc or datetime.now(timezone.utc)
    payload = json.loads(raw_json)
    groups = payload.get("command", {}).get("data", {}).get("groups", [])
    result: Dict[str, QuotaBucketStatus] = {}
    for group in groups:
        gname = str(group.get("name", ""))
        for bucket in group.get("buckets", []):
            bid = str(bucket.get("id", ""))
            window = str(bucket.get("window", ""))
            rem = float(bucket.get("remaining_fraction", 1.0))
            reset_iso = bucket.get("reset_time") or None
            desc = str(bucket.get("description", ""))
            reset_dt = parse_iso_utc(reset_iso) if reset_iso else None
            is_active = bool(reset_dt is not None and reset_dt > now)
            status = QuotaBucketStatus(
                bucket_id=bid or f"{gname.lower()}-{window}",
                group_name=gname,
                remaining_fraction=rem,
                reset_time_iso=reset_iso,
                active=is_active,
                description=desc,
                source="agy",
                kind="weekly" if "week" in (bid + window).lower() else "5h",
                precision="live",
            )
            if bid:
                result[bid] = status
            # Also store semantic fallback keys
            if window == "5h":
                if "gemini" in gname.lower() and "gemini-5h" not in result:
                    result["gemini-5h"] = status
                elif ("claude" in gname.lower() or "gpt" in gname.lower()) and "3p-5h" not in result:
                    result["3p-5h"] = status
    return result


def fetch_agy_usage(
    agy_bin: str,
    env: Dict[str, str],
    timeout_sec: int = 30,
) -> Tuple[Optional[Dict[str, QuotaBucketStatus]], Optional[str]]:
    """Run `agy usage --json` and return parsed bucket status map or error string."""
    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return None, f"agy usage 超时 ({timeout_sec}s)"
    except OSError as exc:
        return None, f"执行 agy usage 失败: {exc}"

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()[:200]
        return None, f"agy usage 返回非零状态 ({proc.returncode}): {err}"

    try:
        return parse_agy_usage_json(proc.stdout), None
    except (ValueError, KeyError, TypeError) as exc:
        return None, f"解析 agy usage JSON 失败: {exc}"


# ---------------------------------------------------------------------------
# Codex Local Rate-Limit Snapshot Probe & Claude Code Local Activity Probe
# ---------------------------------------------------------------------------


def _read_tail_lines(path: Path, max_bytes: int = 262144) -> List[str]:
    """Read up to max_bytes from the end of a text file safely."""
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            chunk = fh.read()
        text = chunk.decode("utf-8", errors="ignore")
        lines = text.splitlines()
        return lines[1:] if size > max_bytes and len(lines) > 1 else lines
    except OSError:
        return []


def parse_codex_rate_limits(
    rate_limits: Dict[str, Any],
    *,
    observed_iso: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> List[QuotaBucketStatus]:
    """Convert Codex `rate_limits` payload into 5h and weekly QuotaBucketStatus entries."""
    now = now_utc or datetime.now(timezone.utc)
    buckets: List[QuotaBucketStatus] = []
    plan_type = str(rate_limits.get("plan_type") or "").strip()
    label = f"OpenAI Codex ({plan_type})" if plan_type else "OpenAI Codex"

    for slot, default_kind, bid in (
        ("primary", "5h", "codex-5h"),
        ("secondary", "weekly", "codex-weekly"),
    ):
        entry = rate_limits.get(slot)
        if not isinstance(entry, dict):
            continue
        used_raw = entry.get("used_percent")
        resets_raw = entry.get("resets_at")
        win_min = entry.get("window_minutes")
        if used_raw is None:
            continue
        try:
            used_pct = float(used_raw)
        except (TypeError, ValueError):
            continue

        reset_dt: Optional[datetime] = None
        if isinstance(resets_raw, (int, float)) and resets_raw > 0:
            reset_dt = datetime.fromtimestamp(float(resets_raw), tz=timezone.utc)
        elif isinstance(resets_raw, str):
            reset_dt = parse_iso_utc(resets_raw)

        kind = default_kind
        if isinstance(win_min, (int, float)):
            kind = "weekly" if win_min >= 1440 else "5h"

        if reset_dt is not None and reset_dt > now:
            rem_frac = max(0.0, min(1.0, (100.0 - used_pct) / 100.0))
            active = True
            reset_iso = reset_dt.isoformat().replace("+00:00", "Z")
        else:
            # Past reset time: window has already rolled over to 100% idle
            rem_frac = 1.0
            active = False
            reset_iso = None

        buckets.append(
            QuotaBucketStatus(
                bucket_id=bid,
                group_name=label,
                remaining_fraction=rem_frac,
                reset_time_iso=reset_iso,
                active=active,
                description=f"Local Codex session snapshot ({slot})",
                source="codex",
                kind=kind,
                precision="snapshot",
                observed_time_iso=observed_iso,
            )
        )
    return buckets


def fetch_codex_local_quota(
    codex_home: Optional[Path] = None,
    now_utc: Optional[datetime] = None,
) -> Tuple[List[QuotaBucketStatus], Optional[str]]:
    """
    Read the latest passive `rate_limits` snapshot written by Codex CLI under
    `$CODEX_HOME/sessions/`. Zero network calls, zero tokens, zero auth reads.
    """
    now = now_utc or datetime.now(timezone.utc)
    base = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    sessions_dir = base / "sessions"
    if not sessions_dir.is_dir():
        return [], "No local Codex sessions found"

    jsonl_files: List[Tuple[float, Path]] = []
    for root, _, names in os.walk(sessions_dir):
        for name in names:
            if name.endswith(".jsonl"):
                p = Path(root) / name
                try:
                    jsonl_files.append((p.stat().st_mtime, p))
                except OSError:
                    continue

    if not jsonl_files:
        return [], "No Codex session logs yet"

    jsonl_files.sort(key=lambda item: item[0], reverse=True)

    best_ts: Optional[datetime] = None
    best_iso: Optional[str] = None
    best_rl: Optional[Dict[str, Any]] = None

    for mtime, fpath in jsonl_files[:10]:
        lines = _read_tail_lines(fpath)
        file_rl: Optional[Dict[str, Any]] = None
        file_iso: Optional[str] = None
        for line in reversed(lines):
            if "rate_limits" not in line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            payload = obj.get("payload")
            rl = payload.get("rate_limits") if isinstance(payload, dict) else None
            if not isinstance(rl, dict):
                rl = obj.get("rate_limits") if isinstance(obj.get("rate_limits"), dict) else None
            if not isinstance(rl, dict) or not rl.get("primary"):
                continue
            # Prefer primary Codex limit_id over sub-feature limits when present
            if rl.get("limit_id") not in (None, "codex") and file_rl is not None:
                continue
            file_rl = rl
            file_iso = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
            if rl.get("limit_id") in (None, "codex"):
                break

        if file_rl is not None:
            obs_dt = parse_iso_utc(file_iso) if file_iso else datetime.fromtimestamp(mtime, tz=timezone.utc)
            if obs_dt is None:
                obs_dt = datetime.fromtimestamp(mtime, tz=timezone.utc)
            obs_iso = obs_dt.isoformat().replace("+00:00", "Z")
            if best_ts is None or obs_dt > best_ts:
                best_ts = obs_dt
                best_iso = obs_iso
                best_rl = file_rl

    if not best_rl:
        return [], "No rate_limits events found in recent Codex sessions"

    return parse_codex_rate_limits(best_rl, observed_iso=best_iso, now_utc=now), None


def fetch_claude_local_quota(
    claude_home: Optional[Path] = None,
    history_path: Optional[Path] = None,
    window_hours: float = 5.0,
    now_utc: Optional[datetime] = None,
) -> Tuple[List[QuotaBucketStatus], Optional[str]]:
    """
    Estimate Claude Code's active 5-hour session window strictly from local activity
    timestamps (`~/.claude/projects/*/*.jsonl` + quota-warmup history).
    Does NOT fabricate a remaining percentage or access Keychain credentials.
    """
    now = now_utc or datetime.now(timezone.utc)
    base = claude_home or Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()
    win_delta = timedelta(hours=window_hours)
    lookback_cutoff = now - (win_delta * 2)

    timestamps: List[datetime] = []

    projects_dir = base / "projects"
    if projects_dir.is_dir():
        cutoff_epoch = lookback_cutoff.timestamp()
        recent_files: List[Tuple[float, Path]] = []
        for root, _, names in os.walk(projects_dir):
            for name in names:
                if name.endswith(".jsonl"):
                    p = Path(root) / name
                    try:
                        mt = p.stat().st_mtime
                        if mt >= cutoff_epoch:
                            recent_files.append((mt, p))
                    except OSError:
                        continue
        recent_files.sort(key=lambda item: item[0], reverse=True)
        for mt, fpath in recent_files[:12]:
            file_had_ts = False
            for line in _read_tail_lines(fpath, max_bytes=131072):
                if '"timestamp"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                ts_raw = obj.get("timestamp") if isinstance(obj, dict) else None
                if isinstance(ts_raw, str):
                    dt = parse_iso_utc(ts_raw)
                    if dt and lookback_cutoff <= dt <= now + timedelta(minutes=5):
                        timestamps.append(dt)
                        file_had_ts = True
            if not file_had_ts:
                timestamps.append(datetime.fromtimestamp(mt, tz=timezone.utc))

    # Also include confirmed Claude warmups from local history.jsonl
    hist = history_path or DEFAULT_HISTORY_PATH
    for rec in read_history(hist, limit=40):
        if rec.get("provider") == "claude" and rec.get("status") == "warmed":
            dt = parse_iso_utc(str(rec.get("timestamp_utc", "")))
            if dt and lookback_cutoff <= dt <= now + timedelta(minutes=5):
                timestamps.append(dt)

    if not base.exists() and not timestamps:
        return [], "Claude Code local directory not found"

    timestamps.sort()
    # Keep timestamps within the active 5h lookback from now
    recent_active = [t for t in timestamps if (now - t) < win_delta]
    if not recent_active:
        last_obs = timestamps[-1].isoformat().replace("+00:00", "Z") if timestamps else None
        return [
            QuotaBucketStatus(
                bucket_id="claude-5h",
                group_name="Claude Code",
                remaining_fraction=None,
                reset_time_iso=None,
                active=False,
                description="Estimated from local logs (CLI has no % API)",
                source="claude",
                kind="5h",
                precision="estimated",
                observed_time_iso=last_obs,
            )
        ], None

    # Walk backwards from latest activity to find the start of the active 5h session cluster
    cluster_start = recent_active[-1]
    for prev in reversed(timestamps):
        if prev > cluster_start:
            continue
        if (cluster_start - prev) < win_delta:
            cluster_start = prev
        else:
            break

    est_reset = cluster_start + win_delta
    is_active = est_reset > now
    return [
        QuotaBucketStatus(
            bucket_id="claude-5h",
            group_name="Claude Code",
            remaining_fraction=None,
            reset_time_iso=est_reset.isoformat().replace("+00:00", "Z") if is_active else None,
            active=is_active,
            description="Estimated from local activity (CLI has no % API)",
            source="claude",
            kind="5h",
            precision="estimated",
            observed_time_iso=recent_active[-1].isoformat().replace("+00:00", "Z"),
        )
    ], None


# ---------------------------------------------------------------------------
# Provider Command Builders & Output Parsers
# ---------------------------------------------------------------------------


def build_provider_command(
    provider: str,
    provider_cfg: Dict[str, Any],
    sandbox_dir: Path,
    env: Dict[str, str],
) -> Tuple[List[str], Optional[str]]:
    """
    Build the exact minimal-token CLI command for a provider.
    Returns (argv, error_message).
    """
    prompt = str(provider_cfg.get("prompt") or "Reply with OK only.")
    model = provider_cfg.get("model")

    if provider in ("agy-gemini", "agy-3p"):
        agy_bin = provider_cfg.get("bin") or resolve_binary("agy", env)
        if not agy_bin:
            return [], "未找到 agy 可执行文件"
        cmd = [
            agy_bin,
            "-p",
            "--disable-slash-commands",
            "--effort",
            str(provider_cfg.get("effort") or "low"),
            "--output-format",
            "json",
            "--print-timeout",
            f"{int(provider_cfg.get('timeout_seconds', 60))}s",
        ]
        if model:
            cmd.extend(["--model", str(model)])
        elif provider == "agy-3p":
            return [], "agy-3p 需要在配置中显式指定 Claude/GPT 模型（例如 claude-sonnet-5-5-low，可通过 `agy models` 查看）"
        cmd.append(prompt)
        return cmd, None

    if provider == "claude":
        claude_bin = provider_cfg.get("bin") or resolve_binary("claude", env)
        if not claude_bin:
            return [], "未找到 claude 可执行文件"
        cmd = [
            claude_bin,
            "-p",
            "--no-session-persistence",
            "--tools",
            "",
            "--strict-mcp-config",
            "--system-prompt",
            "Reply with OK only.",
            "--effort",
            str(provider_cfg.get("effort") or "low"),
            "--permission-prompts",
            "none",
            "--output-format",
            "json",
        ]
        if model:
            cmd.extend(["--model", str(model)])
        cmd.append("OK")
        return cmd, None

    if provider == "codex":
        codex_bin = provider_cfg.get("bin") or resolve_binary("codex", env)
        if not codex_bin:
            return [], "未找到 codex 可执行文件"
        cmd = [
            codex_bin,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--no-read-memories",
            "--no-subagents",
            "--ignore-rules",
            "--effort",
            str(provider_cfg.get("effort") or "low"),
            "--reasoning-summary",
            "none",
            "--verbosity",
            "low",
            "-s",
            "read-only",
            "-C",
            str(sandbox_dir),
            "--json",
        ]
        if model:
            cmd.extend(["-m", str(model)])
        cmd.append(prompt)
        return cmd, None

    if provider == "custom":
        raw_cmd = provider_cfg.get("command")
        if not isinstance(raw_cmd, list) or not raw_cmd:
            return [], "custom provider 需要在配置中提供非空 command 数组"
        return [str(x) for x in raw_cmd], None

    return [], f"不支持的 provider: {provider}"


def parse_provider_output(provider: str, stdout: str) -> Dict[str, Any]:
    """Best-effort extract token usage and response snippet from CLI output."""
    info: Dict[str, Any] = {}
    text = stdout.strip()
    if not text:
        return info

    if provider in ("agy-gemini", "agy-3p"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                usage = data.get("usage")
                if isinstance(usage, dict):
                    info["usage"] = usage
                if "response" in data:
                    info["reply"] = str(data["response"])[:120]
                if "status" in data:
                    info["cli_status"] = data["status"]
        except ValueError:
            info["reply"] = text[:120]
        return info

    if provider == "claude":
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                usage = data.get("usage")
                if isinstance(usage, dict):
                    info["usage"] = {
                        "input_tokens": usage.get("input_tokens"),
                        "output_tokens": usage.get("output_tokens"),
                        "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                        "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                    }
                if "total_cost_usd" in data:
                    info["cost_usd"] = data["total_cost_usd"]
                if "result" in data:
                    info["reply"] = str(data["result"])[:120]
                if data.get("is_error"):
                    info["cli_error"] = True
        except ValueError:
            info["reply"] = text[:120]
        return info

    if provider == "codex":
        usage: Dict[str, Any] = {}
        reply = ""
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                evt = json.loads(line)
            except ValueError:
                continue
            if not isinstance(evt, dict):
                continue
            if isinstance(evt.get("usage"), dict):
                usage = evt["usage"]
            item = evt.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                if item.get("text"):
                    reply = str(item["text"])[:120]
            elif evt.get("type") == "message" and evt.get("content"):
                reply = str(evt["content"])[:120]
        if usage:
            info["usage"] = usage
        if reply:
            info["reply"] = reply
        return info

    info["reply"] = text[:120]
    return info


# ---------------------------------------------------------------------------
# Config & History Persistence
# ---------------------------------------------------------------------------


def default_config(
    plan: SchedulePlan,
    providers: Sequence[str],
    timezone_name: str,
    agy_gemini_model: Optional[str] = "gemini-4-carbon-low",
    agy_3p_model: Optional[str] = "claude-sonnet-5-5-low",
    claude_model: Optional[str] = "haiku",
    codex_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Create canonical config JSON dict."""
    prov_map: Dict[str, Any] = {}
    for p in providers:
        if p == "agy-gemini":
            prov_map[p] = {
                "enabled": True,
                "model": agy_gemini_model,
                "effort": "low",
                "prompt": "Reply with OK only.",
                "skip_if_active": True,
                "verify_after": True,
                "timeout_seconds": 60,
            }
        elif p == "agy-3p":
            prov_map[p] = {
                "enabled": True,
                "model": agy_3p_model,
                "effort": "low",
                "prompt": "Reply with OK only.",
                "skip_if_active": True,
                "verify_after": True,
                "timeout_seconds": 60,
            }
        elif p == "claude":
            prov_map[p] = {
                "enabled": True,
                "model": claude_model,
                "effort": "low",
                "timeout_seconds": 60,
            }
        elif p == "codex":
            prov_map[p] = {
                "enabled": True,
                "model": codex_model,
                "effort": "low",
                "prompt": "Reply with OK only.",
                "timeout_seconds": 60,
            }
        elif p == "custom":
            prov_map[p] = {
                "enabled": False,
                "command": [],
                "timeout_seconds": 60,
            }

    return {
        "version": 1,
        "timezone": timezone_name,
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
        },
        "runtime": {
            "wait_network_seconds": 45,
            "debounce_minutes": 15,
            "sandbox_dir": str(DEFAULT_SANDBOX_DIR),
        },
        "providers": prov_map,
    }


def load_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(
            f"配置文件不存在: {config_path}\n请先运行 `quota_warmup.py configure ...` 生成配置。"
        )
    return json.loads(config_path.read_text(encoding="utf-8"))


def save_config(config_path: Path, cfg: Dict[str, Any]) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def append_history(history_path: Path, record: Dict[str, Any]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_history(history_path: Path, limit: int = 20) -> List[Dict[str, Any]]:
    if not history_path.exists():
        return []
    lines = history_path.read_text(encoding="utf-8").splitlines()
    records: List[Dict[str, Any]] = []
    for line in lines[-max(limit * 3, 50) :]:
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return records[-limit:]


def was_recently_warmed(
    history_path: Path,
    provider: str,
    debounce_minutes: int,
    now_utc: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    """Return latest 'warmed' record if provider succeeded within debounce_minutes."""
    if debounce_minutes <= 0:
        return None
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=debounce_minutes)
    for rec in reversed(read_history(history_path, limit=50)):
        if rec.get("provider") != provider:
            continue
        if rec.get("status") != "warmed":
            continue
        ts = parse_iso_utc(str(rec.get("timestamp_utc", "")))
        if ts and ts >= cutoff:
            return rec
    return None


# ---------------------------------------------------------------------------
# Execution Runner
# ---------------------------------------------------------------------------


def run_provider_warmup(
    provider: str,
    provider_cfg: Dict[str, Any],
    *,
    sandbox_dir: Path,
    history_path: Path,
    env: Dict[str, str],
    window_hours: float = 5.0,
    debounce_minutes: int = 15,
    dry_run: bool = False,
    force: bool = False,
    agy_usage_cache: Optional[Dict[str, QuotaBucketStatus]] = None,
) -> Dict[str, Any]:
    """Execute or dry-run a single provider warmup and return a structured result."""
    now_utc = datetime.now(timezone.utc)
    started = time.monotonic()
    record: Dict[str, Any] = {
        "timestamp_utc": now_utc.isoformat().replace("+00:00", "Z"),
        "timestamp_local": format_local_dt(now_utc),
        "provider": provider,
        "status": "pending",
        "dry_run": dry_run,
    }

    # 1. Local debounce check (prevents accidental double-fire on rapid retries)
    if not force and not dry_run:
        recent = was_recently_warmed(history_path, provider, debounce_minutes, now_utc)
        if recent is not None:
            record["status"] = "skipped_debounced"
            record["reason"] = (
                f"距上次成功预热不足 {debounce_minutes} 分钟（上次：{recent.get('timestamp_local')}），已跳过"
            )
            record["duration_seconds"] = round(time.monotonic() - started, 2)
            return record

    # 2. Live 5h window pre-check for Antigravity pools (zero tokens)
    if provider in ("agy-gemini", "agy-3p") and provider_cfg.get("skip_if_active", True):
        bucket_key = "gemini-5h" if provider == "agy-gemini" else "3p-5h"
        usage_map = agy_usage_cache
        if usage_map is None:
            agy_bin = provider_cfg.get("bin") or resolve_binary("agy", env)
            if agy_bin:
                usage_map, probe_err = fetch_agy_usage(agy_bin, env)
                if probe_err:
                    record["precheck_warning"] = probe_err
        if usage_map and bucket_key in usage_map:
            bucket = usage_map[bucket_key]
            record["precheck_remaining"] = (
                round(bucket.remaining_fraction * 100, 1)
                if bucket.remaining_fraction is not None
                else None
            )
            record["precheck_reset_time_utc"] = bucket.reset_time_iso
            if bucket.active and not force:
                reset_dt = parse_iso_utc(bucket.reset_time_iso or "")
                local_reset = format_local_dt(reset_dt) if reset_dt else str(bucket.reset_time_iso)
                record["status"] = "skipped_already_active"
                rem_pct = round((bucket.remaining_fraction or 0.0) * 100, 1)
                record["precheck_remaining"] = rem_pct
                record["reason"] = (
                    f"5小时窗口已处于激活状态（剩余 {rem_pct}%，将于 {local_reset} 刷新），无需重复消耗 token"
                )
                record["expected_reset_local"] = local_reset
                record["duration_seconds"] = round(time.monotonic() - started, 2)
                return record

    # 3. Build command
    cmd, err = build_provider_command(provider, provider_cfg, sandbox_dir, env)
    if err:
        record["status"] = "failed"
        record["error"] = err
        record["duration_seconds"] = round(time.monotonic() - started, 2)
        return record

    record["command"] = cmd

    if dry_run:
        est_reset = now_utc + timedelta(hours=window_hours)
        record["status"] = "dry_run"
        record["expected_reset_local"] = format_local_dt(est_reset)
        record["duration_seconds"] = round(time.monotonic() - started, 2)
        return record

    # 4. Execute minimal-token ping inside empty sandbox dir
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    timeout_sec = int(provider_cfg.get("timeout_seconds", 60))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(sandbox_dir),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
    except subprocess.TimeoutExpired:
        record["status"] = "failed"
        record["error"] = f"执行超时 ({timeout_sec}s)"
        record["duration_seconds"] = round(time.monotonic() - started, 2)
        return record
    except OSError as exc:
        record["status"] = "failed"
        record["error"] = f"启动命令失败: {exc}"
        record["duration_seconds"] = round(time.monotonic() - started, 2)
        return record

    parsed = parse_provider_output(provider, proc.stdout)
    record.update(parsed)

    if proc.returncode != 0 or parsed.get("cli_error"):
        record["status"] = "failed"
        record["returncode"] = proc.returncode
        err_msg = (proc.stderr or proc.stdout).strip()[:240]
        record["error"] = err_msg or f"退出码 {proc.returncode}"
        record["duration_seconds"] = round(time.monotonic() - started, 2)
        return record

    record["status"] = "warmed"
    est_reset = datetime.now(timezone.utc) + timedelta(hours=window_hours)
    record["expected_reset_local"] = format_local_dt(est_reset)

    # 5. Optional post-check for Antigravity to get exact server reset_time
    if provider in ("agy-gemini", "agy-3p") and provider_cfg.get("verify_after", True):
        agy_bin = provider_cfg.get("bin") or resolve_binary("agy", env)
        bucket_key = "gemini-5h" if provider == "agy-gemini" else "3p-5h"
        if agy_bin:
            after_map, after_err = fetch_agy_usage(agy_bin, env)
            if after_map and bucket_key in after_map and after_map[bucket_key].reset_time_iso:
                reset_dt = parse_iso_utc(after_map[bucket_key].reset_time_iso)
                record["verified_reset_time_utc"] = after_map[bucket_key].reset_time_iso
                if reset_dt:
                    record["expected_reset_local"] = format_local_dt(reset_dt)
            elif after_err:
                record["postcheck_warning"] = after_err

    record["duration_seconds"] = round(time.monotonic() - started, 2)
    return record


# ---------------------------------------------------------------------------
# Scheduler Generators (macOS launchd / Linux cron / Antigravity sidecar)
# ---------------------------------------------------------------------------

MACOS_TCC_PROTECTED_SUBDIRS = (
    ("Documents",),
    ("Desktop",),
    ("Downloads",),
    ("Library", "Mobile Documents"),
)


def is_macos_tcc_protected_path(path: Path, home_dir: Optional[Path] = None) -> bool:
    """Return True if path resides inside a macOS TCC-protected user directory."""
    resolved = path.expanduser().resolve()
    home = (home_dir or Path.home()).expanduser().resolve()
    for parts in MACOS_TCC_PROTECTED_SUBDIRS:
        protected = home.joinpath(*parts)
        try:
            resolved.relative_to(protected)
            return True
        except ValueError:
            continue
    return False


def get_launchd_runner_path(config_path: Path, home_dir: Optional[Path] = None) -> Path:
    """Return a TCC-safe runtime path for the launchd-invoked quota_warmup.py runner."""
    cfg_dir = config_path.expanduser().resolve().parent
    if is_macos_tcc_protected_path(cfg_dir, home_dir=home_dir):
        base_dir = (home_dir or Path.home()).expanduser().resolve() / ".quota-warmup"
    else:
        base_dir = cfg_dir
    return base_dir / "bin" / "quota_warmup.py"


def stage_launchd_runner(source_script: Path, runner_path: Path) -> Path:
    """Atomically copy the standalone quota_warmup.py script to a TCC-safe runtime path."""
    src = source_script.expanduser().resolve()
    dst = runner_path.expanduser().resolve()
    if src == dst:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    shutil.copy2(src, tmp_path)
    os.chmod(tmp_path, 0o755)
    os.replace(tmp_path, dst)
    return dst


def build_launchd_plist(
    *,
    script_path: Path,
    config_path: Path,
    log_dir: Path,
    trigger_time: str,
    trigger_days: Sequence[int],
    python_bin: str,
    env_path: str,
    label: str = LAUNCHD_LABEL,
    history_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Generate macOS launchd LaunchAgent plist dictionary."""
    hour, minute = parse_hhmm(trigger_time)
    uniq_days = sorted(set(trigger_days))
    if uniq_days == [0, 1, 2, 3, 4, 5, 6]:
        calendar_interval: Any = {"Hour": hour, "Minute": minute}
    else:
        calendar_interval = [
            {"Weekday": day, "Hour": hour, "Minute": minute} for day in uniq_days
        ]

    prog_args = [
        python_bin,
        str(script_path.resolve()),
        "run",
        "--config",
        str(config_path.resolve()),
    ]
    if history_path is not None:
        prog_args.extend(["--history", str(history_path.resolve())])

    return {
        "Label": label,
        "ProgramArguments": prog_args,
        "StartCalendarInterval": calendar_interval,
        "RunAtLoad": False,
        "KeepAlive": False,
        "StandardOutPath": str((log_dir / "launchd.stdout.log").resolve()),
        "StandardErrorPath": str((log_dir / "launchd.stderr.log").resolve()),
        "EnvironmentVariables": {
            "PATH": env_path,
            "PYTHONUNBUFFERED": "1",
        },
    }


def build_cron_line(
    *,
    script_path: Path,
    config_path: Path,
    log_dir: Path,
    trigger_time: str,
    trigger_days: Sequence[int],
    python_bin: str,
    history_path: Optional[Path] = None,
) -> str:
    """Generate standard crontab entry for Linux/macOS cron users."""
    hour, minute = parse_hhmm(trigger_time)
    dow = days_to_cron_field(trigger_days)
    log_file = (log_dir / "cron.log").resolve()
    history_part = f' --history "{history_path.resolve()}"' if history_path is not None else ""
    return (
        f"{minute} {hour} * * {dow} "
        f'"{python_bin}" "{script_path.resolve()}" run --config "{config_path.resolve()}"{history_part} '
        f'>> "{log_file}" 2>&1'
    )


def build_antigravity_sidecar(
    *,
    timezone_name: str,
    trigger_time: str,
    trigger_days: Sequence[int],
    display_name: str = "Daily AI Quota Warmup",
) -> Dict[str, Any]:
    """Generate Antigravity native Automation sidecar.json (for Antigravity-only mode)."""
    hour, minute = parse_hhmm(trigger_time)
    dow = days_to_cron_field(trigger_days)
    cron_expr = f"CRON_TZ={timezone_name} {minute} {hour} * * {dow}"
    return {
        "builtin": "schedule",
        "args": [
            cron_expr,
            "agentapi",
            "new-conversation",
            "--",
            "Reply with OK only. Do not call any tools or read any files.",
        ],
        "restart_policy": "always",
        "display_name": display_name,
        "description": (
            f"Pre-warms the Antigravity 5-hour quota window at {trigger_time} "
            f"({timezone_name}, {days_to_human(trigger_days)}) with a minimal-token reply."
        ),
    }


def build_pmset_commands(wake_time: str, wake_days: Sequence[int]) -> Dict[str, str]:
    """Return exact macOS pmset commands to schedule and cancel repeating wake."""
    hour, minute = parse_hhmm(wake_time)
    days_str = days_to_pmset_string(wake_days)
    return {
        "enable": f"sudo pmset repeat wake {days_str} {hour:02d}:{minute:02d}:00",
        "enable_wakeorpoweron": f"sudo pmset repeat wakeorpoweron {days_str} {hour:02d}:{minute:02d}:00",
        "check": "pmset -g sched",
        "cancel": "sudo pmset repeat cancel",
    }


def _probe_launchd_status(
    label: str = LAUNCHD_LABEL,
    *,
    env: Optional[Dict[str, str]] = None,
    launchctl_bin: Optional[str] = None,
    system_name: Optional[str] = None,
    timeout: int = 5,
) -> Tuple[Optional[bool], str, str, Optional[str]]:
    """Probe macOS launchd status safely.

    Returns ``(loaded, status, detail, warning)`` where ``status`` is one of
    ``loaded``, ``not_loaded``, ``unavailable``, or ``unsupported``.
    """
    sys_name = system_name if system_name is not None else platform.system()
    if sys_name != "Darwin":
        return False, "unsupported", "非 macOS 环境", None

    effective_env = env if env is not None else build_augmented_env()
    bin_path = launchctl_bin if launchctl_bin is not None else resolve_binary("launchctl", effective_env)
    if not bin_path:
        msg = "未找到 launchctl，无法检测 LaunchAgent 加载状态。"
        return None, "unavailable", "无法检测 (未找到 launchctl)", msg

    uid = os.getuid()
    try:
        proc = subprocess.run(
            [bin_path, "print", f"gui/{uid}/{label}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            env=effective_env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        msg = f"launchctl print gui/{uid}/{label} 检测超时 ({timeout}s)。"
        return None, "unavailable", f"无法检测 (超时 {timeout}s)", msg
    except (OSError, subprocess.SubprocessError) as exc:
        msg = f"launchctl 执行失败: {exc}"
        return None, "unavailable", f"无法检测 ({exc})", msg

    if proc.returncode == 0:
        return True, "loaded", f"已加载 (gui/{uid}/{label})", None

    combined = f"{proc.stderr or ''}\n{proc.stdout or ''}".strip()
    lower_combined = combined.lower()
    if proc.returncode == 113 or "could not find service" in lower_combined:
        return False, "not_loaded", "未加载", None

    first_err = combined.splitlines()[0].strip() if combined else f"exit {proc.returncode}"
    msg = f"launchctl print 返回异常状态 ({proc.returncode}): {first_err}"
    return None, "unavailable", f"无法检测 (exit {proc.returncode})", msg


def get_launchd_status(
    label: str = LAUNCHD_LABEL,
    *,
    env: Optional[Dict[str, str]] = None,
    launchctl_bin: Optional[str] = None,
    timeout: int = 5,
) -> Tuple[bool, str]:
    """Check if the LaunchAgent is currently loaded in macOS launchd."""
    loaded, _, detail, _ = _probe_launchd_status(
        label=label,
        env=env,
        launchctl_bin=launchctl_bin,
        timeout=timeout,
    )
    return loaded is True, detail


# ---------------------------------------------------------------------------
# CLI Subcommand Handlers
# ---------------------------------------------------------------------------


def print_plan(plan: SchedulePlan, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(asdict(plan), ensure_ascii=False, indent=2))
        return

    print("=== 额度预热时间规划 (Quota Warmup Plan) ===")
    if plan.work_start:
        print(f"  开工时间        : {plan.work_start}")
    print(f"  窗口长度        : {plan.window_hours:g} 小时")
    print(f"  预热激活时间    : {plan.trigger_time}  [{days_to_human(plan.trigger_days)}]")
    offset_note = (
        f"  (含 +{plan.safety_offset_minutes} 分钟防漂移余量)"
        if plan.safety_offset_minutes > 0
        else ""
    )
    print(f"  预计刷新时间    : {plan.refresh_target}{offset_note}")
    if plan.usable_round1_minutes is not None:
        print(f"  首轮可用缓冲    : 约 {plan.usable_round1_minutes} 分钟，随后无缝衔接第二轮满额")
    print(
        f"  建议 Mac 唤醒   : {plan.wake_time}  [{days_to_human(plan.wake_days)}] "
        f"(提前 {plan.wake_lead_minutes} 分钟连网)"
    )
    for w in plan.warnings:
        print(f"  [!] 提示: {w}")


def cmd_plan(args: argparse.Namespace) -> int:
    plan = compute_schedule(
        work_start=args.work_start,
        buffer_minutes=args.buffer_minutes,
        refresh_at=args.refresh_at,
        trigger_at=args.trigger_at,
        window_hours=args.window_hours,
        safety_offset_minutes=args.safety_offset,
        wake_lead_minutes=args.wake_lead,
        days_spec=args.days,
    )
    print_plan(plan, as_json=args.json)
    return 0


def cmd_configure(args: argparse.Namespace) -> int:
    plan = compute_schedule(
        work_start=args.work_start,
        buffer_minutes=args.buffer_minutes,
        refresh_at=args.refresh_at,
        trigger_at=args.trigger_at,
        window_hours=args.window_hours,
        safety_offset_minutes=args.safety_offset,
        wake_lead_minutes=args.wake_lead,
        days_spec=args.days,
    )
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    invalid = [p for p in providers if p not in ALL_SUPPORTED_PROVIDERS]
    if invalid:
        raise ValueError(f"不支持的 provider: {invalid}，可选: {', '.join(ALL_SUPPORTED_PROVIDERS)}")
    if not providers:
        raise ValueError("至少需要启用一个 provider")

    tz_name = args.timezone or detect_iana_timezone()
    cfg = default_config(
        plan,
        providers=providers,
        timezone_name=tz_name,
        agy_gemini_model=args.agy_gemini_model,
        agy_3p_model=args.agy_3p_model,
        claude_model=args.claude_model,
        codex_model=args.codex_model,
    )

    config_path = Path(args.config).expanduser()
    if args.print_only:
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0

    save_config(config_path, cfg)
    DEFAULT_SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[OK] 配置已写入: {config_path}")
    print_plan(plan, as_json=False)
    print(f"  启用平台        : {', '.join(providers)}")
    print(f"  时区            : {tz_name}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser()
    cfg = load_config(config_path)
    env = build_augmented_env(cfg.get("runtime", {}).get("extra_paths"))

    runtime = cfg.get("runtime", {})
    sandbox_dir = Path(runtime.get("sandbox_dir") or DEFAULT_SANDBOX_DIR).expanduser()
    history_path = Path(args.history).expanduser()
    window_hours = float(cfg.get("schedule", {}).get("window_hours", 5.0))
    debounce_minutes = int(runtime.get("debounce_minutes", 15))
    wait_net = (
        args.wait_network
        if args.wait_network is not None
        else int(runtime.get("wait_network_seconds", 45))
    )

    # Determine selected providers
    cfg_providers: Dict[str, Any] = cfg.get("providers", {})
    if args.provider:
        target_providers = [p.strip() for p in args.provider.split(",") if p.strip()]
    else:
        target_providers = [
            name for name, pcfg in cfg_providers.items() if pcfg.get("enabled", True)
        ]

    if not target_providers:
        print("[!] 没有已启用的 provider，请在配置文件中至少启用一个。")
        return 1

    # Network wait only for real runs
    if not args.dry_run and wait_net > 0:
        if not wait_for_network(timeout_seconds=wait_net):
            err_rec = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "timestamp_local": format_local_dt(datetime.now(timezone.utc)),
                "provider": ",".join(target_providers),
                "status": "failed",
                "error": f"等待网络连接超时 ({wait_net}s)，可能尚未从休眠恢复 Wi-Fi",
            }
            append_history(history_path, err_rec)
            print(f"[FAIL] {err_rec['error']}")
            return 1

    # Fetch agy usage once if any agy provider is selected (avoids duplicate probes)
    agy_usage_cache: Optional[Dict[str, QuotaBucketStatus]] = None
    if any(p in ("agy-gemini", "agy-3p") for p in target_providers) and not args.skip_precheck:
        agy_bin = resolve_binary("agy", env)
        if agy_bin:
            agy_usage_cache, _ = fetch_agy_usage(agy_bin, env)

    results: List[Dict[str, Any]] = []
    any_failed = False
    for prov in target_providers:
        pcfg = dict(cfg_providers.get(prov, {"enabled": True}))
        if args.skip_precheck:
            pcfg["skip_if_active"] = False
            pcfg["verify_after"] = False
        res = run_provider_warmup(
            prov,
            pcfg,
            sandbox_dir=sandbox_dir,
            history_path=history_path,
            env=env,
            window_hours=window_hours,
            debounce_minutes=debounce_minutes,
            dry_run=args.dry_run,
            force=args.force,
            agy_usage_cache=agy_usage_cache,
        )
        results.append(res)
        if not args.dry_run:
            append_history(history_path, res)
        if res.get("status") == "failed":
            any_failed = True

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for r in results:
            st = r["status"]
            prov = r["provider"]
            dur = r.get("duration_seconds", 0)
            if st == "warmed":
                usage_str = f" | usage={r['usage']}" if "usage" in r else ""
                print(
                    f"[OK] {prov}: 已激活 ({dur}s) | 预计刷新: {r.get('expected_reset_local')}{usage_str}"
                )
            elif st in ("skipped_already_active", "skipped_debounced"):
                print(f"[SKIP] {prov}: {r.get('reason')}")
            elif st == "dry_run":
                cmd_str = shlex.join(r.get("command", []))
                print(f"[DRY-RUN] {prov}: {cmd_str}")
                if r.get("precheck_reset_time_utc"):
                    print(
                        f"          当前实时探测: 剩余 {r.get('precheck_remaining')}%, "
                        f"重置时间(UTC) {r.get('precheck_reset_time_utc')}"
                    )
            else:
                print(f"[FAIL] {prov}: {r.get('error')} ({dur}s)")

    return 1 if any_failed else 0


def cmd_schedule(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser()
    cfg = load_config(config_path)
    sched = cfg["schedule"]
    tz_name = cfg.get("timezone") or detect_iana_timezone()
    env = build_augmented_env(cfg.get("runtime", {}).get("extra_paths"))
    script_path = Path(__file__).resolve()
    python_bin = sys.executable or resolve_binary("python3", env) or "/usr/bin/python3"

    backend = args.backend
    if backend == "auto":
        backend = "launchd" if platform.system() == "Darwin" else "cron"

    if backend == "launchd":
        runner_path = get_launchd_runner_path(config_path)
        plist_data = build_launchd_plist(
            script_path=runner_path,
            config_path=config_path,
            log_dir=DEFAULT_LOG_DIR,
            trigger_time=sched["trigger_time"],
            trigger_days=sched["trigger_days"],
            python_bin=python_bin,
            env_path=env["PATH"],
        )
        plist_xml = plistlib.dumps(plist_data).decode("utf-8")
        plist_path = Path(args.output).expanduser() if args.output else DEFAULT_PLIST_PATH

        if not args.install:
            print(f"# 预览 LaunchAgent 配置（目标路径: {plist_path}）")
            print(f"# 安装时会自动同步运行脚本至非 TCC 目录: {runner_path}")
            print("# 添加 --install 参数即可写入并注册到 macOS launchd")
            print(plist_xml)
            return 0

        if platform.system() != "Darwin":
            print("[FAIL] --install launchd 仅支持 macOS。")
            return 1

        DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        staged_script = stage_launchd_runner(script_path, runner_path)
        uid = os.getuid()
        # Unload existing agent if present (ignore errors if not loaded)
        subprocess.run(
            ["launchctl", "bootout", f"gui/{uid}/{LAUNCHD_LABEL}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        plist_path.write_text(plist_xml, encoding="utf-8")
        proc = subprocess.run(
            ["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print(f"[FAIL] launchctl bootstrap 失败: {(proc.stderr or proc.stdout).strip()}")
            return 1
        print(f"[OK] macOS LaunchAgent 已安装并加载: {plist_path}")
        print(f"     运行脚本: {staged_script}")
        print(
            f"     触发时间: {sched['trigger_time']} [{days_to_human(sched['trigger_days'])}]"
        )
        return 0

    if backend == "cron":
        line = build_cron_line(
            script_path=script_path,
            config_path=config_path,
            log_dir=DEFAULT_LOG_DIR,
            trigger_time=sched["trigger_time"],
            trigger_days=sched["trigger_days"],
            python_bin=python_bin,
        )
        print("# 将以下一行加入 `crontab -e`：")
        print(line)
        return 0

    if backend == "antigravity-sidecar":
        sidecar = build_antigravity_sidecar(
            timezone_name=tz_name,
            trigger_time=sched["trigger_time"],
            trigger_days=sched["trigger_days"],
        )
        sidecar_json = json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n"
        out_path = Path(args.output).expanduser() if args.output else DEFAULT_ANTIGRAVITY_SIDECAR_PATH
        if not args.install:
            print(f"# 预览 Antigravity 原生 Automation 配置（目标路径: {out_path}）")
            print("# 注意：写入后需在 Antigravity Automations 面板中手动开启开关")
            print(sidecar_json)
            return 0
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(sidecar_json, encoding="utf-8")
        print(f"[OK] Antigravity Automation 配置已写入: {out_path}")
        print("     请打开 Antigravity Automations 面板手动启用 'Daily AI Quota Warmup'。")
        return 0

    print(f"[FAIL] 未知 backend: {backend}")
    return 1


def cmd_wake(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser()
    cfg = load_config(config_path)
    sched = cfg["schedule"]
    cmds = build_pmset_commands(sched["wake_time"], sched["wake_days"])

    print("=== macOS 睡眠定时唤醒指南 (pmset) ===")
    print(
        f"计划唤醒时间 : {sched['wake_time']} [{days_to_human(sched['wake_days'])}] "
        f"（比预热时间 {sched['trigger_time']} 提前 {sched.get('wake_lead_minutes', 2)} 分钟）"
    )
    print()
    print("1) 查看当前已有的定时唤醒（避免覆盖已有规则）：")
    print(f"   {cmds['check']}")
    print("2) 设置每天/工作日自动唤醒（需管理员密码，在终端中手动执行）：")
    print(f"   {cmds['enable']}")
    print("   （如果希望关机状态也能自动开机，可用 wakeorpoweron）：")
    print(f"   {cmds['enable_wakeorpoweron']}")
    print("3) 取消定时唤醒：")
    print(f"   {cmds['cancel']}")
    print()
    print("注意事项：")
    print("- macOS 的 `pmset repeat` 全机仅支持保留一条重复计划，重复设置会覆盖旧计划。")
    print("- MacBook 合盖睡眠时，插着电源可触发 DarkWake 执行后台定时任务；纯电池合盖可能跳过唤醒。")

    if platform.system() == "Darwin":
        proc = subprocess.run(
            ["pmset", "-g", "sched"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        existing = (proc.stdout or "").strip()
        print()
        print("当前本机 `pmset -g sched` 输出：")
        print(existing if existing else "  (当前未设置任何定时唤醒)")
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    plist_path = Path(args.plist).expanduser() if args.plist else DEFAULT_PLIST_PATH
    if platform.system() == "Darwin":
        uid = os.getuid()
        subprocess.run(
            ["launchctl", "bootout", f"gui/{uid}/{LAUNCHD_LABEL}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
    if plist_path.exists():
        plist_path.unlink()
        print(f"[OK] 已卸载并删除 LaunchAgent: {plist_path}")
    else:
        print(f"[INFO] 未发现 LaunchAgent 文件: {plist_path}")

    if args.purge:
        if DEFAULT_STATE_DIR.exists():
            shutil.rmtree(DEFAULT_STATE_DIR)
            print(f"[OK] 已清理配置与日志目录: {DEFAULT_STATE_DIR}")
    else:
        print(f"[INFO] 配置文件与历史日志仍保留在 {DEFAULT_STATE_DIR}（加 --purge 可一并清除）")

    print("[TIP] 如曾设置过 macOS 定时唤醒，请手动运行 `sudo pmset repeat cancel` 取消。")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser()
    history_path = Path(args.history).expanduser()
    env = build_augmented_env()

    print("=== Quota Warmup 运行面板 ===")
    if config_path.exists():
        cfg = load_config(config_path)
        sched = cfg["schedule"]
        enabled = [k for k, v in cfg.get("providers", {}).items() if v.get("enabled", True)]
        print(f"配置文件       : {config_path}")
        print(
            f"预热计划       : {sched['trigger_time']} [{days_to_human(sched['trigger_days'])}] "
            f"-> 预计 {sched['refresh_target']} 刷新 ({sched['window_hours']:g}h 窗口)"
        )
        if sched.get("work_start"):
            print(f"作息锚点       : {sched['work_start']} 开工（首轮缓冲约 {sched.get('buffer_minutes')} 分钟）")
        print(f"已启用平台     : {', '.join(enabled) if enabled else '(无)'}")
    else:
        print(f"配置文件       : 未初始化（{config_path}）")

    loaded, detail = get_launchd_status()
    print(f"macOS launchd  : {detail}")

    if platform.system() == "Darwin":
        pm = subprocess.run(
            ["pmset", "-g", "sched"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        sched_txt = " | ".join(line.strip() for line in pm.stdout.splitlines() if line.strip())
        print(f"pmset 定时唤醒 : {sched_txt or '未配置'}")

    # Live multi-platform 5h quota if available
    if not args.no_live_probe:
        agy_bin = resolve_binary("agy", env)
        if agy_bin:
            usage_map, err = fetch_agy_usage(agy_bin, env)
            print()
            print("--- Antigravity 实时 5 小时窗口状态 (agy usage) ---")
            if usage_map:
                for key in ("gemini-5h", "3p-5h"):
                    if key in usage_map:
                        b = usage_map[key]
                        pct = round((b.remaining_fraction or 0.0) * 100, 1)
                        if b.active and b.reset_time_iso:
                            dt = parse_iso_utc(b.reset_time_iso)
                            reset_str = format_local_dt(dt) if dt else b.reset_time_iso
                            print(f"  {b.group_name:<22}: 剩余 {pct:>5.1f}% | 进行中 -> {reset_str} 刷新")
                        else:
                            print(f"  {b.group_name:<22}: 剩余 {pct:>5.1f}% | 未起表（满血待机）")
            elif err:
                print(f"  (探测失败: {err})")

        codex_buckets, _ = fetch_codex_local_quota()
        claude_buckets, _ = fetch_claude_local_quota(history_path=history_path)
        if codex_buckets or claude_buckets:
            print()
            print("--- Codex / Claude Code 本地窗口状态 ---")
            for b in codex_buckets + claude_buckets:
                pct_str = f"剩余 {b.remaining_fraction * 100:>5.1f}%" if b.remaining_fraction is not None else "剩余   N/A "
                tag = "本地快照" if b.precision == "snapshot" else "本地估算"
                if b.active and b.reset_time_iso:
                    dt = parse_iso_utc(b.reset_time_iso)
                    reset_str = format_local_dt(dt) if dt else b.reset_time_iso
                    print(f"  {b.group_name + ' ' + b.kind:<22}: {pct_str} | {tag} -> {reset_str} 刷新")
                else:
                    print(f"  {b.group_name + ' ' + b.kind:<22}: {pct_str} | {tag} · 待机")

    records = read_history(history_path, limit=args.limit)
    print()
    print(f"--- 最近 {len(records)} 条预热记录 ({history_path}) ---")
    if not records:
        print("  (暂无历史记录)")
    else:
        for r in reversed(records):
            ts = r.get("timestamp_local") or r.get("timestamp_utc")
            prov = r.get("provider", "?")
            st = r.get("status", "?")
            extra = r.get("expected_reset_local") or r.get("reason") or r.get("error") or ""
            print(f"  {ts} | {prov:<10} | {st:<22} | {extra}")
    return 0


def _file_sha256(path: Path) -> Optional[str]:
    """Return SHA-256 hex digest of *path*, or None if unreadable."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def collect_doctor_report(
    config_path: Path,
    *,
    plist_path: Optional[Path] = None,
    source_script: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    system_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Collect structured environment and scheduler health diagnostics."""
    env = build_augmented_env()
    sys_name = system_name if system_name is not None else platform.system()
    clis = {cli: resolve_binary(cli, env) for cli in ("agy", "claude", "codex", "pmset", "launchctl")}
    warnings: List[str] = []

    raw_config_path = config_path
    effective_config_path: Optional[Path] = None
    config_exists: Optional[bool] = None
    try:
        effective_config_path = raw_config_path.expanduser()
        config_exists = effective_config_path.exists()
    except (OSError, RuntimeError) as exc:
        warnings.append(f"无法检查配置文件路径 ({raw_config_path}): {exc}")

    report: Dict[str, Any] = {
        "version": VERSION,
        "os": f"{sys_name} {platform.release()}",
        "python": platform.python_version(),
        "timezone": detect_iana_timezone(),
        "clis": clis,
        "config": {
            "path": str(effective_config_path if effective_config_path is not None else raw_config_path),
            "exists": config_exists,
        },
        "warnings": warnings,
    }

    if sys_name == "Darwin":
        pmset_bin = clis.get("pmset")
        power_status = "unavailable"
        pmset_lines: List[str] = []
        pmset_schedule_status = "unavailable"

        if not pmset_bin:
            warnings.append("未找到 pmset，无法检测电源状态与定时电源计划。")
        else:
            try:
                batt = subprocess.run(
                    [pmset_bin, "-g", "batt"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    env=env,
                    timeout=5,
                )
                if batt.returncode == 0:
                    first_line = (batt.stdout or "").splitlines()[0].strip() if batt.stdout else ""
                    power_status = first_line or "unknown"
                else:
                    err_text = (batt.stderr or batt.stdout or "").strip()
                    err_line = err_text.splitlines()[0].strip() if err_text else f"exit {batt.returncode}"
                    warnings.append(f"pmset -g batt 返回非零状态 ({batt.returncode}): {err_line}")
            except subprocess.TimeoutExpired:
                warnings.append("pmset -g batt 检测超时 (5s)。")
            except (OSError, subprocess.SubprocessError) as exc:
                warnings.append(f"pmset -g batt 执行失败: {exc}")

            try:
                sched = subprocess.run(
                    [pmset_bin, "-g", "sched"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    env=env,
                    timeout=5,
                )
                if sched.returncode == 0:
                    pmset_lines = [line.strip() for line in (sched.stdout or "").splitlines() if line.strip()]
                    pmset_schedule_status = "ok" if pmset_lines else "empty"
                else:
                    err_text = (sched.stderr or sched.stdout or "").strip()
                    err_line = err_text.splitlines()[0].strip() if err_text else f"exit {sched.returncode}"
                    warnings.append(f"pmset -g sched 返回非零状态 ({sched.returncode}): {err_line}")
            except subprocess.TimeoutExpired:
                warnings.append("pmset -g sched 检测超时 (5s)。")
            except (OSError, subprocess.SubprocessError) as exc:
                warnings.append(f"pmset -g sched 执行失败: {exc}")

        report["power_status"] = power_status
        report["pmset_schedule"] = pmset_lines
        report["pmset_schedule_status"] = pmset_schedule_status

        loaded, launchd_status, detail, launchd_warning = _probe_launchd_status(
            env=env,
            launchctl_bin=clis.get("launchctl"),
            system_name=sys_name,
        )
        if launchd_warning:
            warnings.append(launchd_warning)

        raw_plist_path = plist_path if plist_path is not None else DEFAULT_PLIST_PATH
        effective_plist_path: Optional[Path] = None
        plist_exists: Optional[bool] = None
        try:
            effective_plist_path = raw_plist_path.expanduser()
            plist_exists = effective_plist_path.exists()
        except (OSError, RuntimeError) as exc:
            warnings.append(f"无法检查 LaunchAgent plist 路径 ({raw_plist_path}): {exc}")

        launchd_info: Dict[str, Any] = {
            "loaded": loaded,
            "status": launchd_status,
            "detail": detail,
            "plist_path": str(effective_plist_path if effective_plist_path is not None else raw_plist_path),
            "plist_exists": plist_exists,
            "runner_path": None,
            "runner_exists": None,
            "runner_in_tcc_dir": False,
            "runner_out_of_sync": None,
        }
        if effective_plist_path is not None and plist_exists:
            try:
                plist_bytes = effective_plist_path.read_bytes()
            except OSError as exc:
                warnings.append(f"无法读取 LaunchAgent plist ({effective_plist_path}): {exc}")
            else:
                try:
                    plist_obj = plistlib.loads(plist_bytes)
                except Exception as exc:
                    warnings.append(f"无法解析 LaunchAgent plist ({effective_plist_path}): {exc}")
                else:
                    if not isinstance(plist_obj, dict):
                        warnings.append(f"LaunchAgent plist 根对象格式无效 ({effective_plist_path})。")
                    else:
                        prog_args = plist_obj.get("ProgramArguments")
                        if (
                            not isinstance(prog_args, list)
                            or len(prog_args) < 2
                            or not all(isinstance(arg, str) for arg in prog_args)
                            or not prog_args[0].strip()
                            or not prog_args[1].strip()
                        ):
                            warnings.append(
                                f"LaunchAgent plist 缺少有效的 ProgramArguments 参数列表 ({effective_plist_path})。"
                            )
                        else:
                            raw_runner = prog_args[1]
                            launchd_info["runner_path"] = raw_runner
                            try:
                                runner_file = Path(raw_runner).expanduser()
                                launchd_info["runner_path"] = str(runner_file)
                                runner_present = runner_file.exists()
                                runner_is_file = runner_file.is_file() if runner_present else False
                            except (OSError, RuntimeError) as exc:
                                launchd_info["runner_exists"] = None
                                launchd_info["runner_out_of_sync"] = None
                                warnings.append(f"无法检查 LaunchAgent 运行脚本路径 ({raw_runner}): {exc}")
                            else:
                                if not runner_present:
                                    launchd_info["runner_exists"] = False
                                    warnings.append(
                                        f"LaunchAgent 指向的运行脚本不存在 ({runner_file})；"
                                        "请重新执行 `schedule --backend launchd --install` 修复。"
                                    )
                                elif not runner_is_file:
                                    launchd_info["runner_exists"] = False
                                    warnings.append(
                                        f"LaunchAgent 指向的运行脚本不是普通文件 ({runner_file})；"
                                        "请重新执行 `schedule --backend launchd --install` 修复。"
                                    )
                                else:
                                    launchd_info["runner_exists"] = True
                                    try:
                                        in_tcc = is_macos_tcc_protected_path(runner_file, home_dir=home_dir)
                                    except (OSError, RuntimeError) as exc:
                                        in_tcc = False
                                        warnings.append(f"无法校验运行脚本 TCC 目录归属 ({runner_file}): {exc}")
                                    if in_tcc:
                                        launchd_info["runner_in_tcc_dir"] = True
                                        warnings.append(
                                            f"LaunchAgent 指向受 macOS TCC 保护的目录 ({runner_file})，后台触发会报 Operation not permitted；"
                                            "请重新执行 `schedule --backend launchd --install` 同步到 ~/.quota-warmup/bin/"
                                        )
                                    try:
                                        src = (source_script or Path(__file__)).expanduser().resolve()
                                        runner_resolved = runner_file.resolve()
                                        src_is_file = src.is_file()
                                    except (OSError, RuntimeError) as exc:
                                        launchd_info["runner_out_of_sync"] = None
                                        warnings.append(f"无法解析运行脚本路径以校验版本 ({runner_file}): {exc}")
                                    else:
                                        expected_staged: Optional[Path] = None
                                        if effective_config_path is not None:
                                            try:
                                                expected_staged = get_launchd_runner_path(
                                                    effective_config_path, home_dir=home_dir
                                                ).resolve()
                                            except (OSError, RuntimeError) as exc:
                                                expected_staged = None
                                                warnings.append(
                                                    f"无法推导预期 staged runner 路径 ({effective_config_path}): {exc}"
                                                )

                                        if runner_resolved == src:
                                            launchd_info["runner_out_of_sync"] = False
                                        elif not src_is_file:
                                            launchd_info["runner_out_of_sync"] = None
                                            warnings.append(f"无法找到当前源码脚本进行版本校验 ({src})。")
                                        else:
                                            src_hash = _file_sha256(src)
                                            run_hash = _file_sha256(runner_file)
                                            if run_hash is None:
                                                launchd_info["runner_out_of_sync"] = None
                                                warnings.append(
                                                    f"无法读取 LaunchAgent 运行脚本进行版本校验 ({runner_file})。"
                                                )
                                            elif src_hash is None:
                                                launchd_info["runner_out_of_sync"] = None
                                                warnings.append(
                                                    f"无法读取当前源码脚本进行版本校验 ({src})。"
                                                )
                                            elif src_hash != run_hash:
                                                launchd_info["runner_out_of_sync"] = True
                                                if expected_staged is not None and runner_resolved == expected_staged:
                                                    warnings.append(
                                                        f"后台 staged runner ({runner_file}) 与当前源码版本不一致；"
                                                        "请重新执行 `schedule --backend launchd --install` 同步最新脚本。"
                                                    )
                                                else:
                                                    warnings.append(
                                                        f"LaunchAgent 指向的运行脚本 ({runner_file}) 与预期 staged 路径 ({expected_staged or 'unknown'}) "
                                                        "及当前源码均不一致；请检查 plist 或重新执行 `schedule --backend launchd --install`。"
                                                    )
                                            else:
                                                launchd_info["runner_out_of_sync"] = False
                                                if (
                                                    not in_tcc
                                                    and expected_staged is not None
                                                    and runner_resolved != expected_staged
                                                ):
                                                    warnings.append(
                                                        f"LaunchAgent 指向的运行脚本 ({runner_file}) 不在预期 staged 路径 ({expected_staged})；"
                                                        "如非刻意自定义，请重新执行 `schedule --backend launchd --install` 统一管理。"
                                                    )
        report["launchd"] = launchd_info

    return report


def cmd_doctor(args: argparse.Namespace) -> int:
    config_path = Path(args.config)
    plist_arg = getattr(args, "plist", None)
    plist_path = Path(plist_arg) if plist_arg else None
    report = collect_doctor_report(config_path, plist_path=plist_path)
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(f"=== Quota Warmup 环境体检 (Doctor) v{report['version']} ===")
    print(f"OS / Python    : {report['os']} / Python {report['python']}")
    print(f"检测到时区     : {report['timezone']}")
    print()
    print("--- CLI 可执行文件探测 ---")
    for cli, path in report["clis"].items():
        print(f"  {cli:<10}: {path if path else 'NOT FOUND'}")

    if "launchd" in report:
        print()
        print(f"电源状态       : {report.get('power_status') or '未知'}")
        pmset_status = report.get("pmset_schedule_status")
        pmset_lines = report.get("pmset_schedule") or []
        if pmset_status == "unavailable":
            pmset_display = "无法检测"
        elif pmset_lines:
            pmset_display = "; ".join(pmset_lines)
        else:
            pmset_display = "无已配置的定时电源事件"
        print(f"pmset 电源计划 : {pmset_display}")
        launchd = report["launchd"]
        print(f"LaunchAgent    : {launchd['detail']} ({launchd['plist_path']})")
        if launchd.get("runner_path"):
            print(f"Runner 路径    : {launchd['runner_path']}")

    cfg = report["config"]
    print(f"配置文件       : {'存在' if cfg['exists'] else '未创建'} ({cfg['path']})")
    if report["warnings"]:
        print()
        print("--- 体检告警 ---")
        for msg in report["warnings"]:
            print(f"  [!] {msg}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    """Launch the local interactive Web UI."""
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import quota_warmup_server  # noqa: E402

    return quota_warmup_server.serve(
        port=args.port,
        open_browser=not args.no_open,
        config_path=Path(args.config).expanduser(),
        history_path=Path(args.history).expanduser(),
        web_dir=Path(args.web_dir).expanduser(),
    )


# ---------------------------------------------------------------------------
# Argument Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quota_warmup.py",
        description="AI 5-hour quota pre-warming planner & multi-platform scheduler.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {VERSION}",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    def add_plan_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--work-start", help="实际起床/开始干活时间 (HH:MM，如 11:00)")
        p.add_argument(
            "--buffer-minutes",
            type=int,
            default=None,
            help="期望第一轮额度先撑多久后立刻刷新（分钟，默认 60）",
        )
        p.add_argument("--refresh-at", help="或者直接指定期望第一轮刷新的时刻 (HH:MM，如 12:00)")
        p.add_argument("--trigger-at", help="或者直接手动指定预热激活时刻 (HH:MM，如 07:02)")
        p.add_argument("--window-hours", type=float, default=5.0, help="平台配额窗口时长（小时，默认 5）")
        p.add_argument(
            "--safety-offset",
            type=int,
            default=2,
            help="向后偏移防时钟漂移/整点取整余量（分钟，默认 2）",
        )
        p.add_argument(
            "--wake-lead",
            type=int,
            default=2,
            help="macOS pmset 提前唤醒联网时长（分钟，默认 2）",
        )
        p.add_argument(
            "--days",
            default="daily",
            help="生效日期：daily / weekdays / weekends 或 mon,tue,wed,thu,fri",
        )

    p_plan = sub.add_parser("plan", help="只计算并展示预热时间方案（不写入文件）")
    add_plan_args(p_plan)
    p_plan.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_plan.set_defaults(func=cmd_plan)

    p_cfg = sub.add_parser("configure", help="生成/更新配置文件 (~/.quota-warmup/config.json)")
    add_plan_args(p_cfg)
    p_cfg.add_argument(
        "--providers",
        default="agy-gemini,claude,codex",
        help="逗号分隔启用的平台：agy-gemini,agy-3p,claude,codex,custom",
    )
    p_cfg.add_argument("--agy-gemini-model", default="gemini-4-carbon-low", help="Antigravity Gemini 轻量模型")
    p_cfg.add_argument("--agy-3p-model", default="claude-sonnet-5-5-low", help="Antigravity 3P 轻量模型")
    p_cfg.add_argument("--claude-model", default="haiku", help="Claude Code 轻量模型别名（默认 haiku）")
    p_cfg.add_argument("--codex-model", default=None, help="Codex 模型（默认跟随用户配置）")
    p_cfg.add_argument("--timezone", default=None, help="IANA 时区名（默认自动探测，如 Asia/Shanghai）")
    p_cfg.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_cfg.add_argument("--print-only", action="store_true", help="仅预览配置 JSON，不落盘")
    p_cfg.set_defaults(func=cmd_configure)

    p_run = sub.add_parser("run", help="执行一次极小 token 预热（支持 --dry-run）")
    p_run.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_run.add_argument("--history", default=str(DEFAULT_HISTORY_PATH), help="历史日志 JSONL 路径")
    p_run.add_argument("--provider", default=None, help="只运行指定平台（逗号分隔）")
    p_run.add_argument("--dry-run", action="store_true", help="干跑模式：只打印命令与探测结果，不消耗任何 token")
    p_run.add_argument("--force", action="store_true", help="忽略活跃窗口与防抖跳过检查，强制触发")
    p_run.add_argument("--skip-precheck", action="store_true", help="跳过 agy usage 实时探测")
    p_run.add_argument("--wait-network", type=int, default=None, help="等待联网超时秒数（0 表示不等待）")
    p_run.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_run.set_defaults(func=cmd_run)

    p_sched = sub.add_parser("schedule", help="生成/安装定时任务 (launchd / cron / antigravity-sidecar)")
    p_sched.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_sched.add_argument(
        "--backend",
        choices=("auto", "launchd", "cron", "antigravity-sidecar"),
        default="auto",
        help="调度后端（macOS 默认 launchd，Linux 默认 cron）",
    )
    p_sched.add_argument("--install", action="store_true", help="实际写入并注册定时任务（默认仅预览）")
    p_sched.add_argument("--output", default=None, help="自定义输出文件路径")
    p_sched.set_defaults(func=cmd_schedule)

    p_wake = sub.add_parser("wake", help="生成 macOS pmset 睡眠定时唤醒命令并检查现有计划")
    p_wake.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_wake.set_defaults(func=cmd_wake)

    p_status = sub.add_parser("status", help="查看当前预热计划、实时 5h 窗口状态与历史记录")
    p_status.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_status.add_argument("--history", default=str(DEFAULT_HISTORY_PATH), help="历史日志路径")
    p_status.add_argument("--limit", type=int, default=10, help="显示最近 N 条记录")
    p_status.add_argument("--no-live-probe", action="store_true", help="跳过实时 agy usage 查询")
    p_status.set_defaults(func=cmd_status)

    p_doc = sub.add_parser("doctor", help="环境与依赖健康体检")
    p_doc.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_doc.add_argument("--plist", default=None, help="自定义 LaunchAgent plist 路径")
    p_doc.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_doc.set_defaults(func=cmd_doctor)

    p_un = sub.add_parser("uninstall", help="卸载 launchd 定时任务（可选 --purge 清理数据）")
    p_un.add_argument("--plist", default=None, help="自定义 LaunchAgent plist 路径")
    p_un.add_argument("--purge", action="store_true", help="同时删除 ~/.quota-warmup 配置和日志")
    p_un.set_defaults(func=cmd_uninstall)

    p_ui = sub.add_parser("ui", help="启动本地可视化交互控制面板 (http://127.0.0.1:18765)")
    p_ui.add_argument("--port", type=int, default=18765, help="监听端口（默认 18765，被占用时自动顺延）")
    p_ui.add_argument("--no-open", action="store_true", help="仅启动服务，不自动打开浏览器")
    p_ui.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件路径")
    p_ui.add_argument("--history", default=str(DEFAULT_HISTORY_PATH), help="历史日志路径")
    p_ui.add_argument(
        "--web-dir",
        default=str(Path(__file__).resolve().parent.parent / "web"),
        help="前端静态目录",
    )
    p_ui.set_defaults(func=cmd_ui)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Unit tests for quota_warmup.py (zero external dependencies)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "quota-warmup" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import quota_warmup as qw  # noqa: E402


SAMPLE_AGY_USAGE_JSON = json.dumps(
    {
        "conversation_id": "",
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {
                                "id": "gemini-weekly",
                                "window": "weekly",
                                "remaining_fraction": 0.84,
                                "reset_time": "2026-12-27T04:27:31Z",
                            },
                            {
                                "id": "gemini-5h",
                                "window": "5h",
                                "remaining_fraction": 0.81,
                                "reset_time": "2026-12-25T11:00:25Z",
                            },
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {
                                "id": "3p-weekly",
                                "window": "weekly",
                                "remaining_fraction": 1.0,
                            },
                            {
                                "id": "3p-5h",
                                "window": "5h",
                                "remaining_fraction": 1.0,
                            },
                        ],
                    },
                ]
            },
        },
    }
)


class TestSchedulePlanning(unittest.TestCase):
    def test_classic_11am_work_1h_buffer(self) -> None:
        plan = qw.compute_schedule(
            work_start="11:00",
            buffer_minutes=60,
            window_hours=5.0,
            safety_offset_minutes=2,
            wake_lead_minutes=2,
            days_spec="daily",
        )
        self.assertEqual(plan.trigger_time, "07:02")
        self.assertEqual(plan.refresh_target, "12:02")
        self.assertEqual(plan.wake_time, "07:00")
        self.assertEqual(plan.trigger_days, [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(plan.usable_round1_minutes, 62)
        self.assertEqual(plan.warnings, [])

    def test_refresh_at_mode(self) -> None:
        plan = qw.compute_schedule(
            work_start="11:00",
            refresh_at="12:30",
            window_hours=5.0,
            safety_offset_minutes=2,
            days_spec="weekdays",
        )
        self.assertEqual(plan.buffer_minutes, 90)
        self.assertEqual(plan.trigger_time, "07:32")
        self.assertEqual(plan.refresh_target, "12:32")
        self.assertEqual(plan.trigger_days, [1, 2, 3, 4, 5])

    def test_direct_trigger_6am_for_11am_warns_wasted_window(self) -> None:
        plan = qw.compute_schedule(
            work_start="11:00",
            trigger_at="06:00",
            window_hours=5.0,
        )
        self.assertEqual(plan.usable_round1_minutes, 0)
        self.assertEqual(plan.safety_offset_minutes, 0)
        self.assertTrue(len(plan.warnings) >= 1)
        self.assertIn("空转过期", plan.warnings[0])

    def test_midnight_wrap_shifts_weekdays_back(self) -> None:
        plan = qw.compute_schedule(
            work_start="03:00",
            buffer_minutes=60,
            window_hours=5.0,
            safety_offset_minutes=2,
            wake_lead_minutes=2,
            days_spec="weekdays",
        )
        # 03:00 + 1h - 5h + 2m = 23:02 previous night
        self.assertEqual(plan.trigger_time, "23:02")
        self.assertEqual(plan.wake_time, "23:00")
        self.assertEqual(plan.trigger_day_shift, -1)
        # Mon-Fri (1..5) shifted -1 -> Sun-Thu (0..4)
        self.assertEqual(plan.trigger_days, [0, 1, 2, 3, 4])
        self.assertEqual(plan.wake_days, [0, 1, 2, 3, 4])

    def test_wake_lead_crosses_midnight_separately(self) -> None:
        plan = qw.compute_schedule(
            trigger_at="00:01",
            wake_lead_minutes=3,
            days_spec="mon,wed",
        )
        self.assertEqual(plan.trigger_time, "00:01")
        self.assertEqual(plan.trigger_days, [1, 3])
        self.assertEqual(plan.wake_time, "23:58")
        self.assertEqual(plan.wake_days, [0, 2])  # Sun, Tue

    def test_invalid_buffer_raises(self) -> None:
        with self.assertRaises(ValueError):
            qw.compute_schedule(work_start="11:00", buffer_minutes=0, window_hours=5.0)
        with self.assertRaises(ValueError):
            qw.compute_schedule(work_start="11:00", buffer_minutes=300, window_hours=5.0)


class TestAgyUsageAndRunners(unittest.TestCase):
    def test_parse_agy_usage_active_and_idle(self) -> None:
        now = datetime(2026, 12, 25, 7, 0, 0, tzinfo=timezone.utc)
        parsed = qw.parse_agy_usage_json(SAMPLE_AGY_USAGE_JSON, now_utc=now)
        self.assertIn("gemini-5h", parsed)
        self.assertIn("3p-5h", parsed)
        self.assertTrue(parsed["gemini-5h"].active)
        self.assertAlmostEqual(parsed["gemini-5h"].remaining_fraction, 0.81)
        self.assertFalse(parsed["3p-5h"].active)
        self.assertAlmostEqual(parsed["3p-5h"].remaining_fraction, 1.0)

    def test_parse_agy_usage_expired_window_is_not_active(self) -> None:
        later = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
        parsed = qw.parse_agy_usage_json(SAMPLE_AGY_USAGE_JSON, now_utc=later)
        self.assertFalse(parsed["gemini-5h"].active)

    def test_skip_when_agy_window_already_active(self) -> None:
        now = datetime(2026, 12, 25, 7, 0, 0, tzinfo=timezone.utc)
        usage_map = qw.parse_agy_usage_json(SAMPLE_AGY_USAGE_JSON, now_utc=now)
        with tempfile.TemporaryDirectory() as tmp:
            res = qw.run_provider_warmup(
                "agy-gemini",
                {"enabled": True, "bin": "/fake/agy", "skip_if_active": True},
                sandbox_dir=Path(tmp) / "sandbox",
                history_path=Path(tmp) / "history.jsonl",
                env={"PATH": "/usr/bin:/bin"},
                dry_run=False,
                agy_usage_cache=usage_map,
            )
            self.assertEqual(res["status"], "skipped_already_active")
            self.assertNotIn("command", res)

    def test_debounce_skips_recent_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history.jsonl"
            recent_ts = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
            qw.append_history(
                hist,
                {
                    "timestamp_utc": recent_ts,
                    "timestamp_local": "just now",
                    "provider": "claude",
                    "status": "warmed",
                },
            )
            res = qw.run_provider_warmup(
                "claude",
                {"enabled": True, "bin": "/fake/claude"},
                sandbox_dir=Path(tmp) / "sandbox",
                history_path=hist,
                env={"PATH": "/usr/bin:/bin"},
                debounce_minutes=15,
                dry_run=False,
            )
            self.assertEqual(res["status"], "skipped_debounced")

    def test_dry_run_builds_minimal_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "sandbox"
            hist = Path(tmp) / "history.jsonl"

            res_claude = qw.run_provider_warmup(
                "claude",
                {"enabled": True, "bin": "/fake/claude", "model": "haiku"},
                sandbox_dir=sandbox,
                history_path=hist,
                env={"PATH": "/usr/bin:/bin"},
                dry_run=True,
            )
            self.assertEqual(res_claude["status"], "dry_run")
            self.assertIn("--tools", res_claude["command"])
            self.assertIn("--strict-mcp-config", res_claude["command"])
            self.assertIn("--no-session-persistence", res_claude["command"])
            self.assertNotIn("--bare", res_claude["command"])

            res_codex = qw.run_provider_warmup(
                "codex",
                {"enabled": True, "bin": "/fake/codex"},
                sandbox_dir=sandbox,
                history_path=hist,
                env={"PATH": "/usr/bin:/bin"},
                dry_run=True,
            )
            self.assertEqual(res_codex["status"], "dry_run")
            self.assertIn("--ephemeral", res_codex["command"])
            self.assertIn("--no-read-memories", res_codex["command"])
            self.assertIn("--no-subagents", res_codex["command"])


class TestSchedulersAndParsers(unittest.TestCase):
    def test_launchd_plist_daily_and_weekdays(self) -> None:
        plist_daily = qw.build_launchd_plist(
            script_path=Path("/tmp/quota_warmup.py"),
            config_path=Path("/tmp/config.json"),
            log_dir=Path("/tmp/logs"),
            trigger_time="07:02",
            trigger_days=[0, 1, 2, 3, 4, 5, 6],
            python_bin="/usr/bin/python3",
            env_path="/Users/demo/.local/bin:/usr/bin:/bin",
        )
        self.assertEqual(plist_daily["StartCalendarInterval"], {"Hour": 7, "Minute": 2})
        self.assertFalse(plist_daily["RunAtLoad"])

        plist_wk = qw.build_launchd_plist(
            script_path=Path("/tmp/quota_warmup.py"),
            config_path=Path("/tmp/config.json"),
            log_dir=Path("/tmp/logs"),
            trigger_time="07:02",
            trigger_days=[1, 2, 3, 4, 5],
            python_bin="/usr/bin/python3",
            env_path="/usr/bin:/bin",
        )
        self.assertIsInstance(plist_wk["StartCalendarInterval"], list)
        self.assertEqual(len(plist_wk["StartCalendarInterval"]), 5)
        self.assertEqual(plist_wk["StartCalendarInterval"][0]["Weekday"], 1)

    def test_launchd_runner_staging_avoids_macos_tcc_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            docs_script = fake_home / "Documents" / "repo" / "quota_warmup.py"
            docs_script.parent.mkdir(parents=True, exist_ok=True)
            docs_script.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")

            self.assertTrue(qw.is_macos_tcc_protected_path(docs_script, home_dir=fake_home))
            self.assertTrue(
                qw.is_macos_tcc_protected_path(fake_home / "Desktop" / "a.py", home_dir=fake_home)
            )
            self.assertTrue(
                qw.is_macos_tcc_protected_path(fake_home / "Downloads" / "a.py", home_dir=fake_home)
            )
            self.assertFalse(
                qw.is_macos_tcc_protected_path(fake_home / ".quota-warmup" / "bin" / "quota_warmup.py", home_dir=fake_home)
            )

            # Config in non-TCC dir -> stages inside config_dir/bin
            cfg_safe = fake_home / ".quota-warmup" / "config.json"
            runner_safe = qw.get_launchd_runner_path(cfg_safe, home_dir=fake_home)
            self.assertEqual(runner_safe, (fake_home / ".quota-warmup" / "bin" / "quota_warmup.py").resolve())

            # Config itself inside Documents -> falls back to home/.quota-warmup/bin
            cfg_docs = fake_home / "Documents" / "config.json"
            runner_fallback = qw.get_launchd_runner_path(cfg_docs, home_dir=fake_home)
            self.assertEqual(runner_fallback, (fake_home / ".quota-warmup" / "bin" / "quota_warmup.py").resolve())

            staged = qw.stage_launchd_runner(docs_script, runner_safe)
            self.assertTrue(staged.exists())
            self.assertEqual(staged.read_text(encoding="utf-8"), docs_script.read_text(encoding="utf-8"))
            self.assertTrue(os.access(staged, os.X_OK))
            # Idempotent self-stage should succeed without error
            self.assertEqual(qw.stage_launchd_runner(staged, staged), staged)

    def test_pmset_commands(self) -> None:
        cmds = qw.build_pmset_commands("07:00", [1, 2, 3, 4, 5])
        self.assertEqual(cmds["enable"], "sudo pmset repeat wake MTWRF 07:00:00")
        cmds_all = qw.build_pmset_commands("07:00", [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(cmds_all["enable"], "sudo pmset repeat wake MTWRFSU 07:00:00")

    def test_antigravity_sidecar_structure(self) -> None:
        sc = qw.build_antigravity_sidecar(
            timezone_name="Asia/Shanghai",
            trigger_time="07:02",
            trigger_days=[1, 2, 3, 4, 5],
        )
        self.assertEqual(sc["builtin"], "schedule")
        self.assertEqual(sc["restart_policy"], "always")
        self.assertEqual(sc["args"][0], "CRON_TZ=Asia/Shanghai 2 7 * * 1-5")
        self.assertEqual(sc["args"][3], "--")

    def test_output_parsers(self) -> None:
        claude_raw = json.dumps(
            {
                "result": "OK",
                "is_error": False,
                "total_cost_usd": 0.0001,
                "usage": {"input_tokens": 12, "output_tokens": 2},
            }
        )
        c_parsed = qw.parse_provider_output("claude", claude_raw)
        self.assertEqual(c_parsed["reply"], "OK")
        self.assertEqual(c_parsed["usage"]["output_tokens"], 2)

        codex_raw = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "abc"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}),
                json.dumps({"type": "turn.completed", "usage": {"input_tokens": 20, "output_tokens": 3}}),
            ]
        )
        x_parsed = qw.parse_provider_output("codex", codex_raw)
        self.assertEqual(x_parsed["reply"], "OK")
        self.assertEqual(x_parsed["usage"]["output_tokens"], 3)


class TestCodexAndClaudeLocalQuota(unittest.TestCase):
    def test_parse_codex_rate_limits_active_and_expired(self) -> None:
        now = datetime(2026, 12, 25, 14, 0, 0, tzinfo=timezone.utc)
        future_reset = int((now + timedelta(hours=3)).timestamp())
        past_reset = int((now - timedelta(hours=1)).timestamp())

        active_buckets = qw.parse_codex_rate_limits(
            {
                "plan_type": "plus",
                "primary": {"used_percent": 35.0, "window_minutes": 300, "resets_at": future_reset},
                "secondary": {"used_percent": 84.0, "window_minutes": 10080, "resets_at": future_reset + 86400},
            },
            observed_iso="2026-12-25T13:55:00Z",
            now_utc=now,
        )
        self.assertEqual(len(active_buckets), 2)
        self.assertEqual(active_buckets[0].source, "codex")
        self.assertEqual(active_buckets[0].precision, "snapshot")
        self.assertTrue(active_buckets[0].active)
        self.assertAlmostEqual(active_buckets[0].remaining_fraction or 0.0, 0.65, places=3)
        self.assertAlmostEqual(active_buckets[1].remaining_fraction or 0.0, 0.16, places=3)

        expired_buckets = qw.parse_codex_rate_limits(
            {
                "primary": {"used_percent": 90.0, "window_minutes": 300, "resets_at": past_reset},
            },
            now_utc=now,
        )
        self.assertFalse(expired_buckets[0].active)
        self.assertEqual(expired_buckets[0].remaining_fraction, 1.0)

    def test_fetch_codex_local_quota_reads_latest_session(self) -> None:
        now = datetime(2026, 12, 25, 14, 0, 0, tzinfo=timezone.utc)
        reset_ts = int((now + timedelta(hours=2)).timestamp())
        with tempfile.TemporaryDirectory() as tmp:
            sess_dir = Path(tmp) / "sessions" / "2026" / "12" / "25"
            sess_dir.mkdir(parents=True)
            log_file = sess_dir / "rollout-1.jsonl"
            log_file.write_text(
                json.dumps(
                    {
                        "timestamp": "2026-12-25T13:50:00Z",
                        "payload": {
                            "rate_limits": {
                                "limit_id": "codex",
                                "plan_type": "plus",
                                "primary": {"used_percent": 20.0, "window_minutes": 300, "resets_at": reset_ts},
                            }
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            buckets, err = qw.fetch_codex_local_quota(codex_home=Path(tmp), now_utc=now)
            self.assertIsNone(err)
            self.assertEqual(len(buckets), 1)
            self.assertAlmostEqual(buckets[0].remaining_fraction or 0.0, 0.80, places=3)

    def test_fetch_claude_local_quota_estimates_without_fake_percent(self) -> None:
        now = datetime(2026, 12, 25, 14, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "projects" / "demo"
            proj.mkdir(parents=True)
            log_file = proj / "session.jsonl"
            t1 = (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
            t2 = (now - timedelta(minutes=20)).isoformat().replace("+00:00", "Z")
            log_file.write_text(
                json.dumps({"timestamp": t1}) + "\n" + json.dumps({"timestamp": t2}) + "\n",
                encoding="utf-8",
            )
            hist = Path(tmp) / "history.jsonl"
            buckets, err = qw.fetch_claude_local_quota(
                claude_home=Path(tmp),
                history_path=hist,
                window_hours=5.0,
                now_utc=now,
            )
            self.assertIsNone(err)
            self.assertEqual(len(buckets), 1)
            self.assertEqual(buckets[0].source, "claude")
            self.assertEqual(buckets[0].precision, "estimated")
            self.assertIsNone(buckets[0].remaining_fraction)
            self.assertTrue(buckets[0].active)
            # Estimated reset = cluster start (now - 2h) + 5h = now + 3h
            reset_dt = qw.parse_iso_utc(buckets[0].reset_time_iso or "")
            self.assertIsNotNone(reset_dt)
            self.assertAlmostEqual((reset_dt - now).total_seconds(), 3 * 3600, delta=5)


if __name__ == "__main__":
    unittest.main()

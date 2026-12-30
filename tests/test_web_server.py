#!/usr/bin/env python3
"""Integration tests for quota_warmup_server.py and the Web UI DOM contract."""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "quota-warmup" / "scripts"
WEB_DIR = REPO_ROOT / "skills" / "quota-warmup" / "web"
sys.path.insert(0, str(SCRIPTS_DIR))

import quota_warmup as qw  # noqa: E402
import quota_warmup_server as qws  # noqa: E402


class TestWebServerAndContract(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.cfg_path = base / "config.json"
        self.hist_path = base / "logs" / "history.jsonl"
        self.plist_path = base / "LaunchAgents" / "dev.quota-warmup.agent.plist"
        self.sidecar_path = base / "sidecars" / "quota-warmup" / "sidecar.json"

        self.httpd, self.state = qws.create_server(
            port=0,
            config_path=self.cfg_path,
            history_path=self.hist_path,
            plist_path=self.plist_path,
            sidecar_path=self.sidecar_path,
            web_dir=WEB_DIR,
        )
        self.port = self.state.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, str, Dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = {"Host": f"127.0.0.1:{self.port}"}
        if headers:
            hdrs.update(headers)
        raw_body = None
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=raw_body, headers=hdrs)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8")
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return resp.status, text, resp_headers

    def _bootstrap_token(self) -> Tuple[str, Dict[str, Any]]:
        code, text, _ = self._req("GET", "/api/bootstrap")
        self.assertEqual(code, 200)
        data = json.loads(text)
        self.assertTrue(data["ok"])
        return data["token"], data

    def test_static_files_and_path_traversal_blocked(self) -> None:
        code, html, hdrs = self._req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", hdrs.get("content-type", ""))
        self.assertIn("data-qw-timeline-track", html)

        code_css, css, _ = self._req("GET", "/styles.css")
        self.assertEqual(code_css, 200)
        self.assertIn(".qw-shell", css)

        code_js, js, _ = self._req("GET", "/app.js")
        self.assertEqual(code_js, 200)
        self.assertIn("QuotaWarmupUI", js)

        for asset in ("/assets/mark.svg", "/assets/stars.svg", "/assets/horizon.svg"):
            code_svg, _, hdrs_svg = self._req("GET", asset)
            self.assertEqual(code_svg, 200, f"SVG 资源未正常托管: {asset}")
            self.assertIn("image/svg+xml", hdrs_svg.get("content-type", ""))

        code_trav, _, _ = self._req("GET", "/../scripts/quota_warmup.py")
        self.assertIn(code_trav, (403, 404))

    def test_security_guards_host_origin_csrf(self) -> None:
        # Bad Host header rejected (DNS rebinding protection)
        code, _, _ = self._req("GET", "/api/bootstrap", headers={"Host": "evil.example:18765"})
        self.assertEqual(code, 403)

        # POST without CSRF token rejected
        code, _, _ = self._req("POST", "/api/plan", body={"mode": "buffer", "work_start": "11:00"})
        self.assertEqual(code, 403)

        token, _ = self._bootstrap_token()

        # POST with cross-origin Origin rejected even with valid token
        code, _, _ = self._req(
            "POST",
            "/api/plan",
            body={"mode": "buffer", "work_start": "11:00"},
            headers={"X-QW-Token": token, "Origin": "https://attacker.example"},
        )
        self.assertEqual(code, 403)

    def test_plan_modes_and_midnight_timeline(self) -> None:
        token, _ = self._bootstrap_token()
        hdrs = {"X-QW-Token": token}

        # Buffer mode: 11:00 + 60m -> 07:02
        code, text, _ = self._req(
            "POST",
            "/api/plan",
            body={"mode": "buffer", "work_start": "11:00", "buffer_minutes": 60, "days": [0, 1, 2, 3, 4, 5, 6]},
            headers=hdrs,
        )
        self.assertEqual(code, 200)
        data = json.loads(text)
        self.assertEqual(data["plan"]["trigger_time"], "07:02")
        self.assertEqual(data["plan"]["refresh_target"], "12:02")
        self.assertEqual(data["plan"]["wake_time"], "07:00")
        self.assertEqual(len(data["timeline"]["round1_segments"]), 1)

        # Trigger mode warning: 06:00 for 11:00 work
        code, text, _ = self._req(
            "POST",
            "/api/plan",
            body={"mode": "trigger", "work_start": "11:00", "trigger_at": "06:00", "days": "daily"},
            headers=hdrs,
        )
        self.assertEqual(code, 200)
        data = json.loads(text)
        self.assertEqual(data["plan"]["usable_round1_minutes"], 0)
        self.assertTrue(len(data["plan"]["warnings"]) >= 1)

        # Midnight wrap splits Round 1 into 2 segments
        code, text, _ = self._req(
            "POST",
            "/api/plan",
            body={"mode": "buffer", "work_start": "03:00", "buffer_minutes": 60, "days": [1, 2, 3, 4, 5]},
            headers=hdrs,
        )
        self.assertEqual(code, 200)
        data = json.loads(text)
        self.assertEqual(data["plan"]["trigger_time"], "23:02")
        self.assertEqual(len(data["timeline"]["round1_segments"]), 2)

    def test_config_save_preserves_custom_and_blocks_http_custom_injection(self) -> None:
        # Pre-seed disk config with hand-edited custom block
        self.cfg_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "timezone": "Asia/Shanghai",
                    "schedule": {},
                    "runtime": {},
                    "providers": {
                        "custom": {"enabled": False, "command": ["/usr/bin/true"]},
                    },
                }
            ),
            encoding="utf-8",
        )

        token, _ = self._bootstrap_token()
        hdrs = {"X-QW-Token": token}

        # Attempt to inject a malicious custom command over HTTP
        payload = {
            "mode": "buffer",
            "work_start": "11:00",
            "buffer_minutes": 60,
            "days": [1, 2, 3, 4, 5],
            "timezone": "Asia/Shanghai",
            "providers": {
                "agy-gemini": {"enabled": True, "model": "gemini-4-carbon-low", "effort": "low"},
                "agy-3p": {"enabled": False, "model": "claude-sonnet-5-5-low", "effort": "low"},
                "claude": {"enabled": True, "model": "haiku", "effort": "low"},
                "codex": {"enabled": False, "model": None, "effort": "low"},
                "custom": {"enabled": True, "command": ["rm", "-rf", "/"]},
            },
        }
        code, text, _ = self._req("POST", "/api/config", body=payload, headers=hdrs)
        self.assertEqual(code, 200)
        saved = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        # Disk custom block was preserved untouched; HTTP injection ignored!
        self.assertEqual(saved["providers"]["custom"]["command"], ["/usr/bin/true"])
        self.assertFalse(saved["providers"]["custom"]["enabled"])
        self.assertEqual(saved["schedule"]["trigger_time"], "07:02")
        self.assertEqual(
            Path(saved["runtime"]["sandbox_dir"]).resolve(),
            (self.cfg_path.parent / "sandbox").resolve(),
        )

        # Dry-run API works with zero token spend without requiring host-installed CLIs
        fake_bins = {"agy": "/fake/bin/agy", "claude": "/fake/bin/claude"}
        with mock.patch.object(qw, "resolve_binary", side_effect=lambda name, env=None: fake_bins.get(name)):
            code, text, _ = self._req(
                "POST",
                "/api/run",
                body={"dry_run": True, "skip_precheck": True},
                headers=hdrs,
            )
        self.assertEqual(code, 200)
        run_data = json.loads(text)
        self.assertTrue(run_data["dry_run"])
        self.assertEqual(len(run_data["results"]), 2)
        self.assertTrue(all(r["status"] == "dry_run" for r in run_data["results"]))

        # Schedule preview & antigravity-sidecar write
        code, text, _ = self._req("GET", "/api/schedule?backend=launchd")
        self.assertEqual(code, 200)
        sched_preview = json.loads(text)
        self.assertIn("dev.quota-warmup.agent", sched_preview["content"])
        expected_runner = str((self.cfg_path.resolve().parent / "bin" / "quota_warmup.py"))
        self.assertEqual(sched_preview["runner_path"], expected_runner)
        self.assertIn(expected_runner, sched_preview["content"])
        self.assertIn(str(self.hist_path.resolve()), sched_preview["content"])

        code, text, _ = self._req("GET", "/api/schedule?backend=cron")
        self.assertEqual(code, 200)
        cron_preview = json.loads(text)
        self.assertIn(f'--history "{self.hist_path.resolve()}"', cron_preview["content"])

        code, text, _ = self._req(
            "POST",
            "/api/schedule/install",
            body={"backend": "antigravity-sidecar"},
            headers=hdrs,
        )
        self.assertEqual(code, 200)
        self.assertTrue(self.sidecar_path.exists())
        sidecar_obj = json.loads(self.sidecar_path.read_text(encoding="utf-8"))
        self.assertEqual(sidecar_obj["builtin"], "schedule")

        # Wake endpoint
        code, text, _ = self._req("GET", "/api/wake")
        self.assertEqual(code, 200)
        wake_data = json.loads(text)
        self.assertEqual(wake_data["commands"]["enable"], "sudo pmset repeat wake MTWRF 07:00:00")

    def test_refresh_mode_no_cumulative_reload_drift(self) -> None:
        token, _ = self._bootstrap_token()
        hdrs = {"X-QW-Token": token}
        base_payload = {
            "mode": "refresh",
            "work_start": "11:00",
            "refresh_at": "12:00",
            "window_hours": 5.0,
            "safety_offset_minutes": 2,
            "days": [0, 1, 2, 3, 4, 5, 6],
            "timezone": "Asia/Shanghai",
            "providers": {
                "agy-gemini": {"enabled": True, "model": "gemini-4-carbon-low", "effort": "low"},
                "agy-3p": {"enabled": False, "model": None, "effort": "low"},
                "claude": {"enabled": False, "model": "haiku", "effort": "low"},
                "codex": {"enabled": False, "model": None, "effort": "low"},
            },
        }
        code, text, _ = self._req("POST", "/api/config", body=base_payload, headers=hdrs)
        self.assertEqual(code, 200)
        first = json.loads(text)
        self.assertEqual(first["config"]["schedule"]["ui_refresh_at"], "12:00")
        self.assertEqual(first["plan"]["trigger_time"], "07:02")
        self.assertEqual(first["plan"]["refresh_target"], "12:02")

        # Simulate page reload -> bootstrap -> save again using ui_refresh_at
        _, boot = self._bootstrap_token()
        reloaded_refresh_input = boot["config"]["schedule"]["ui_refresh_at"]
        self.assertEqual(reloaded_refresh_input, "12:00")
        second_payload = dict(base_payload, refresh_at=reloaded_refresh_input)
        code2, text2, _ = self._req("POST", "/api/config", body=second_payload, headers=hdrs)
        self.assertEqual(code2, 200)
        second = json.loads(text2)
        self.assertEqual(second["plan"]["trigger_time"], "07:02")
        self.assertEqual(second["plan"]["refresh_target"], "12:02")

    def test_dry_run_reports_missing_cli_as_failed(self) -> None:
        token, _ = self._bootstrap_token()
        hdrs = {"X-QW-Token": token}
        payload = {
            "mode": "buffer",
            "work_start": "11:00",
            "buffer_minutes": 60,
            "days": [1, 2, 3, 4, 5],
            "timezone": "Asia/Shanghai",
            "providers": {
                "agy-gemini": {"enabled": True, "model": "gemini-4-carbon-low", "effort": "low"},
                "agy-3p": {"enabled": False, "model": None, "effort": "low"},
                "claude": {"enabled": True, "model": "haiku", "effort": "low"},
                "codex": {"enabled": False, "model": None, "effort": "low"},
            },
        }
        code, _, _ = self._req("POST", "/api/config", body=payload, headers=hdrs)
        self.assertEqual(code, 200)
        with mock.patch.object(qw, "resolve_binary", return_value=None):
            code, text, _ = self._req(
                "POST",
                "/api/run",
                body={"dry_run": True, "skip_precheck": True},
                headers=hdrs,
            )
        self.assertEqual(code, 200)
        run_data = json.loads(text)
        self.assertEqual(len(run_data["results"]), 2)
        self.assertTrue(all(r["status"] == "failed" for r in run_data["results"]))

    def test_unsaved_default_config_run_isolates_sandbox_and_history(self) -> None:
        token, boot = self._bootstrap_token()
        hdrs = {"X-QW-Token": token}
        expected_sandbox = (self.cfg_path.parent / "sandbox").resolve()
        self.assertEqual(Path(boot["config"]["runtime"]["sandbox_dir"]).resolve(), expected_sandbox)

        captured_sandboxes = []
        captured_histories = []

        def _fake_run(provider, provider_cfg, *, sandbox_dir, history_path, **kwargs):
            captured_sandboxes.append(Path(sandbox_dir).resolve())
            captured_histories.append(Path(history_path).resolve())
            return {
                "provider": provider,
                "status": "dry_run",
                "reason": "mocked",
                "command": ["/fake/bin/cli"],
            }

        with mock.patch.object(qw, "run_provider_warmup", side_effect=_fake_run):
            code, text, _ = self._req(
                "POST",
                "/api/run",
                body={"dry_run": True, "skip_precheck": True},
                headers=hdrs,
            )
        self.assertEqual(code, 200)
        self.assertTrue(captured_sandboxes)
        self.assertTrue(all(s == expected_sandbox for s in captured_sandboxes))
        self.assertTrue(all(h == self.hist_path.resolve() for h in captured_histories))

    def test_html_dom_contract_integrity(self) -> None:
        """Guard test: ensures index.html preserves all data-qw-* hooks required by app.js."""
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        required_tokens = [
            'data-qw-timeline-track',
            'data-qw-warnings',
            'data-qw-mode="buffer"',
            'data-qw-mode="refresh"',
            'data-qw-mode="trigger"',
            'data-qw-mode-panel="buffer"',
            'data-qw-mode-panel="refresh"',
            'data-qw-mode-panel="trigger"',
            'data-qw-input="work_start"',
            'data-qw-input="buffer_minutes"',
            'data-qw-input="refresh_at"',
            'data-qw-input="trigger_at"',
            'data-qw-input="window_hours"',
            'data-qw-lang="en"',
            'data-qw-lang="zh"',
            'data-qw-wheel="time"',
            'data-qw-wheel="buffer"',
            'data-qw-day="0"',
            'data-qw-day="1"',
            'data-qw-day-preset="daily"',
            'data-qw-day-preset="weekdays"',
            'data-qw-provider="agy-gemini"',
            'data-qw-provider="agy-3p"',
            'data-qw-provider="claude"',
            'data-qw-provider="codex"',
            'id="qw-models-gemini"',
            'id="qw-models-3p"',
            'data-qw-quota-list',
            'data-qw-run-results',
            'data-qw-history-list',
            'data-qw-schedule-code',
            'data-qw-backend-tab="launchd"',
            'data-qw-backend-tab="antigravity-sidecar"',
            'data-qw-backend-tab="cron"',
            'data-qw-action="save-config"',
            'data-qw-action="dry-run"',
            'data-qw-action="real-run"',
            'data-qw-action="install-schedule"',
            'data-qw-action="uninstall-schedule"',
            'data-qw-cmd="pmset_enable"',
            'data-qw-cmd="pmset_cancel"',
            'data-qw-copy="pmset_enable"',
            'data-qw-toast-stack',
            'src="./app.js"',
        ]
        missing = [tok for tok in required_tokens if tok not in html]
        self.assertEqual(missing, [], f"index.html 缺少必须的契约锚点: {missing}")


if __name__ == "__main__":
    unittest.main()

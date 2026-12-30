# Changelog

All notable changes to **Quota Warmup** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-30

### Added
- English-default bilingual Web UI and documentation (`README.md` + `README.zh-CN.md`, top-left `EN / 中文` toggle), drum wheel time/buffer pickers, reactive dawn sky hero, and honest multi-platform quota visibility (Antigravity `Live`, Codex `Local Snapshot`, Claude `Estimated`).
- CLI `--version` / `-V` flag exposing the current `quota-warmup` version (`0.2.0`).
- Machine-readable `doctor --json` output (with optional `--plist`) exposing structured platform, CLI binary, scheduler, config, and warning fields for AI agents and scripts.
- macOS `doctor` checks for staged `launchd` runner drift (SHA-256 mismatch and path verification between `~/.quota-warmup/bin/quota_warmup.py` and the current repository script), explicit `launchctl` availability/timeout states, and read-only `pmset -g sched` power schedule inspection with `ok` / `empty` / `unavailable` status reporting.
- Cross-platform GitHub Actions CI workflow (Ubuntu 24.04 & macOS × Python 3.9–3.12), `CONTRIBUTING.md`, `CHANGELOG.md`, and structured GitHub Issue templates.

### Fixed
- **macOS TCC `Operation not permitted` on `launchd` triggers**: `schedule --backend launchd --install` now atomically stages a standalone runner copy into `~/.quota-warmup/bin/quota_warmup.py` (outside `~/Documents`, `~/Desktop`, and `~/Downloads`) and warns in `doctor` if an existing LaunchAgent still points into a TCC-protected directory.
- **Web server custom-path isolation**: `quota_warmup_server.py` now derives `sandbox` and log directories from the configured `config_path` / `history_path` (including unsaved default config runs) and propagates `--history` into generated `launchd` and `cron` commands instead of falling back to `~/.quota-warmup/`.

## [0.1.0] - 2026-12-25 (Initial Public Snapshot)

### Added
- Initial public repository snapshot of the **Quota Warmup** Agent Skill (`SKILL.md`, `install.sh`, and zero-dependency Python 3.9+ engine; pre-tag baseline commit `be64d0a`).
- Reverse schedule planner (`plan` / `configure`) with top-of-hour `+2 min` safety offset, wasted-window guard, and midnight weekday shift.
- Multi-platform minimal-token runners for Antigravity (`agy-gemini`, `agy-3p`), Claude Code (`claude`), OpenAI Codex CLI (`codex`), and custom CLIs (`custom`).
- Zero-build localhost Web UI (`127.0.0.1:18765`) with Host, Origin, and CSRF protection.
- macOS `launchd` + `pmset` wake helper, Linux `cron`, and Antigravity sidecar schedule generators, backed by unit and DOM-contract tests.

[0.2.0]: https://github.com/Aaaaq-as/quota-warmup/compare/be64d0a...v0.2.0
[0.1.0]: https://github.com/Aaaaq-as/quota-warmup/commit/be64d0a

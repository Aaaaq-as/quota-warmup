# Quota Warmup — 5-Hour AI Quota Pre-Warmer Skill

[![CI](https://github.com/Aaaaq-as/quota-warmup/actions/workflows/ci.yml/badge.svg)](https://github.com/Aaaaq-as/quota-warmup/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Aaaaq-as/quota-warmup)](https://github.com/Aaaaq-as/quota-warmup/releases)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](./CONTRIBUTING.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)

> Send one minimal-token `"OK"` ping before you wake up to start the 5-hour quota clock early. When you start working at 11:00 and finish Round 1 at 12:00, Round 2 unlocks right on time — turning a 4-hour idle wait into **seamless back-to-back full windows**.

Supports **Antigravity (Gemini CLI / Desktop)**, **Claude Code**, **OpenAI Codex CLI**, and custom CLIs. Built on the open Agent Skills specification with **zero third-party dependencies** (Python 3.9+ stdlib only) and a **zero-build bilingual local Web UI** (English default, top-left `EN / 中文` toggle).

English · [简体中文](README.zh-CN.md)

---

## How It Works

```text
[Without pre-warming: start at 11:00]
11:00 First request  ──► 5h window (11:00 ~ 16:00)
12:00 Round 1 spent  ──► stuck waiting 4 hours until 16:00!

[With Quota Warmup: start the clock early]
07:00 macOS pmset wakes quietly & reconnects Wi-Fi (optional)
07:02 Sends 1 tiny "OK" ping ──► 5h window (07:02 ~ 12:02)
11:00 Wake up & use Round 1 at full speed
12:02 Round 2 resets to 100% (12:02 ~ 17:02) ──► zero idle wait!
```

### Automatic Reverse Formula

Instead of doing mental clock math, tell the UI (or your AI) **when you start working** and **how long Round 1 should last** (or your target reset time):

```text
Warmup Ping Time = Work Start + Round 1 Buffer - Window Length + Safety Offset (+2 min default)
Mac Wake Time    = Warmup Ping Time - Wake Lead Time (2 min default)
```

- **Top-of-hour protection**: Default `+2 min` safety offset (e.g. `07:02`) prevents `06:59` from being rounded down to `06:00` on whole-hour quota systems.
- **Wasted-window guard**: Setting `06:00` for an `11:00` start triggers an explicit warning because Round 1 expires before you wake up.
- **Midnight weekday shift**: An early `03:00` start that warms up at `23:02` the previous evening automatically shifts `Mon–Fri` to `Sun–Thu`.

---

## Multi-Platform Support & Quota Visibility

| Provider | Target Tool / Pool | Minimal-Token Ping Strategy | Quota Panel Source (Zero Tokens) |
| :--- | :--- | :--- | :--- |
| `agy-gemini` | Antigravity Gemini 5h Pool (`gemini-5h`) | `--effort low` + `--disable-slash-commands` + lightweight model | **Live** via `agy usage --json` (exact 5h & weekly % + reset; auto-skips if active) |
| `agy-3p` | Antigravity Claude/GPT 5h Pool (`3p-5h`) | Same as above (independent pool, optional) | **Live** via `agy usage --json` |
| `codex` | OpenAI Codex CLI | `codex exec --ephemeral --no-read-memories --no-subagents --ignore-rules --effort low --reasoning-summary none -s read-only` | **Local Snapshot** from `~/.codex/sessions/.../*.jsonl` `rate_limits` (exact 5h & weekly % + reset, zero network/auth reads) |
| `claude` | Claude Code CLI | `--tools ""` + `--strict-mcp-config` + minimal `--system-prompt` + `--no-session-persistence` + `--model haiku` | **Estimated** active 5h window from local session logs & warmup history (`N/A` % — official CLI has no `%` API) |
| `custom` | Any custom CLI | User-defined `command` array in `~/.quota-warmup/config.json` | Local history & debounce guard |

---

## Quick Install as an Agent Skill

```bash
git clone https://github.com/Aaaaq-as/quota-warmup.git
cd quota-warmup
./install.sh --target all
```

`install.sh` symlinks the skill into all detected global skill directories (or pick `--target antigravity|claude|codex|agents`):
- `~/.gemini/config/skills/quota-warmup` (Antigravity)
- `~/.claude/skills/quota-warmup` (Claude Code)
- `~/.codex/skills/quota-warmup` (Codex)
- `~/.agents/skills/quota-warmup` (Generic Agents)

Once installed, simply tell your AI:
> **"Open the quota-warmup UI page."**
> Or configure via chat: **"Configure quota-warmup: I start work at 11:00 daily and want my quota to reset at 12:00."**

---

## Local Interactive Web UI (Zero Build)

No `npm install` or bundler required — launch directly with Python 3 (strictly bound to `127.0.0.1` with Host, Origin, and CSRF token protection):

```bash
python3 skills/quota-warmup/scripts/quota_warmup.py ui
```

Highlights:
- **English by default** with a top-left **`EN / 中文`** toggle (`localStorage` persisted)
- **Silky drum wheel pickers** for Work Start, Round 1 Buffer, Target Reset, and Manual Ping (inertia drag, scroll-snap, click-to-center, keyboard stepping)
- **Living alpine dawn hero** with subtle ambient motion and a time-reactive sky arc tied to your warmup ping time
- **Multi-platform quota panel** showing Antigravity (`Live`), OpenAI Codex (`Local Snapshot`), and Claude Code (`Estimated`) side-by-side with honest provenance badges
- **Dry-run verification, live ping, `launchd` / `antigravity-sidecar` / `cron` previews, and one-click `pmset` command copying**

---

## CLI Usage

```bash
SCRIPT="skills/quota-warmup/scripts/quota_warmup.py"

# 1. Inspect local CLIs, timezone, power state, pmset wake schedule, and launchd/TCC status
python3 "$SCRIPT" doctor
python3 "$SCRIPT" doctor --json
python3 "$SCRIPT" --version

# 2. Preview schedule math (no disk write, zero tokens)
python3 "$SCRIPT" plan --work-start 11:00 --buffer-minutes 60 --days daily

# 3. Write config
python3 "$SCRIPT" configure \
  --work-start 11:00 \
  --buffer-minutes 60 \
  --days daily \
  --providers agy-gemini,claude,codex

# 4. Dry-run verification (required before scheduling)
python3 "$SCRIPT" run --dry-run

# 5. Preview / install macOS launchd agent (Linux: --backend cron)
python3 "$SCRIPT" schedule --backend launchd
python3 "$SCRIPT" schedule --backend launchd --install

# 6. Print macOS pmset sleep wake commands
python3 "$SCRIPT" wake

# 7. Check live/local quota pools & warmup history
python3 "$SCRIPT" status
```

---

## macOS Sleep & Lid-Closed Wake Notes

- `launchd` alone will not wake a sleeping Mac. Pair it with `pmset repeat wake` set 2 minutes early (the runner waits up to 45s for Wi-Fi after wake).
- On MacBook models, keep the laptop **plugged in** so DarkWake can complete network requests while closed.
- See [skills/quota-warmup/references/macos-sleep-and-pmset.md](./skills/quota-warmup/references/macos-sleep-and-pmset.md).

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Security & Scope

- Uses only your already-authenticated official CLIs / native Automations to send one minimal prompt per day — no credential spoofing, no private API scraping, no rate-limit bypassing.
- All ping processes execute inside an empty sandbox directory (`~/.quota-warmup/sandbox`), never reading your code repositories.
- Local quota monitoring reads passive session logs read-only (`~/.codex/sessions/`, `~/.claude/projects/`) and never reads auth tokens or Keychain entries.
- Pre-warming optimizes daily 5-hour window alignment only; it does not increase weekly quota caps.

## License

MIT — see [LICENSE](./LICENSE).

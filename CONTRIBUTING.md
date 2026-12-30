# Contributing to Quota Warmup

Thanks for helping improve **Quota Warmup**! This project aims to stay lightweight, trustworthy, and effortless to run anywhere Python 3.9+ is installed.

## Core Design Principles

1. **Zero third-party dependencies**: Both the CLI engine (`quota_warmup.py`) and the local Web UI (`quota_warmup_server.py` + `web/`) must run on the Python 3.9+ standard library and vanilla browser APIs only. Do not add `pip` or `npm` build requirements.
2. **Read-only, honest quota reporting**: Never scrape private endpoints, spoof credentials, or fabricate percentage numbers when a platform does not expose them.
3. **English-default bilingual UX**: User-facing documentation and Web UI default to English while keeping Chinese (`zh-CN`) parity via `README.zh-CN.md` and the `EN / 中文` toggle.
4. **Localhost-only Web UI security**: Keep `quota_warmup_server.py` bound to `127.0.0.1` with Host, Origin, and CSRF token verification intact.

## Running Tests Locally

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile skills/quota-warmup/scripts/*.py tests/*.py
bash -n install.sh
```

## Submitting a Pull Request

1. Fork the repository and branch from `main`.
2. Add or update unit tests in `tests/` (reproduce bugs red-before-green where possible).
3. Ensure all unit tests and syntax checks pass locally.
4. Keep PRs focused on one clear change. When fixing platform-specific issues, include the output of `python3 skills/quota-warmup/scripts/quota_warmup.py doctor --json` after reviewing and redacting any personal usernames, local absolute paths, or power schedule details you do not wish to share publicly.

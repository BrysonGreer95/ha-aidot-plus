# AGENTS.md

Home Assistant custom integration `aidot_plus`: per-light patterns and a self-healing AiDot login on top of the core `aidot` integration. Plan: `docs/plan.md`.

## Rules

- Branch and PR; never push to `main`. Every PR carries one risk label; anything changing CI, merge gates or house automations is `door-one-way`.
- One connection per controller: always go through the core integration's `DeviceClient`. Never open a second session from inside Home Assistant.
- No new runtime dependencies. `python-aidot` comes from the core integration; don't pin it in `manifest.json`.
- Plain code over AI features.

## Commands

- Setup: `uv venv -p 3.13 .venv && . .venv/bin/activate && uv pip install -r requirements-test.txt`
- Check: `scripts/verify.sh` (same as CI)
- Hooks: `git config core.hooksPath .githooks`

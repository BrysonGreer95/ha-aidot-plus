# AGENTS.md

Home Assistant custom integration `aidot_plus`: per-light patterns and a self-healing AiDot login on top of the core `aidot` integration. Plan: `docs/plan.md`.

## Rules

- Branch and PR; never push to `main`. Every PR carries one risk label; anything changing CI, merge gates or house automations is `door-one-way`.
- One connection per controller: always go through the core integration's `DeviceClient`. Never open a second session from inside Home Assistant.
- No new runtime dependencies. `python-aidot` comes from the core integration; don't pin it in `manifest.json`.
- Plain code over AI features.
- The Eave Lights micro app (`custom_components/aidot_plus/microapp/`) is plain HTML, CSS and ES modules: no build step, no dependencies. It talks to Home Assistant only through the Micro Apps SDK, and its manifest lists exactly the actions it uses. Keep DOM-free logic in `lights.js` with tests in `microapp-tests/`.

## Commands

- Setup: `uv venv -p 3.13 .venv && . .venv/bin/activate && uv pip install -r requirements-test.txt`
- Check: `scripts/verify.sh` (same as CI)
- Hooks: `git config core.hooksPath .githooks`

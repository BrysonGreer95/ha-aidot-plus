# AiDot Plus

Home Assistant add-on for Linkind permanent outdoor lights on the core [AiDot integration](https://www.home-assistant.io/integrations/aidot/):

- **Per-light patterns** over the local network (`aidot_plus.set_pattern`).
- **Login that heals itself.** When AiDot expires the cloud login, it logs in again and retries, so built-in effects keep working.
- **Quiet logs.** The library writes every packet (with the light's local password) to the log at WARNING. This drops those to ERROR.

It reuses the core integration's connection to each controller, so there's still one connection per controller. Tested against controller model `LK.light.A002015` on HA 2026.11.

## Install

1. Copy `custom_components/aidot_plus` into Home Assistant's `/config/custom_components/`, then restart Home Assistant. With the Terminal & SSH add-on and a read-only GitHub token for this repo:
   ```bash
   cd /tmp && rm -rf ha-aidot-plus && git clone --depth 1 https://<token>@github.com/BrysonGreer95/ha-aidot-plus
   mkdir -p /config/custom_components && rm -rf /config/custom_components/aidot_plus
   cp -r ha-aidot-plus/custom_components/aidot_plus /config/custom_components/ && rm -rf ha-aidot-plus
   ```
   If the repo is public, HACS can install and update it instead (Custom repositories > Integration).
2. Settings > Devices & services > Add integration > AiDot Plus. Enter the light count (72 for a 100 ft strand).

## Set a pattern

```yaml
action: aidot_plus.set_pattern
data:
  entity_id: light.eave_lights
  colors: [red, green, warm_white]
  repeat: 3          # lights in a row per color
  brightness_pct: 80
```

Colors: `warm_white`, `cool_white`, `neutral_white`, `off`, any CSS color name, `"#ff8000"`, `[r, g, b]` or `[r, g, b, cool_white, warm_white]`. The list repeats along the strand. `offset` shifts it that many lights; step it in a script for a chase.

Built-in effects still go through the AiDot cloud. Patterns don't.

## Log in again

`aidot_plus.relogin` forces a fresh AiDot login. It also happens on its own whenever AiDot rejects the token.

## Speed test

`tools/speedtest.py` measures how fast the controller takes new patterns, which decides whether animations and music sync are realistic. Turn the AiDot integration off in Home Assistant first (the controller handles one local connection at a time), then from WSL:

```bash
python3 -m venv .venv && .venv/bin/pip install python-aidot==0.3.59
.venv/bin/python tools/speedtest.py --ip <controller IP>
```

It asks for your AiDot login, runs about 30 seconds of tests on the lights, restores the pattern, and writes `speedtest-results.json`. Turn AiDot back on after.

## Develop

```bash
uv venv -p 3.13 .venv && . .venv/bin/activate && uv pip install -r requirements-test.txt
scripts/verify.sh
```

Plan: [docs/plan.md](docs/plan.md). Protocol credit: [mrzammit/linkind-poc](https://github.com/mrzammit/linkind-poc) (MIT).

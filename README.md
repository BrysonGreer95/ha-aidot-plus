# AiDot Plus

Home Assistant add-on for Linkind permanent outdoor lights on the core [AiDot integration](https://www.home-assistant.io/integrations/aidot/):

- **Per-light patterns** over the local network (`aidot_plus.set_pattern`).
- **Login that heals itself.** When AiDot expires the cloud login, it logs in again and retries, so built-in effects keep working.
- **Saved looks and the roofline layout**, stored in Home Assistant: `save_look`, `apply_look`, `delete_look`, `set_layout`, `add_section`, and a **Look** selector per light (`select.eave_lights_look`) so automations, scripts and voice assistants can pick a look.
- **One scene menu per light** (`aidot_plus.run_scene`): saved looks plus the looks of any script that lists the light, like a Light scenes script. The Eave Lights app and the GreerHome panel and phone app all show this same menu.
- **Eave Lights micro app** (in `custom_components/aidot_plus/microapp/`): pick a scene from the menu at the top and it goes on at once; paint the roofline light by light and send it with Apply (or turn on Auto update), both under the roofline; and save looks. The roofline shows the bulbs as they are on the house. A full-screen editor turns sideways on a phone. It opens in any [Micro Apps](https://github.com/BrysonGreer95/ha-microapps) host, like the GreerHome panel and phone app. Installing AiDot Plus installs it.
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

## Looks

```yaml
action: aidot_plus.apply_look
data:
  entity_id: light.eave_lights
  name: Candy cane
```

Or `select.select_option` on `select.eave_lights_look`. Looks store one color per light (`"rrggbbccww"`). A look saved before you added lights carries its repeat on over the new ones (red, red, green, green, white keeps going), on the house and in the app.

The Look selector also has `live_known`, `live_pixels` (one color per installed light, as on the house now) and `live_brightness_pct`. Something outside AiDot Plus, like a built-in effect, sets `live_known` to false. The recorder leaves these out.

## Scenes

`aidot_plus/devices` lists a `scenes` menu per light. It holds the looks of every script whose `lights` field lists the light (an entity selector with `include_entities`) and that has a `look` select, then the saved looks those don't already cover. A label like `Christmas: Classic` goes under Christmas as Classic; one with no colon goes under Scenes. `scene` is the item on now.

```yaml
action: aidot_plus.run_scene
data:
  entity_id: light.eave_lights
  scene: script.light_scenes/christmas   # or look/Candy cane
```

A script's look runs the script with `look` and `lights: [the light]`. Only items on the menu run.

## Layout

`aidot_plus.set_layout` records how many lights are installed and the run's sections in wiring order: which way each goes as you face the house (`right`, `left`, `up`, `down` or a diagonal), its kind: bulbs, tucked bulbs (out of sight; still paintable, but repeating patterns skip them), or a cord (a stretch with no bulbs, drawn only). `set_pattern` with `exact: true` sets one color per bulb, tucked ones included; the Eave Lights app paints that way. Patterns and looks only light the installed lights. The Eave Lights app edits this under Edit roofline. The controller's own light count (the integration option, 72 for a 100 ft strand) is the most the layout can hold.

Added a strand? Raise the light count in AiDot Plus's options, then `aidot_plus.add_section` puts it in the layout where it sits in the chain (`position: 0` is first after the controller) and raises the installed lights. Saved looks get the new bulbs, off, in the same place, so every other bulb keeps its color.

```yaml
action: aidot_plus.add_section
data:
  entity_id: light.eave_lights
  position: 0
  name: Left corner
  count: 12
  direction: down
```

## Shows

`aidot_plus.play_show` starts a song on a speaker and plays a light show along with it, timed to the beat. The show waits for the speaker to start, ends when the song does, then puts back the look that was on before (warm white if there wasn't one). Anything else sent to the light stops the show. `aidot_plus.stop_show` stops it and pauses the song. The Eave Lights app has both under Shows.

```yaml
action: aidot_plus.play_show
data:
  entity_id: light.eave_lights
  show: jingle_bells
  media_player: media_player.kitchen_echo_dot
  delay: 0.5  # raise if the lights run ahead of the music
```

Jingle Bells plays Michael Bublé and The Puppini Sisters' version (123 BPM) through Alexa Media Player's `APPLE_MUSIC` search. Shows live in `show.py`.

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
scripts/verify.sh   # ruff, pytest, and the micro app's helper tests (Node 22)
```

Plan: [docs/plan.md](docs/plan.md). Protocol credit: [mrzammit/linkind-poc](https://github.com/mrzammit/linkind-poc) (MIT).

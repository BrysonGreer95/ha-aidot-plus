# Plan

Goal: custom looks on the Linkind eave lights, run from Home Assistant, over the local network, with one connection per controller. Reliability first.

## Done (PR #1)

| Story | Result |
| --- | --- |
| Per-light static patterns | `aidot_plus.set_pattern` sends a `colorSync` canvas over the core integration's TCP connection. |
| Login heals itself | Re-login and one retry on a 401 from the AiDot cloud; reauth prompt if the password is wrong. |
| Quiet library logs | `aidot.device_client` and `aidot.discover` at ERROR. |
| Speed test | `tools/speedtest.py`, checked against a fake controller in tests. |
| Repo setup | `verify`, Gemini audit, PR template, push hook, ruleset file. |

## Next

| # | Story | Needs |
| --- | --- | --- |
| 1 | Install and try `set_pattern` on the eaves | Bryson installs |
| 2 | Run the speed test | Bryson, from WSL |
| 3 | Animations: `aidot_plus.play` runs a chase, fade or frame list in the background at a rate the speed test proves safe; any other command on the light stops it | Speed test results |
| 4 | Roofline zones: name light ranges (upper, peak, lower) in options so patterns can target a section | Light numbers for each section |
| 5 | Holiday looks as patterns in `script.light_scenes` (Christmas, Eagles, July 4th) | Story 1 |
| 6 | Built-in effects over the LAN: check whether `runLScript` works locally, then drop the cloud for effects | Spike |
| 7 | Song light shows: a timed sequence of patterns that plays with a song (not live beat detection). Design in xLights (open source), export the sequence, `aidot_plus.play_show` plays it while HA starts the song on an Echo, with an adjustable start offset | Speed test results, story 3 |
| 8 | Upstream `colorSync` and the re-login fix to python-aidot / HA core, then retire what lands | Stories 1-3 stable |

## Constraints

- One local session per controller. Concurrent sessions dropped in the linkind-poc tests, so everything goes through the core integration's `DeviceClient`.
- Built-in effects are cloud commands (`/devices/execute/diffCommand`).
- Depends on core `aidot` internals (`runtime_data.client`, `device_coordinators`). Recheck after HA updates that touch `homeassistant/components/aidot`.
- House rules apply: nothing runs after 11:30 PM, no flashing in bedrooms (outdoor only here).

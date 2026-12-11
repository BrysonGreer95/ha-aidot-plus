"""Constants for AiDot Plus."""

DOMAIN = "aidot_plus"
AIDOT_DOMAIN = "aidot"

CONF_BULB_COUNT = "bulb_count"
DEFAULT_BULB_COUNT = 72

ATTR_COLORS = "colors"
ATTR_REPEAT = "repeat"
ATTR_OFFSET = "offset"
ATTR_BRIGHTNESS_PCT = "brightness_pct"

SERVICE_SET_PATTERN = "set_pattern"
SERVICE_RELOGIN = "relogin"

# EffectMode value the controller uses for a static per-light canvas.
CANVAS_EFFECT_MODE = 65535

# The library logs every packet at WARNING, including the light's local
# password, and its heartbeat alone writes thousands of lines a day.
NOISY_LOGGERS = ("aidot.device_client", "aidot.discover")

ATTR_NAME = "name"
ATTR_LIGHTS = "lights"
ATTR_SECTIONS = "sections"
ATTR_CLOSED = "closed"

SERVICE_SAVE_LOOK = "save_look"
SERVICE_APPLY_LOOK = "apply_look"
SERVICE_DELETE_LOOK = "delete_look"
SERVICE_SET_LAYOUT = "set_layout"
SERVICE_ADD_SECTION = "add_section"
ATTR_POSITION = "position"

WS_DEVICES = "aidot_plus/devices"

ATTR_SHOW = "show"
ATTR_MEDIA_PLAYER = "media_player"
ATTR_DELAY = "delay"
ATTR_BPM = "bpm"

SERVICE_PLAY_SHOW = "play_show"
SERVICE_STOP_SHOW = "stop_show"
SERVICE_RUN_SCENE = "run_scene"

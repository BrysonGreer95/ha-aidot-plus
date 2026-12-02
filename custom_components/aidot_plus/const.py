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

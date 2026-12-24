"""Names and numbers used across Govee Zones."""

from datetime import timedelta

DOMAIN = "govee_zones"
SOURCE = "govee_light_local"

# How each model is divided: zones and columns. Zones count up from the bottom
# of the first column, then from the bottom of the next one.
MODELS = {
    "H1630": (4, 1),
    "R1630": (4, 1),
    "H6056": (12, 2),
    "H6076": (7, 1),
}

FADE_IN = 1.4  # seconds
FADE_OUT = 1.0
FADE_PICK = 0.5
WARM = (255, 167, 87)  # when a lamp cannot say what color it had
ALIVE = timedelta(seconds=20)
GONE = 120  # seconds a bulb may be unreachable before its mode ends

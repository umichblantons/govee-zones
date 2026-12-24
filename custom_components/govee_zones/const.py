"""Names and numbers used across Govee Zones."""

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class Habits:
    """How a bulb that is driven through Home Assistant behaves."""

    every: float = 0.4  # seconds between two commands
    lag: float = 0.35  # seconds from a command to its light
    fade: bool = True  # it takes transition times and glides through them
    slow: bool = False  # it needs seconds for a new color, no matter what
    glow: float = 1.4  # how steeply its light falls when it is dimmed; lower keeps it brighter
    gamma: float = 1.0  # how steeply its LEDs follow a color; 1: as steep as they are told
    cool: float = 0.0  # blue that its green needs to look like the green of the Govee lamps


# measured on camera, by the model in the device registry
HABITS = {
    # waits until a transition is over and only then changes, so it gets many small steps instead
    "Smart RGBTW Bulb": Habits(every=0.33, lag=0.4, fade=False, gamma=2.2, cool=0.12),
    # takes two seconds from one color to the next
    "H6008": Habits(every=0.5, lag=1.2, fade=False, slow=True, glow=0.7),
}

FADE_IN = 1.4  # seconds
FADE_OUT = 1.0
FADE_PICK = 0.5
WARM = (255, 167, 87)  # when a lamp cannot say what color it had
ALIVE = timedelta(seconds=20)
GONE = 120  # seconds a bulb may be unreachable before its mode ends

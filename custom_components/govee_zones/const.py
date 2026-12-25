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
    lag: float = 0.3  # seconds it is behind the Govee lamps, which are a little late themselves
    fade: bool = True  # it takes transition times and glides through them
    glow: float = 1.0  # how much more steeply than its LEDs its light falls when it is dimmed
    gamma: float = 1.0  # how steeply its LEDs follow a color; 1: as steep as they are told
    cool: float = 0.0  # blue that its green needs to look like the green of the Govee lamps
    clear: float = 1.0  # how bright, to the eye, a color can get before a small globe washes out to white. Red is a fifth as bright as white, green two thirds
    deep: bool = False  # only deep colors: frosted glass turns milky with any white in the light, and with bright yellow or cyan
    dark: float = 0.3  # seconds it needs to go dark
    turn: float = 0.0  # seconds it needs to change its color while it is dark. Without them it would be seen passing through yellow on its way from red to green


# measured on camera, by the model in the device registry
HABITS = {
    # waits until a transition is over and only then changes, so it gets many small steps instead
    "Smart RGBTW Bulb": Habits(every=0.2, lag=0.25, fade=False, glow=0.9, gamma=2.2, cool=0.12),
    # glides for half a second by itself; with transition times it stacks them up and falls behind. A small globe of frosted glass
    "H6008": Habits(every=0.25, lag=0.3, fade=False, glow=0.8, clear=0.33, deep=True, dark=0.45, turn=0.3),
}

FADE_IN = 1.4  # seconds
FADE_OUT = 1.0
FADE_PICK = 0.5
WARM = (255, 167, 87)  # when a lamp cannot say what color it had
ALIVE = timedelta(seconds=20)
GONE = 120  # seconds a bulb may be unreachable before its mode ends

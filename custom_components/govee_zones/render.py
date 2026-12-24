"""What every zone shows at a moment in time.

A mode is a function of the clock and of where a zone stands, so all lamps stay
in step without talking to each other. It returns red, green and blue from 0 to
1 as the eye sees them; the engine turns that into what an LED needs.

How the modes are built, after the classic LED animations (Pacifica, Pride and
TwinkleFox by Mark Kriegsman, and the slow effects of WLED):

    one field   the whole home is one long strip, and one pattern flows through it;
                a lamp shows the piece of the pattern that is where it stands
    waves       everything moves on sine waves that never start, stop or jump
    two layers  colors flow, and light runs through them faster
    together    what happens to one lamp happens to all of them on the same beat
    wide        with four to seven zones a lamp can only show a part of a shape,
                so a shape is as long as a lamp or longer
    rhythm      what happens now and then happens on a steady beat and always
                travels the same way, so it never looks random
    pure        two of the three LEDs at most; the third one only makes a color pale
    neighbors   colors that follow each other mix well; opposite ones, like red and
                green, trade places in the dark, never through yellow
    on the wall the zones of a lamp mix on the wall behind it, and that is what a room
                sees: a lamp shows a part of a wave, not a whole one, or the wall stands still
"""

from dataclasses import dataclass
from math import cos, exp, floor, pi, sin

RGB = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Zone:
    """Where a zone stands."""

    along: float  # how far along the open space: 0 at one end, 1 at the other
    up: float = 0.5  # how high in its lamp: 0 at the bottom, 1 at the top
    gap: float = 1.0  # how far the next zone of the lamp is
    tall: bool = False  # the lamp has several zones, so it can show something moving inside it
    alone: bool = False  # the lamp stands in a room of its own and performs by itself
    seed: float = 0.0  # a different number for every lamp and column
    side: int = 0  # -1 and 1 for the two columns of a pair
    route: float = 0.0  # when something that walks through the home gets here: 0 first, 1 last
    home: float = 0.0  # where the middle of its lamp is along the open space
    run: float = 0.5  # where it is in its own lamp, the way things travel: 0 first, 1 last


# How much of a pattern one lamp shows. The zones of a lamp mix on the wall: with a whole wave inside a lamp, the wall would never change
ALONE = 0.24  # how long the route through a lamp on its own is
TALL = 0.16  # and through any other tall lamp
FLAT = 1.1  # how much more of the pattern a lamp that lies flat shows than its length would


def route(along: float, up: float, tall: bool, alone: bool, side: int) -> float:
    """The way through the home: up one lamp, on to the next, up the first bar of a pair and down the second."""
    if not tall:
        return along
    if alone:
        return ALONE * up
    if side:
        return along - 0.1 + 0.16 * (up if side < 0 else 1 - up)
    return along + TALL * up


# building blocks ------------------------------------------------------------
def rand(n: float) -> float:
    """A fixed random number from 0 to 1 for every n."""
    x = sin(n * 12.9898 + 78.233) * 43758.5453
    return x - floor(x)


def ease(x: float) -> float:
    x = 0.0 if x < 0 else 1.0 if x > 1 else x
    return x * x * (3 - 2 * x)


def noise(x: float, y: float = 0.0) -> float:
    """Smooth random hills from 0 to 1."""
    i, j = floor(x), floor(y)
    u, v = ease(x - i), ease(y - j)
    a, b = rand(i + j * 57.0), rand(i + 1 + j * 57.0)
    c, d = rand(i + (j + 1) * 57.0), rand(i + 1 + (j + 1) * 57.0)
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v


def wave(x: float) -> float:
    """Up and down once per whole number, 1 at 0."""
    return 0.5 + 0.5 * cos(2 * pi * x)


def hill(x: float, width: float) -> float:
    """A soft bump, 1 at x = 0."""
    x /= width
    return exp(-x * x) if -4 < x < 4 else 0.0


def spot(z: Zone, y: float, width: float) -> float:
    """Something at height y, never so narrow that it hops between two zones."""
    return hill(z.up - y, max(width, 0.85 * z.gap))


def tail(age: float, rise: float, fall: float) -> float:
    """Comes up in rise seconds, then fades away."""
    if age < 0:
        return 0.0
    return ease(age / rise) if age < rise else exp((rise - age) / fall)


def mix(a: RGB, b: RGB, x: float) -> RGB:
    x = 0.0 if x < 0 else 1.0 if x > 1 else x
    return (a[0] + (b[0] - a[0]) * x, a[1] + (b[1] - a[1]) * x, a[2] + (b[2] - a[2]) * x)


def full(c: RGB, light: float = 1.0) -> RGB:
    """The color at full strength, then dimmed to light."""
    top = max(c)
    if top <= 0:
        return (0.0, 0.0, 0.0)
    k = (0.0 if light < 0 else 1.0 if light > 1 else light) / top
    return (c[0] * k, c[1] * k, c[2] * k)


def over(*layers: RGB) -> RGB:
    """Lights on top of each other. The brightest one gives the color, so that two colors never add up to white."""
    top = total = red = green = blue = 0.0
    for r, g, b in layers:
        light = max(r, g, b)
        top = max(top, light)
        weight = light**5  # times the color at full strength
        total += weight * light
        red, green, blue = red + weight * r, green + weight * g, blue + weight * b
    return full((red, green, blue), top) if total > 0 else (0.0, 0.0, 0.0)


def rgb(*colors: str) -> list[RGB]:
    return [(int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255) for c in colors]


def ramp(colors: list[RGB], x: float) -> RGB:
    """The colors spread evenly from 0 to 1."""
    x = (0.0 if x < 0 else 1.0 if x > 1 else x) * (len(colors) - 1)
    i = min(int(x), len(colors) - 2)
    return mix(colors[i], colors[i + 1], x - i)


def pure(c: RGB) -> RGB:
    """The same color without the white in it. What is meant to be white stays white."""
    top, low = max(c), min(c)
    if low <= 0:
        return c
    keep = low * ease((low / top - 0.45) / 0.3)
    k = top / (top - low + keep)
    return ((c[0] - low + keep) * k, (c[1] - low + keep) * k, (c[2] - low + keep) * k)


def unlike(a: RGB, b: RGB) -> float:
    """0 for the same color, 1 for colors that share no light."""
    long = (sum(v * v for v in a) * sum(v * v for v in b)) ** 0.5
    return 1 - sum(v * w for v, w in zip(a, b)) / long if long > 0 else 0.0


def melt(a: RGB, b: RGB, x: float) -> RGB:
    """From one color to another. Alike colors blend; the more they differ, the darker it gets where they change places."""
    if x <= 0 or x >= 1:
        return a if x <= 0 else b
    far = ease(unlike(a, b) * 1.6)
    light = max(a) + (max(b) - max(a)) * x
    step = ease((x - 0.5) / (1 - 0.8 * far) + 0.5)
    return full(mix(full(a), full(b), step), light * (1 - 0.8 * far * hill(x - 0.5, 0.24)))


def dim(c: RGB, light: float) -> RGB:
    return (c[0] * light, c[1] * light, c[2] * light)


def ring(colors: list[RGB], x: float, hold: float = 0.0) -> RGB:
    """The colors in a ring, once around per whole number, one melting into the next. Hold is how much of the way a color stays itself."""
    x = (x - floor(x)) * len(colors)
    i = int(x) % len(colors)
    return melt(colors[i], colors[(i + 1) % len(colors)], (x - int(x) - 0.5) / (1 - hold) + 0.5)


def swell(z: Zone, t: float, seconds: float, waves: float, depth: float) -> float:
    """Light that rolls through the home: a number of waves from one end to the other, each taking so many seconds to pass."""
    return 1 - depth * (1 - wave(z.route * waves - t / seconds))


def shade(z: Zone) -> float:
    """Where a zone is on the way of the colors. Light moves all through a lamp, but its colors stay close, or they would mix to white on the wall."""
    return z.home + 0.8 * (z.route - z.home)


def sway(t: float, z: Zone, *layers: tuple[float, float, float, float]) -> float:
    """Several slow waves on top of each other, 0 to 1. Each one: share, waves in the home, seconds (negative runs the other way), shift."""
    return 0.5 + 0.5 * sum(share * sin(2 * pi * (z.route * waves - t / seconds + shift)) for share, waves, seconds, shift in layers)


# the modes -------------------------------------------------------------------
# green at half the power of red, as in the classic holiday palettes: any brighter and it washes out to mint and drowns the red next to it
_RED, _GREEN = (1.0, 0.0, 0.0), (0.26, 0.82, 0.0)


def christmas(t: float, z: Zone) -> RGB:
    """Bands of red and green light drift through the home from the window to the door. A lamp swells, glows, sinks until it is almost dark
    and swells again in the other color, always the next lamp a little later."""
    place = z.home + (0.2 * (z.run - 0.5) if z.alone else 0.07 * (z.run - 0.5) if z.tall else z.along - z.home)
    x = t / 8.5 - 2.1 * place
    k = floor(x)
    swelling = ease(1.35 * sin(pi * (x - k)) ** 2)
    glow = 0.5 + 0.5 * sin(2 * pi * (t / 5.2 - 1.5 * place))
    ember = 0.04 + 0.13 * ease(min(x - k, k + 1 - x) / 0.08)  # what is left when it is darkest; it goes out for the moment in which the color changes
    return dim((_RED, _GREEN)[k % 2], ember + (0.68 + 0.15 * glow) * swelling)


_FIRE = rgb("ffb000", "ff8800", "ff5a00", "ff2800", "e01000")


def fireside(t: float, z: Zone) -> RGB:
    """One hearth for the whole home: it breathes, flames lick up the tall lamps, and the others flicker with them."""
    breath = sway(t, z, (0.7, 0.8, 6.5, 0), (0.3, 1.6, 4, 0.3))
    place = 0.0 if z.tall else 9 * z.along  # neighbors in a lamp that lies flat flicker a little differently
    fast = 1.0 if z.tall or z.gap < 1 else 0.6  # a single bulb cannot follow every flicker
    lick = 0.65 * noise(t * 1.3 * fast, z.seed * 7 + 0.3 + place) + 0.35 * noise(t * 2.7 * fast, z.seed * 3 + 0.6 + place)
    fire = 0.42 * breath + 0.58 * lick
    if not z.tall:
        return full(ramp(_FIRE, 0.72 - 0.72 * fire), 0.36 + 0.64 * ease(1.2 * fire))
    heat = 1 - ease((z.up - 0.05 - 0.95 * fire) / 0.8 + 0.2)
    return full(ramp(_FIRE, 0.92 * z.up + 0.3 * (0.5 - fire)), (0.34 + 0.66 * heat) * (0.72 + 0.28 * ease(1.3 * fire)))


_SEA = rgb("0010ff", "0050ff", "0098ff", "00e0f0", "00ffc0")


def ocean(t: float, z: Zone) -> RGB:
    """Three swells of different length roll through the home. Where they meet, the deep blue rises to turquoise."""
    h = sway(t, z, (0.56, 1.5, 7.5, 0), (0.3, 2.6, 5.2, 0.2), (0.14, 1.1, -12, 0.5))
    return full(ramp(_SEA, 1.1 * h - 0.05), 0.26 + 0.74 * ease(1.15 * h))


_AURORA = rgb("00ff40", "00ffa0", "00b0ff", "4030ff", "9010ff", "4030ff", "00b0ff", "00ffa0")


def northern_lights(t: float, z: Zone) -> RGB:
    """A curtain of light hangs through the whole home. Its color drifts from green over blue to violet and back, and folds of light wander along it."""
    x = t / 36 - shade(z) * 0.8 + 0.06 * sin(t / 5 + z.route * 4)
    fold = ease(1.15 * sway(t, z, (0.62, 1.9, 8.5, 0), (0.38, 2.9, -6.6, 0.4)))
    return dim(ring(_AURORA, x), 0.3 + 0.7 * fold)


_NIGHT = rgb("1808ff", "5000ff", "8000ff", "5000ff", "1808ff", "0040ff")
_STAR, _TRAIL = rgb("eef2ff", "0080ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A calm night sky. Every five seconds a star comes in at the window, falls through each tall lamp in turn and leaves at the door."""
    sky = dim(ring(_NIGHT, t / 40 - shade(z) * 0.45), 0.36 + 0.22 * sway(t, z, (1, 1.6, 7, 0)))
    age = t % 5 - 0.4 - (0.6 if z.alone else 2.0 * z.along)
    if z.tall or z.gap < 1:  # down a tall lamp, along one that lies flat
        shine = tail(age - (0.55 * (1 - z.up) if z.tall else 0), 0.14 + 0.3 * z.gap, 0.5 + 0.5 * z.gap)
        return over(sky, full(mix(_TRAIL, _STAR, 1.7 * shine - 0.4), shine))
    shine = 0.9 * tail(age, 0.4, 1.1)
    return over(sky, full(_TRAIL, shine))


_DUSK = rgb("ffa800", "ff6c00", "ff2408", "ff0060", "c000f0", "ff0060", "ff2408", "ff6c00")


def sunset(t: float, z: Zone) -> RGB:
    """The evening sky passes through the home in a minute: gold, orange, red, rose, violet, and back."""
    return dim(ring(_DUSK, shade(z) * 0.5 - t / 60), swell(z, t, 8, 1.7, 0.42))


_ICE = rgb("0040ff", "0078ff", "00a0ff", "0078ff")
_SNOW = rgb("f2f6ff")[0]


def snowfall(t: float, z: Zone) -> RGB:
    """Soft white flakes float down the tall lamps, one after the other from lamp to lamp, over a drift of icy blue."""
    ice = dim(ring(_ICE, t / 24 - shade(z) * 0.7), swell(z, t, 8, 1.6, 0.28) * 0.8)
    x = t / 5 - (0 if z.alone else 1.2 * z.home)
    if not z.tall:
        flake = wave(x - 0.5 - 0.3 * (z.run - 0.5)) ** 2
        return full(mix(full(ice), _SNOW, 0.6 * flake), max(ice) + (1 - max(ice)) * flake)
    flake = hill(z.up - 1.5 + 2 * (x - floor(x)), max(0.24, 0.85 * z.gap))
    return mix(ice, _SNOW, 0.9 * ease(1.2 * flake - 0.08))


_DISCO = rgb("ff0010", "ff5000", "ffb000", "60ff00", "00ff60", "00b8ff", "2010ff", "9000ff", "ff0090")
BEAT = 0.6


def party(t: float, z: Zone) -> RGB:
    """One rainbow races through the home, and every lamp pulses on the same beat."""
    return dim(ring(_DISCO, shade(z) * 0.9 - t / 5), 0.58 + 0.42 * tail(t % BEAT, 0.12, 0.3))


_CLOUD = rgb("1020ff", "5000ff", "1020ff", "0048ff")
_BOLT, _AFTER = rgb("eaf0ff", "7800ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """Dark clouds roll through the home. Every eight seconds or so lightning flickers twice through all lamps and leaves a violet glow."""
    out = dim(ring(_CLOUD, t / 22 - shade(z) * 0.6), 0.24 + 0.4 * sway(t, z, (0.65, 1.6, 6.5, 0), (0.35, 2.6, -4.8, 0.3)))
    k, age = floor(t / 8), t % 8
    far = 0.2 if z.alone else abs(z.along - rand(k * 7.7 + 2))
    age -= 1.2 + 3 * rand(k + 0.3) + 0.15 * far + (0.1 * (1 - z.up) if z.tall else 0)
    if age < 0:
        return out
    near = 1 - 0.35 * far
    flash = min(1.0, tail(age, 0.06, 0.2) + 0.95 * tail(age - 0.45, 0.06, 0.7))
    return over(out, full(_BOLT, near * flash), full(_AFTER, 0.75 * near * tail(age - 0.45, 0.3, 2.0)))


_SHELL = rgb("ff0010", "ff6000", "ffb000", "00ff40", "00b8ff", "3010ff", "a000ff", "ff0090")
_FUSE, _DARK = rgb("ff9000", "1808ff")
SHELL = 4.6  # seconds from one rocket to the next


def _shell(age: float, k: int, z: Zone) -> RGB:
    """One rocket and its burst, age seconds after it was lit."""
    color = ring(_SHELL, k * 0.375 + 0.03 * age)  # every shell has its own color, and it turns a little as it fades
    if z.alone:
        far = 0.0
    elif k % 2:  # a spark runs along the lamps that lie flat and sets it off at their end
        far = abs(z.along - 0.86)
    else:  # sent up by the first tall lamp
        far = z.along
    if age < 1.3:
        if z.tall and far < 0.05:
            return full(_FUSE, 0.85 * spot(z, age / 1.1 - 0.1, 0.2))
        if k % 2 and not z.tall and z.gap < 1:
            return full(_FUSE, 0.9 * hill(z.along - 0.48 - 0.4 * age / 1.2, 0.06))
        return (0.0, 0.0, 0.0)
    return full(color, (1 - 0.3 * far) * tail(age - 1.3 - 0.9 * far - (0.35 * (1 - z.up) if z.tall else 0), 0.3, 1.9))


def fireworks(t: float, z: Zone) -> RGB:
    """Every few seconds a rocket climbs a tall lamp and bursts, and its color spreads through the home and fades."""
    k, age = floor(t / SHELL), t % SHELL
    return over(full(_DARK, 0.3), _shell(age, k, z), _shell(age + SHELL, k - 1, z))


_TUBE = rgb("ff0070", "c000ff", "4020ff", "00a0ff", "00f0ff", "00a0ff", "4020ff", "c000ff")


def neon(t: float, z: Zone) -> RGB:
    """One long neon tube through the home, from hot pink over violet and blue to cyan and back, with light racing along it."""
    return dim(ring(_TUBE, shade(z) * 0.75 - t / 17), swell(z, t, 5, 2.0, 0.42))


_WAX = rgb("a000ff", "ff0080", "ff0820", "ff4000", "ff8c00")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Slow, heavy blobs of light rise through violet oil and glow from red to orange, lamp after lamp."""
    h = ease(sway(t, z, (0.57, 1.9, 12, 0), (0.29, 2.9, 8.5, 0.35), (0.14, 1.0, -17, 0.6)))
    return full(ramp(_WAX, h), 0.5 + 0.5 * h)


MODES = {
    "Northern lights": northern_lights,
    "Fireside": fireside,
    "Ocean": ocean,
    "Christmas": christmas,
    "Shooting stars": shooting_stars,
    "Sunset": sunset,
    "Snowfall": snowfall,
    "Party": party,
    "Thunderstorm": thunderstorm,
    "Fireworks": fireworks,
    "Neon": neon,
    "Lava lamp": lava_lamp,
}
# only here may a bulb jump up in brightness; everywhere else it glides
SUDDEN = {"Thunderstorm", "Fireworks"}
# seconds in the mode between two looks at a bulb where the light has a beat, so that the bulb always catches the same moment of it
BEATS = {"Party": BEAT}
# faster than this, a mode would flash too often to be safe for everyone
FASTEST = {"Party": 1.6, "Thunderstorm": 1.8, "Fireworks": 2.0}


def look(mode: str, t: float, zone: Zone) -> RGB:
    """The color of one zone, 0 to 1."""
    r, g, b = pure(MODES[mode](t, zone))
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0))

"""What every zone shows at a moment in time.

A mode is a function of the clock and of where a zone stands, so all lamps stay
in step without talking to each other. It returns red, green and blue from 0 to
1 as the eye sees them; the engine turns that into what an LED needs.

How the modes are built, after stage shows and the classic LED animations:

    rhythm      one steady pulse for the whole home; every lamp pulses once in a bar, in the same shape,
                and only the order in which they take turns changes, every four bars
    one thing   something happens in every bar, and it is the same thing in all lamps
    no chance   nothing is random: what comes without a pattern looks like a fault
    no corners  light comes up in half a second or more and leaves slowly, and it never goes out
                but for the moment in which a color changes into its opposite
    in a row    the lamps have a number, and light needs the same time from each one to the next
    pure        two of the three LEDs at most; the third one only makes a color pale
    neighbors   colors that follow each other mix well; opposite ones, like red and
                green, trade places in the dark, never through yellow
    on the wall the zones of a lamp mix on the wall behind it, and that is what a room
                sees: a lamp shows a part of a wave, not a whole one, or the wall stands still
"""

from collections.abc import Callable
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
    alone: bool = False  # the lamp stands in a room of its own: it plays the same mode, but its own version of it
    seed: float = 0.0  # a different number for every lamp and column
    side: int = 0  # -1 and 1 for the two columns of a pair
    route: float = 0.0  # when something that walks through the home gets here: 0 first, 1 last
    home: float = 0.0  # where the middle of its lamp is along the open space
    run: float = 0.5  # where it is in its own lamp, the way things travel: 0 first, 1 last


# How much of a pattern one lamp shows. The zones of a lamp mix on the wall: with a whole wave inside a lamp, the wall would never change
TALL = 0.16  # how long the route through a tall lamp is
FLAT = 1.1  # how much more of the pattern a lamp that lies flat shows than its length would


def route(along: float, up: float, tall: bool, side: int) -> float:
    """The way through the home: up one lamp, on to the next, up the first bar of a pair and down the second."""
    if not tall:
        return along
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


def shade(z: Zone) -> float:
    """Where a zone is on the way of the colors. Light moves all through a lamp, but its colors stay close, or they would mix to white on the wall."""
    return z.home + 0.8 * (z.route - z.home)


# rhythm -----------------------------------------------------------------------
# Every mode has one steady pulse, and every lamp pulses once in a bar, always in the same shape. All that ever changes is who comes when: one after
# the other, in turns, from the middle outward, or all together. Each of these goes on for four bars, long enough to see it, and then the next one
# starts on the beat. Nothing is random and nothing happens in between; that is what tells a show from a flicker.
BARS = 4
STEP = 1 / 8  # from one lamp to the next, in bars: six lamps and a short rest make a bar


def rank(z: Zone) -> int:
    """The number of a lamp in the row, from one end of the home to the other."""
    return round(5 * z.home)


def inner(z: Zone) -> float:
    """How much later a zone comes than the middle of its lamp, in steps, so that light runs through a lamp on its way to the next."""
    return 0.0 if z.gap >= 1 else 0.9 * (z.run - 0.5)


def one_by_one(z: Zone) -> float:
    return STEP * (rank(z) + inner(z))


def and_back(z: Zone) -> float:
    return STEP * (5 - rank(z) - inner(z))


def outward(z: Zone) -> float:
    return STEP * 2 * abs(rank(z) + inner(z) - 2.5)


def in_turns(z: Zone) -> float:
    return 0.5 * (rank(z) % 2) + STEP * inner(z)


def together(z: Zone) -> float:
    return STEP * inner(z)


def shape(p: float, rise: float = 0.22) -> float:
    """The pulse: up in the first fifth of a bar, down in the rest of it, without a corner anywhere."""
    if p <= 0 or p >= 1.05:
        return 0.0
    return ease(p / rise) if p < rise else 0.5 + 0.5 * cos(pi * (p - rise) / (1.05 - rise))


def pulse(x: float, z: Zone, plan: tuple, rise: float = 0.22) -> tuple[float, int, float, float]:
    """Where a lamp is in its pulse at x, counted in bars, when the orders in the plan take turns.
    Returns how bright it is, the number of the pulse, how long ago it began and how long it is until the next one, in bars."""

    def start(k: int) -> float:
        return k + plan[k // BARS % len(plan)](z)

    k = floor(x) + 1
    while start(k) > x:
        k -= 1
    return max(shape(x - start(k), rise), shape(x - start(k - 1), rise)), k, x - start(k), start(k + 1) - x


# the modes -------------------------------------------------------------------
# green at half the power of red, as in the classic holiday palettes: any brighter and it washes out to mint and drowns the red next to it
_RED, _GREEN = (1.0, 0.0, 0.0), (0.26, 0.82, 0.0)
CAROL = 3.6  # seconds that a lamp keeps a color
_TRADE = 0.16  # how long after the lamps next to it every second lamp changes, in bars
_PUSH = 0.4  # how long a new color needs to push the old one out of a lamp with zones, in bars
LIT = {"Christmas": 0.4}  # modes in which no lamp ever goes out: how much of its light a bulb keeps while it changes its color


def blend(a: RGB, b: RGB, x: float) -> RGB:
    """From one color to another by the light the LEDs give, so that the sum is always the same and nothing gets darker on the way."""
    if x <= 0 or x >= 1:
        return a if x <= 0 else b

    def light(c: RGB) -> list[float]:
        top = max(c)
        return [(v / top) ** 2.2 * top**1.8 for v in c] if top > 0 else [0.0, 0.0, 0.0]

    now = [v + (w - v) * x for v, w in zip(light(a), light(b))]
    top = max(now)
    return full(tuple((v / top) ** (1 / 2.2) for v in now), top ** (1 / 1.8)) if top > 0 else (0.0, 0.0, 0.0)


def pushed(x: float, z: Zone, color: Callable[[int, float], RGB]) -> RGB:
    """One color pushes the other out of a lamp, in at one end and the next time in at the other. The edge between them slides through every zone and
    is never in a single one alone, so a lamp with few zones still looks like one light. color says what bar k shows this far along the lamp."""

    def way(k: int) -> float:
        return 0.5 if z.gap >= 1 else z.run if k % 2 == 0 else 1 - z.run

    def start(k: int) -> float:
        return k + _PUSH * (way(k) - 0.5)

    k = floor(x) + 1
    while start(k) > x:
        k -= 1
    now = color(k, way(k))
    if z.gap >= 1:  # a bulb cannot show two colors: it gets a little darker for the change
        return dim(now, 0.62 + 0.38 * ease(min(x - start(k), start(k + 1) - x) / 0.09))
    wide = _PUSH * max(1.9 * z.gap, 0.5)
    if (part := 0.5 + (x - start(k)) / wide) < 1:
        return blend(color(k - 1, way(k - 1)), now, ease(part))
    if (part := 0.5 - (start(k + 1) - x) / wide) > 0:
        return blend(now, color(k + 1, way(k + 1)), ease(part))
    return now


def christmas(t: float, z: Zone) -> RGB:
    """Like the lights on a tree: red, green, red, green along the home, and once in a bar all lamps trade colors. In between every lamp swells up and
    calms down again. In a lamp with zones red pushes green out at one end, and green pushes red out at the other."""
    x = t / CAROL - _TRADE * (rank(z) % 2) + rank(z)  # one bar later for every lamp, so neighbors have opposite colors
    return pushed(x, z, lambda k, way: dim((_RED, _GREEN)[k % 2], 0.76 + 0.24 * hill(way - 1.7 * (x - k) + 0.35, 0.55)))


_FIRE = rgb("ffb000", "ff8800", "ff5a00", "ff2800", "e01000")


def fireside(t: float, z: Zone) -> RGB:
    """One hearth for the whole home: it breathes slowly, from lamp to lamp, and the flames in the lamps with zones lick up with it."""
    breath = pulse(t / 4.8, z, (one_by_one, together, and_back, together), 0.4)[0]
    if z.gap >= 1:
        fire = 0.3 + 0.62 * breath + 0.08 * sin(2 * pi * t / 1.6 + rank(z))
        return full(ramp(_FIRE, 0.7 - 0.6 * fire), 0.4 + 0.6 * fire)
    lick = noise(t * 1.5, z.seed * 7 + (0.3 if z.tall else 5 * z.along))
    fire = 0.22 + 0.48 * breath + 0.3 * lick
    if not z.tall:
        return full(ramp(_FIRE, 0.7 - 0.6 * fire), 0.4 + 0.6 * fire)
    heat = 1 - ease((z.up - 0.05 - 0.95 * fire) / 0.8 + 0.2)
    return full(ramp(_FIRE, 0.92 * z.up + 0.3 * (0.5 - fire)), (0.34 + 0.66 * heat) * (0.6 + 0.4 * fire))


_SEA = rgb("0010ff", "0050ff", "0098ff", "00e0f0", "00ffc0")
_FOAM = rgb("b8ffff")[0]


def ocean(t: float, z: Zone) -> RGB:
    """Wave after wave rolls through the home, deep blue below and turquoise on top, always at the same pace; after four of them they roll back."""
    h = pulse(t / 5, z, (one_by_one, and_back), 0.3)[0]
    sea = full(ramp(_SEA, 0.04 + 0.9 * h), 0.32 + 0.68 * h)
    return mix(sea, full(_FOAM, max(sea)), 0.35 * ease((h - 0.8) / 0.2))


_AURORA = rgb("00ff40", "00ffa0", "00b0ff", "4030ff", "9010ff", "4030ff", "00b0ff", "00ffa0")


def northern_lights(t: float, z: Zone) -> RGB:
    """A curtain of light through the whole home. Its color drifts from green over blue to violet and back, and folds of light run along it."""
    light = pulse(t / 6, z, (one_by_one, outward, and_back, outward), 0.35)[0]
    return dim(ring(_AURORA, t / 48 - 0.6 * shade(z)), 0.36 + 0.64 * light)


_NIGHT = rgb("1808ff", "5000ff", "8000ff", "5000ff", "1808ff", "0040ff")
_STAR, _TRAIL = rgb("eef2ff", "0080ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A calm night sky. Once in a bar a star falls through the home, lamp after lamp, four times from the window and four times from the door."""
    bar = 5.2
    k, age = floor(t / bar), t % bar
    way = one_by_one if k // BARS % 2 == 0 else and_back
    age -= 0.4 + 0.5 * bar * way(z)
    sky = dim(ring(_NIGHT, t / 42 - shade(z) * 0.45), 0.42)
    if z.gap >= 1:
        return over(sky, full(_TRAIL, 0.95 * tail(age, 0.4, 1.1)))
    shine = tail(age - (0.35 * (1 - z.up) if z.tall else 0), 0.24, 0.55)
    return over(sky, full(mix(_TRAIL, _STAR, 1.7 * shine - 0.6), shine))


_EVE = rgb("ffa800", "ff6c00", "ff2c00", "ff0040", "e000a0", "9000ff", "5000ff")
_GOLD = rgb("ffa800")[0]


def sunset(t: float, z: Zone) -> RGB:
    """An evening in a minute: gold, orange, red, rose, violet, and back again, always a little later in the next lamp, while slow light runs through."""
    evening = 0.5 - 0.5 * cos(2 * pi * (t / 64 - 0.1 * shade(z)))
    light = pulse(t / 6.4, z, (one_by_one, together, and_back, together), 0.35)[0]
    return full(ramp(_EVE, evening), 0.46 + 0.54 * light)


_ICE = rgb("0040ff", "0078ff", "00a0ff", "0078ff")
_SNOW, _DRIFT = rgb("f2f6ff", "58b0ff")


def snowfall(t: float, z: Zone) -> RGB:
    """Snow falls from lamp to lamp over icy blue: once in a bar a white flake floats down the tall lamps, and the others light up as it passes."""
    ice = dim(ring(_ICE, t / 36 - shade(z) * 0.6), 0.5)
    light, _, since, _ = pulse(t / 4.8, z, (one_by_one, and_back), 0.3)
    if not z.tall:
        return full(mix(full(ice), _SNOW, 0.6 * light), 0.5 + 0.5 * light)
    flake = hill(z.up - 1.25 + 2.1 * since, max(0.24, 0.85 * z.gap))
    return mix(ice, _SNOW, 0.85 * ease(1.2 * flake - 0.08))


_DISCO = rgb("ff0010", "ff5000", "ffb000", "60ff00", "00ff60", "00b8ff", "2010ff", "9000ff", "ff0090")
BEAT = 0.6


def party(t: float, z: Zone) -> RGB:
    """All on one beat, four beats to a bar, a new color in every bar: the whole home hits every beat; two halves of it take turns; light runs
    through it, a lamp on every half beat; and a rainbow flows through while everything pulses."""
    bar = 4 * BEAT
    k, part = floor(t / bar), floor(t / bar) // BARS % 4
    beat = floor(t / BEAT)
    hit = tail(t % BEAT, 0.12, 0.3)
    color = ring(_DISCO, k * 2 / 9 + 0.05)
    if part == 0:
        return dim(color, 0.4 + 0.6 * hit)
    if part == 1:
        return dim(color, 0.3 + 0.7 * (hit if (beat + rank(z)) % 2 == 0 else tail(t % BEAT + BEAT, 0.12, 0.3)))
    if part == 2:
        light, k, _, _ = pulse(t / bar, z, (one_by_one,), 0.12)
        return dim(ring(_DISCO, k * 2 / 9 + 0.05), 0.3 + 0.7 * light)
    return dim(ring(_DISCO, shade(z) * 0.9 - t / (2 * bar)), 0.55 + 0.45 * hit)


_CLOUD = rgb("1020ff", "5000ff", "1020ff", "0048ff")
_BOLT, _AFTER = rgb("eaf0ff", "7800ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """Dark clouds roll through the home, one in every bar. At the start of every second bar lightning flickers twice, from one end of the home to
    the other, and leaves a violet glow that fades slowly."""
    bar = 4.4
    cloud = pulse(t / bar, z, (one_by_one,), 0.4)[0]
    out = dim(ring(_CLOUD, t / 35 - shade(z) * 0.6), 0.28 + 0.36 * cloud)
    k, age = floor(t / bar / 2), t % (2 * bar)
    far = z.along if k % 2 == 0 else 1 - z.along
    age -= 0.2 + 0.3 * far + (0.1 * (1 - z.up) if z.tall else 0)
    if age < 0:
        return out
    near = 1 - 0.3 * far
    flash = min(1.0, tail(age, 0.06, 0.2) + 0.95 * tail(age - 0.45, 0.06, 0.7))
    return over(out, full(_BOLT, near * flash), full(_AFTER, 0.8 * near * tail(age - 0.45, 0.3, 1.8)))


_SHELL = rgb("ff0010", "ff6000", "ffb000", "00ff40", "00b8ff", "3010ff", "a000ff", "ff0090")
_FUSE, _DARK = rgb("ff9000", "1808ff")
SHELL = 4.6  # seconds from one rocket to the next


def _shell(age: float, k: int, z: Zone) -> RGB:
    """One rocket and its burst, age seconds after it was lit."""
    color = ring(_SHELL, k * 0.375 + 0.03 * age)  # every shell has its own color, and it turns a little as it fades
    if k % 2:  # a spark runs along the lamps that lie flat and sets it off at their end
        far = abs(z.along - 0.86)
    else:  # sent up by the first tall lamp
        far = z.along
    if age < 1.3:
        if z.tall and far < 0.05:
            return full(_FUSE, 0.85 * spot(z, age / 1.1 - 0.1, 0.2))
        if k % 2 and not z.tall and z.gap < 1:
            return full(_FUSE, 0.9 * hill(z.along - 0.48 - 0.4 * age / 1.2, 0.06))
        return (0.0, 0.0, 0.0)
    return full(color, (1 - 0.25 * far) * tail(age - 1.3 - 0.9 * far - (0.35 * (1 - z.up) if z.tall else 0), 0.3, 1.9))


def fireworks(t: float, z: Zone) -> RGB:
    """Once in a bar a rocket climbs and bursts, and its color spreads through the home, lamp after lamp, and fades."""
    k, age = floor(t / SHELL), t % SHELL
    return over(full(_DARK, 0.36), _shell(age, k, z), _shell(age + SHELL, k - 1, z))


_TUBE = rgb("ff0070", "c000ff", "4020ff", "00a0ff", "00f0ff", "00a0ff", "4020ff", "c000ff")


def neon(t: float, z: Zone) -> RGB:
    """One long neon tube through the home, from hot pink over violet and blue to cyan and back, and pulses run along it: there, in turns, back,
    and from the middle to both ends."""
    light = pulse(t / 2.8, z, (one_by_one, in_turns, and_back, outward), 0.24)[0]
    return dim(ring(_TUBE, t / 22.4 - 0.55 * shade(z)), 0.36 + 0.64 * light)


_WAX = rgb("a000ff", "ff0080", "ff0820", "ff4000", "ff8c00")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Slow, heavy blobs of light rise through violet oil and glow from red to orange, lamp after lamp, and back."""
    h = pulse(t / 9, z, (one_by_one, and_back), 0.45)[0]
    return full(ramp(_WAX, 0.04 + 0.92 * h), 0.42 + 0.58 * h)


# a tall lamp in a room of its own ---------------------------------------------
# It plays the same mode on the same beat as the home, but its own part, made for one column of light: one thing in every bar that climbs, falls,
# fills or bursts. The light has to come and go as a whole too: that is what the walls of the room show.
def comet(z: Zone, head: float, length: float, down: bool = False) -> float:
    """Something bright that flies through the lamp and draws a tail. Its head is this far on its way: 0 where it comes in, 1 at the other end."""
    behind = head - (1 - z.up if down else z.up)
    return hill(behind, max(0.18, 1.1 * z.gap)) if behind < 0 else exp(-behind / length)


def filled(z: Zone, level: float, down: bool = False) -> float:
    """1 below the level, 0 above it, with a soft edge. 0 is empty and 1 is full, from the bottom, or from the top."""
    soft = max(0.35, 2 * z.gap)
    return ease((level * (1 + soft) - (1 - z.up if down else z.up)) / soft)


def column(x: float, z: Zone) -> tuple[float, int]:
    """What a single tall lamp does at x, counted in bars: it fills up and empties again; light flies up and down; it opens from the middle; and
    light climbs up it. Each of them for four bars, one of it in every bar. Returns how bright it is here, and the number of the bar."""
    k = floor(x)
    p, part = x - k, k // BARS % 4
    if part == 0:
        return filled(z, ease(p / 0.45)) * (1 - filled(z, ease((p - 0.5) / 0.45))), k
    if part == 1:
        return comet(z, 2.5 * p - 0.3, 0.5, down=k % 2 == 1) * ease((1 - p) / 0.15), k
    if part == 2:
        return shape(p - 0.1 * abs(2 * z.up - 1), 0.24) * ease((1 - p) / 0.15), k
    return filled(z, ease(p / 0.4)) * ease((1 - p) / 0.55), k


def solo_christmas(t: float, z: Zone) -> RGB:
    """Red in one bar, green in the next, each pushing the other out of the lamp. On top of that it gets brighter from the floor up like a tree and calms
    down again, light flies up and down it, and opens from its middle."""
    light = 0.62 + 0.38 * column(t / CAROL, z)[0]
    return pushed(t / CAROL, z, lambda k, way: dim((_RED, _GREEN)[k % 2], light))


def solo_fireside(t: float, z: Zone) -> RGB:
    """A real fire: heat rises from the logs and cools on its way up, and it blazes up and sinks with the breath of the home."""
    breath = shape(t / 4.8 % 1, 0.4)
    top = 0.42 + 0.42 * breath + 0.22 * (noise(t * 1.6, 0.3) - 0.5)
    rising = noise(z.up * 2.6 - t * 1.9, 0.3)
    light = ease((top - z.up) / 0.7 + 0.5) * (0.7 + 0.3 * rising)
    return full(ramp(_FIRE, 0.14 + 0.86 * z.up * (1 - 0.35 * breath)), 0.16 + 0.84 * light)


def solo_ocean(t: float, z: Zone) -> RGB:
    """Surf: once in a bar a wave washes up the lamp with foam on its edge and drains back slowly. The fourth goes over the top."""
    k, p = floor(t / 5), t / 5 % 1
    reach = (0.62, 0.8, 0.62, 1.15)[k % BARS]
    level = 0.12 + (reach - 0.12) * ease(p / 0.34) * (1 - ease((p - 0.4) / 0.6))
    water = ease((level - z.up) / 0.4 + 0.5)
    foam = hill(z.up - min(level, 1.0), 0.2) * ease(p / 0.2) * (1 - ease((p - 0.3) / 0.35))
    sea = full(ramp(_SEA, 0.1 + 0.62 * water), 0.32 + 0.6 * water)
    return mix(sea, full(_FOAM, max(max(sea), foam)), 0.7 * foam)


def solo_northern_lights(t: float, z: Zone) -> RGB:
    """One curtain: it grows and sinks with the pulse of the home, and once in a bar a ray shoots up it."""
    p = t / 6 % 1
    top = 0.45 + 0.6 * shape(p, 0.35)
    curtain = ease((top - z.up) / 0.8 + 0.5)
    ray = comet(z, 2.4 * p - 0.3, 0.55) * ease((1 - p) / 0.2)
    return dim(ring(_AURORA, t / 48 + 0.12 * z.up), min(1.0, 0.24 + 0.46 * curtain + 0.6 * ray))


def solo_shooting_stars(t: float, z: Zone) -> RGB:
    """Twice in a bar a star falls through the lamp, over a calm sky."""
    age = t % 2.6
    sky = dim(ring(_NIGHT, t / 42 + 0.1 * z.up), 0.42)
    shine = comet(z, 1.5 * age - 0.3, 0.42, down=True) * ease((2.6 - age) / 0.5)
    return over(sky, full(mix(_TRAIL, _STAR, 1.7 * shine - 0.6), shine))


def solo_sunset(t: float, z: Zone) -> RGB:
    """The sun sinks through the lamp and rises again, once in a minute with the evening of the home, and the sky turns with it."""
    evening = 0.5 - 0.5 * cos(2 * pi * t / 64)
    sun = 1.05 - 1.35 * evening
    light = shape((t / 6.4 - 0.12 * z.up) % 1, 0.35)
    sky = full(ramp(_EVE, min(1.0, evening + 0.12 * z.up)), 0.46 + 0.4 * light)
    return mix(sky, full(_GOLD, 0.75 + 0.25 * light), spot(z, sun, 0.24))


def solo_snowfall(t: float, z: Zone) -> RGB:
    """A flake falls in every half bar, one like the other, and the snow piles up from the floor. After eight bars it melts, and it starts again."""
    x = t / 4.8 % (2 * BARS)
    pile = filled(z, 0.62 * ease(x / 6.6)) * (1 - ease((x - 7) / 0.9))
    ice = mix(dim(ring(_ICE, t / 36 + 0.12 * z.up), 0.46), _DRIFT, 0.8 * pile)
    flake = spot(z, 1.25 - 1.5 * (t / 2.4 % 1), 0.18) * (1 - pile)
    return mix(ice, _SNOW, 0.92 * flake)


def solo_party(t: float, z: Zone) -> RGB:
    """On the beat of the home, a new color in every bar: a level meter that jumps; a ball of light that flies up on one beat and down on the
    next; bursts from the middle; and a rainbow that climbs up the lamp."""
    bar = 4 * BEAT
    beat, now, k = floor(t / BEAT), t % BEAT, floor(t / bar)
    part, color = k // BARS % 4, ring(_DISCO, k * 2 / 9 + 0.05)
    if part == 0:
        high = [(1.0, 0.55, 0.8, 0.55)[b % 4] * tail(t - b * BEAT, 0.12, 0.42) for b in (beat, beat - 1)]
        return dim(ring(_DISCO, k * 2 / 9 + 0.05 + 0.12 * z.up), 0.26 + 0.74 * filled(z, max(high)))
    if part == 1:
        light = [tail(t - b * BEAT - (1 - z.up if b % 2 else z.up) * BEAT + 0.08, 0.1, 0.26) for b in (beat, beat - 1)]
        return dim(color, 0.26 + 0.74 * max(light))
    if part == 2:
        light = [tail(t - b * BEAT - 0.16 * abs(2 * z.up - 1), 0.12, 0.28) for b in (beat, beat - 1)]
        return dim(color, 0.26 + 0.74 * max(light))
    return dim(ring(_DISCO, 0.3 * z.up - t / (2 * bar)), 0.5 + 0.5 * tail(now, 0.12, 0.3))


def solo_thunderstorm(t: float, z: Zone) -> RGB:
    """Rain runs down the lamp, drop after drop. At the start of every second bar lightning strikes from the ceiling and leaves a violet glow."""
    bar = 4.4
    sky = dim(ring(_CLOUD, t / 35 + 0.1 * z.up), 0.32)
    drop = t % (bar / 4)
    rain = full(_CLOUD[3], 0.62 * comet(z, 1.9 * drop - 0.3, 0.26, down=True) * ease((bar / 4 - drop) / 0.2))
    age = t % (2 * bar) - 0.2 - 0.14 * (1 - z.up)
    flash = max(tail(age, 0.05, 0.16), 0.95 * tail(age - 0.45, 0.05, 0.6))
    return over(sky, rain, full(_BOLT, flash), full(_AFTER, 0.8 * tail(age - 0.45, 0.3, 1.6)))


def solo_fireworks(t: float, z: Zone) -> RGB:
    """Once in a bar a rocket climbs, slows down and bursts; the ball of sparks opens up, sinks and fades."""
    out = [full(_DARK, 0.36)]
    for k in (floor(t / SHELL), floor(t / SHELL) - 1):
        age = t - k * SHELL
        if age < 1.4:
            out.append(full(_FUSE, 0.85 * comet(z, 0.95 * (1 - (1 - min(1.0, age / 1.25)) ** 2) - 0.15, 0.26) * ease((1.4 - age) / 0.25)))
        burst = age - 1.2
        if burst > 0:
            size = ease((1.2 * (1 - exp(-burst / 0.35)) - abs(z.up - 0.72 + 0.05 * burst * burst)) / 0.35 + 0.5)
            out.append(full(ring(_SHELL, k * 0.375 + 0.125 + 0.03 * burst), size * tail(burst, 0.16, 1.4)))
    return over(*out)


def solo_neon(t: float, z: Zone) -> RGB:
    """A neon sign on the pulse of the home: it fills up and empties, light flies up and down it, opens from its middle, and climbs."""
    return dim(ring(_TUBE, t / 22.4 + 0.1 * z.up), 0.34 + 0.66 * column(t / 2.8, z)[0])


def solo_lava_lamp(t: float, z: Zone) -> RGB:
    """A real lava lamp: two big blobs rise from the hot pool at the floor and sink back, one up while the other is down."""
    x = t / 18
    wax = 0.5 * hill(z.up, 0.24)
    for start in (0.0, 0.5):
        wax += spot(z, 0.5 - 0.6 * cos(2 * pi * (x + start)), 0.24) ** 1.5
    heat = min(1.0, wax)
    return full(ramp(_WAX, heat * (1 - 0.25 * z.up)), 0.34 + 0.66 * heat)


_RAINBOW = rgb("ff0000", "ff4800", "ffa000", "c8ff00", "30ff00", "00ff50", "00ffc8", "00a0ff", "1020ff", "6000ff", "c000ff", "ff0080")


def rainbow(t: float, z: Zone) -> RGB:
    """Once through all colors in 40 seconds, evenly and always bright. Not a scene for the home, but something for one light."""
    return ring(_RAINBOW, t / 40 - 0.2 * (z.run - 0.5) * (z.gap < 1))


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
    "Rainbow": rainbow,
}
SOLO = {
    "Northern lights": solo_northern_lights,
    "Fireside": solo_fireside,
    "Ocean": solo_ocean,
    "Christmas": solo_christmas,
    "Shooting stars": solo_shooting_stars,
    "Sunset": solo_sunset,
    "Snowfall": solo_snowfall,
    "Party": solo_party,
    "Thunderstorm": solo_thunderstorm,
    "Fireworks": solo_fireworks,
    "Neon": solo_neon,
    "Lava lamp": solo_lava_lamp,
    "Rainbow": rainbow,
}
# only here may a bulb jump up in brightness; everywhere else it glides
SUDDEN = {"Thunderstorm", "Fireworks"}
# in these the brightness never changes, so a bulb keeps the one it was given and only its color moves
EVEN = {"Rainbow"}
# seconds in the mode between two looks at a bulb where the light has a beat, so that the bulb always catches the same moment of it
BEATS = {"Party": BEAT}
# faster than this, a mode would flash too often to be safe for everyone
FASTEST = {"Party": 1.6, "Thunderstorm": 1.8, "Fireworks": 2.0}


def look(mode: str, t: float, zone: Zone) -> RGB:
    """The color of one zone, 0 to 1."""
    r, g, b = pure((SOLO if zone.alone and zone.tall else MODES)[mode](t, zone))
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0))

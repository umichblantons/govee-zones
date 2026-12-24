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
    acts        a mode is not one pattern for ever but a few movements that take turns: drifting,
                a relay from lamp to lamp, sparkling, everyone together (as light shows are built)
    bloom       light comes quickly and leaves slowly, like anything that is lit or struck;
                the same speed both ways looks like a machine
    contrast    lamps rest low, so that the one whose turn it is stands out
    pendulums   lights that swing together drift apart into waves and find each other again
    build-up    faster and faster, or brighter and brighter, and then it bursts: what comes
                before a big moment makes it big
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


def swell(z: Zone, t: float, seconds: float, waves: float, depth: float) -> float:
    """Light that rolls through the home: a number of waves from one end to the other, each taking so many seconds to pass."""
    return 1 - depth * (1 - wave(z.route * waves - t / seconds))


def shade(z: Zone) -> float:
    """Where a zone is on the way of the colors. Light moves all through a lamp, but its colors stay close, or they would mix to white on the wall."""
    return z.home + 0.8 * (z.route - z.home)


def sway(t: float, z: Zone, *layers: tuple[float, float, float, float]) -> float:
    """Several slow waves on top of each other, 0 to 1. Each one: share, waves in the home, seconds (negative runs the other way), shift."""
    return 0.5 + 0.5 * sum(share * sin(2 * pi * (z.route * waves - t / seconds + shift)) for share, waves, seconds, shift in layers)


def warp(t: float) -> float:
    """A clock that runs a little faster and slower, never the same way twice, so that nothing looks like a loop."""
    return t + 2.0 * sin(t / 13) + 1.2 * sin(t / 7.7 + 1)


def spot_in_line(z: Zone) -> float:
    """Where a zone is on the way of something that runs through the home: 0 first, 1 last."""
    return 0.94 * z.along + (0.06 * z.run if z.tall else 0.0)


def visit(t: float, z: Zone, every: float, cross: float, rise: float, fall: float) -> tuple[float, int, float]:
    """A light that runs through the home every so many seconds and takes cross seconds for it. It blooms in a lamp and fades slowly.
    Returns how bright it is here, the number of the visit, and for how long it has been."""
    t -= cross * spot_in_line(z)
    k, age = floor(t / every), t % every
    return max(tail(age, rise, fall), tail(age + every, rise, fall)), k, age


def swing(t: float, place: float, seconds: float, waves: float, together: float) -> float:
    """A row of pendulums, 0 to 1. They start side by side, drift apart until so many waves run through the row, and meet again after so many seconds."""
    return wave(t / seconds - place * waves * (0.5 - 0.5 * cos(2 * pi * t / together)))


def rounds(age: float, lengths: tuple[float, ...], place: float, share: float) -> tuple[int, float, float]:
    """Something that goes round again and again, each time in its own number of seconds, and needs a share of them to get through.
    Returns which round has reached this place, how long ago, and how long it is until the next one."""
    start, last = 0.0, (-1, age, -age + share * lengths[0] * place)
    for i, length in enumerate(lengths):
        since = age - start - share * length * place
        start += length
        after = lengths[i + 1] if i + 1 < len(lengths) else length
        if since >= 0:
            last = (i, since, start + share * after * place - age)
    return last


def twinkle(t: float, z: Zone, seconds: float, share: float = 0.7) -> float:
    """Every zone sparkles in its own time, 0 to 1: up in a quarter of the time, down in the rest."""
    n = 31.7 * z.seed + 7.3 * z.run + 53.1 * z.home
    if z.gap >= 1:
        seconds *= 1.4  # a single bulb cannot sparkle as fast as a zone
    x = t / (seconds * (0.8 + 0.5 * rand(n))) + rand(n + 0.37)
    k = floor(x)
    x -= k
    if rand(n + 1.9 * k) > share:
        return 0.0
    return ease(x / 0.25) if x < 0.25 else (1 - (x - 0.25) / 0.75) ** 2


def act(t: float, *seconds: float, late: float = 0.0) -> tuple[int, float, float]:
    """Movements that take turns. Returns which one is on, for how long it has been, and how much of it shows: it sinks before the next one rises.
    A lamp may change over late seconds after the first one, so that the change runs through the home and it is never dark everywhere."""
    t = (t - late) % sum(seconds)
    for i, length in enumerate(seconds):
        if t < length:
            break
        t -= length
    return i, t + late, ease(t / 1.0) * ease((seconds[i] - t) / 1.2)


# the modes -------------------------------------------------------------------
# green at half the power of red, as in the classic holiday palettes: any brighter and it washes out to mint and drowns the red next to it
_RED, _GREEN = (1.0, 0.0, 0.0), (0.26, 0.82, 0.0)
_FASTER = (3.6, 3.1, 2.6, 2.2)  # how long the rounds of the bell take


def christmas(t: float, z: Zone) -> RGB:
    """Five movements take turns: bands of red and green drift through the home; a bell runs from lamp to lamp, faster every time, until the whole
    home bursts into light; every lamp twinkles in the other color than its neighbors; they swing like ornaments, together, apart and together
    again; and one color after the other rolls through the home."""
    home = z.home + 0.07 * (z.run - 0.5) if z.tall else z.along
    here = spot_in_line(z)
    part, age, shows = act(t, 16, 16, 14, 15, 12.8, late=2.2 * z.home)
    lit = 0.0
    if part == 0:
        x = t / 6.4 - 2.1 * home
        k = floor(x)
        gap = min(x - k, k + 1 - x)
        glow = 0.5 + 0.5 * sin(2 * pi * (t / 3.7 - 1.5 * home))
        lit = 0.04 + 0.14 * ease(gap / 0.08) + (0.64 + 0.22 * glow) * ease(1.7 * sin(pi * (x - k)) ** 2)
    elif part == 1:
        k, rung, wait = rounds(age, _FASTER, here, 0.62)
        length = _FASTER[max(k, 0)]
        burst = age - sum(_FASTER) - 0.6 * abs(2 * here - 1)  # from the middle of the home to both ends
        if burst > 0:
            k = len(_FASTER)
            lit = max(tail(burst, 0.35, 1.8), 0.6 if burst > 0.35 else 0)
        elif k >= 0:  # the lamp glows on and goes out just before the next bell
            lit = max(tail(rung, 0.16 * length, 0.3 * length), 0.54 if rung > 0.16 * length else 0) * ease(min(wait / 0.27 / length, -burst / 0.7))
    elif part == 2:
        age -= 5 + 6.2 * z.home
        k = round(5 * z.home) + (age > 0)  # halfway they trade places, one after the other
        lit = (0.56 + 0.44 * twinkle(t, z, 2.1, 0.9)) * ease(abs(age) / 1.1)
    elif part == 3:
        k = round(5 * z.home) + 1
        lit = 0.5 + 0.5 * ease(swing(age - 1, home, 3.1, 1.7, 15))
    else:
        beat = age - 2.2 * home
        k, beat = floor(beat / 3.2), beat % 3.2
        lit = tail(beat, 0.8, 2.6) * ease((3.2 - beat) / 1.1)
    return dim((_RED, _GREEN)[k % 2], max(0.04, lit * shows))


_FIRE = rgb("ffb000", "ff8800", "ff5a00", "ff2800", "e01000")


def fireside(t: float, z: Zone) -> RGB:
    """One hearth for the whole home: it breathes, flames lick up the tall lamps, logs crack somewhere and flare up, and every now and then
    a gust runs through: the flames duck down to the embers and blaze up behind it, lamp after lamp."""
    gust = t % 13 - 2.2 * z.along
    t = warp(t)
    breath = sway(t, z, (0.7, 0.8, 6.5, 0), (0.3, 1.6, 4, 0.3))
    place = 0.0 if z.tall else 9 * z.along  # neighbors in a lamp that lies flat flicker a little differently
    fast = 1.0 if z.tall or z.gap < 1 else 0.6  # a single bulb cannot follow every flicker
    lick = 0.6 * noise(t * 1.4 * fast, z.seed * 7 + 0.3 + place) + 0.4 * noise(t * 2.9 * fast, z.seed * 3 + 0.6 + place)
    k, age = floor(t / 3.1), t % 3.1
    crack = tail(age - 1.4 * rand(k) - (0.35 * z.up if z.tall else 0), 0.18, 0.75) * hill(z.home - rand(k + 0.5), 0.45)
    fire = (0.38 * breath + 0.52 * lick + 0.5 * crack) * (1 - 0.8 * tail(gust, 0.5, 0.4)) + 0.8 * tail(gust - 0.95, 0.45, 1.7)
    fire = min(1.0, fire)
    if not z.tall:
        return full(ramp(_FIRE, 0.74 - 0.74 * fire), 0.3 + 0.7 * ease(1.25 * fire))
    heat = 1 - ease((z.up - 0.05 - 0.95 * fire) / 0.8 + 0.2)
    return full(ramp(_FIRE, 0.92 * z.up + 0.3 * (0.5 - fire)), (0.3 + 0.7 * heat) * (0.68 + 0.32 * ease(1.3 * fire)))


_SEA = rgb("0010ff", "0050ff", "0098ff", "00e0f0", "00ffc0")
_FOAM = rgb("b8ffff")[0]


def ocean(t: float, z: Zone) -> RGB:
    """Swells of different length roll through the home at a pace that keeps changing. Every nine seconds a big one breaks: it rushes from one
    end to the other with foam on its crest, the water behind it sparkles, and then it runs back, slow and blue."""
    t = warp(t)
    h = sway(t, z, (0.56, 1.5, 7, 0), (0.3, 2.6, 4.8, 0.2), (0.14, 1.1, -11, 0.5))
    wave_, _, age = visit(t, z, 9, 2.6, 0.5, 1.4)
    back = 0.72 * tail(age - 6.2 + 2 * 2.6 * spot_in_line(z), 0.9, 1.2)  # it turns at the end, so the last lamp sees it first
    top = max(0.8 * h, wave_, back)
    sea = full(ramp(_SEA, 1.05 * top - 0.05), 0.24 + 0.76 * ease(1.15 * top))
    spark = 0.95 * twinkle(t, z, 1.7, 0.8) * tail(age - 0.9, 0.9, 1.6)
    sea = mix(sea, full(_FOAM, max(sea)), 0.45 * ease((wave_ - 0.72) / 0.28))
    return over(sea, full(_SEA[4], spark))


_AURORA = rgb("00ff40", "00ffa0", "00b0ff", "4030ff", "9010ff", "4030ff", "00b0ff", "00ffa0")


def northern_lights(t: float, z: Zone) -> RGB:
    """A curtain of light hangs through the whole home. Its folds move as one, come apart into waves that run back and forth, and find each other
    again. Its color drifts from green over blue to violet, and every fifteen seconds it flares up in the middle of the home and spreads to both ends."""
    t = warp(t)
    age = t % 15 - 1 - 1.5 * abs(2 * z.along - 1) - (0.5 * z.run if z.tall else 0)
    flare = tail(age, 0.6, 2.3)
    x = t / 34 - shade(z) * 0.8 + 0.06 * sin(t / 5 + z.route * 4) + 0.1 * flare
    fold = 0.75 * swing(t, z.route, 5.4, 1.7, 43) + 0.25 * sway(t, z, (1, 2.9, -6, 0.4))
    return dim(ring(_AURORA, x), min(1.0, 0.22 + 0.58 * ease(1.1 * fold) + 0.66 * flare))


_NIGHT = rgb("1808ff", "5000ff", "8000ff", "5000ff", "1808ff", "0040ff")
_STAR, _TRAIL = rgb("eef2ff", "0080ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A night sky full of small stars that twinkle. Every five seconds a big one falls through the home, one from the window, the next one from
    the door. Then a shower of them comes down all over the home, and last a fireball that lights up the whole sky in turquoise."""
    sky = dim(ring(_NIGHT, t / 34 - shade(z) * 0.45), 0.3 + 0.18 * sway(t, z, (1, 1.6, 7, 0)))
    small = full(_TRAIL, 0.66 * twinkle(t, z, 2.6, 0.5))
    layers = [sky, small]
    now = t % 40
    n = min(floor(now / 5), 4)
    falls = [(now - 5 * k - 0.3 - 2.0 * (1 - z.along if k % 2 else z.along), 1.0) for k in (n, n - 1) if k >= 0]
    for i in range(6):  # the shower: every lamp on its own
        falls.append((now - 25 - 1.7 * i - 1.2 * rand(z.home * 9.1 + i + floor(t / 40)), 0.9))
    ball = now - 36 - 1.4 * z.along
    falls.append((ball, 1.0))
    for age, light in falls:
        if not 0 < age < 6:
            continue
        if z.tall or z.gap < 1:  # down a tall lamp, along one that lies flat
            shine = light * tail(age - (0.55 * (1 - z.up) if z.tall else 0), 0.14 + 0.3 * z.gap, 0.5 + 0.5 * z.gap)
            layers.append(full(mix(_TRAIL, _STAR, 1.7 * shine - 0.6), shine))
        else:
            layers.append(full(_TRAIL, 0.95 * light * tail(age, 0.35, 1.1)))
    if ball > 0:
        layers.append(full(_SEA[4], 0.85 * tail(ball - 0.3, 0.5, 1.3) * ease((40 - now) / 0.6)))
    return over(*layers)


_EVE = rgb("ffa800", "ff6c00", "ff2c00", "ff0040", "e000a0", "9000ff", "5000ff")
_GOLD = rgb("ffa800")[0]
_EVENING = rgb("8000f0", "e00090", "ff0030", "ff3800", "ff7800")


def sunset(t: float, z: Zone) -> RGB:
    """An evening in a minute. The sun leaves the home lamp by lamp, from gold over orange, red and rose to violet, and its last rays still run
    through. At night the lamps glow in deep violet and twinkle, and then the morning comes in at the window."""
    x = t % 62
    late = min(1.0, max(0.0, (x - 4 - 14 * z.home) / 22)) * (1 - ease((x - 46 - 5 * z.home) / 9))
    late += 0.06 * sin(t / 3.1 + 5 * shade(z)) * late * (1 - late) * 4
    t = warp(t)
    sun, _, _ = visit(t, z, 6.5, 2.8, 0.7, 1.8)
    night = ease((late - 0.75) / 0.25)
    day = 0.78 * swell(z, t, 6.4, 1.7, 0.45) + 0.6 * sun
    light = day * (1 - night) + night * (0.42 + 0.5 * twinkle(t, z, 2.8, 0.7) + 0.25 * sway(t, z, (1, 1.4, 6, 0)))
    return full(ramp(_EVE, late - 0.12 * sun * (1 - night)), min(1.0, light))


_ICE = rgb("0040ff", "0078ff", "00a0ff", "0078ff")
_SNOW, _DRIFT = rgb("f2f6ff", "58b0ff")


def snowfall(t: float, z: Zone) -> RGB:
    """Soft white flakes float down the tall lamps, one after the other from lamp to lamp, and small ones glitter over a drift of icy blue.
    Every sixteen seconds a storm blows three gusts of snow through the home, and it glitters all over until it is quiet again."""
    now = t % 16 - 9 - 1.3 * spot_in_line(z)
    gust = max(tail(now - 1.2 * i, 0.5, 0.45) * (1 - 0.12 * i) for i in range(3))
    after = tail(now - 0.5, 1.5, 2.2)
    ice = dim(ring(_ICE, t / 22 - shade(z) * 0.7), swell(z, t, 7, 1.6, 0.34) * 0.72)
    glitter = (0.6 + 0.35 * after) * twinkle(t, z, 2.9, 0.65)
    x = t / 5 - 1.2 * z.home
    if not z.tall:
        flake = max(wave(x - 0.5 - 0.3 * (z.run - 0.5)) ** 2, glitter, gust)
        return full(mix(full(ice), _SNOW, 0.6 * flake + 0.2 * gust), max(ice) + (1 - max(ice)) * flake)
    flake = max(hill(z.up - 1.5 + 2 * (x - floor(x)), max(0.24, 0.85 * z.gap)), 0.7 * glitter, gust)
    return mix(ice, _SNOW, 0.9 * ease(1.2 * flake - 0.08))


_DISCO = rgb("ff0010", "ff5000", "ffb000", "60ff00", "00ff60", "00b8ff", "2010ff", "9000ff", "ff0090")
BEAT = 0.6


def party(t: float, z: Zone) -> RGB:
    """All on one beat, in five movements: a rainbow races through the home; the whole home in one color that changes every other beat; colors
    sweep from one end to the other; the lamps take turns, half of them on one beat, the other half on the next; and it builds up, brighter with
    every beat, holds its breath in the dark, and drops back into the rainbow."""
    bars = floor(t / (16 * BEAT))
    part, age, beat = bars % 5, t % (16 * BEAT), floor(t / BEAT)
    hit = tail(t % BEAT, 0.12, 0.3)
    if part == 0:
        drop = tail(age, 0.12, 1.6)
        return dim(ring(_DISCO, shade(z) * 0.9 - t / 5 + 0.5 * drop), max(drop, 0.58 + 0.42 * hit))
    if part == 1:
        return dim(ring(_DISCO, (beat // 2) * 0.23), 0.5 + 0.5 * hit)
    if part == 2:
        x = age / (4 * BEAT) - 0.75 * spot_in_line(z)
        bloom = tail((x - floor(x)) * 4 * BEAT, 0.2, 1.1)
        return dim(ring(_DISCO, (bars + floor(x)) * 0.23), 0.22 + 0.78 * bloom)
    if part == 3:
        mine = (beat + round(5 * z.home)) % 2 == 0
        return dim(ring(_DISCO, (beat // 4) * 0.23 + 0.12 * (round(5 * z.home) % 2)), 0.22 + 0.78 * (hit if mine else tail(t % BEAT + BEAT, 0.12, 0.3)))
    up = age / (14 * BEAT)
    if up > 1:
        return dim(ring(_DISCO, 0.17), 0.1 + 0.3 * ease((1.03 - up) / 0.03))
    return dim(ring(_DISCO, 0.75 + 0.42 * up), 0.3 + (0.25 + 0.45 * up) * hit + 0.25 * up * wave(1.6 * z.route - t / (2 * BEAT)))


_CLOUD = rgb("1020ff", "5000ff", "1020ff", "0048ff")
_BOLT, _AFTER = rgb("eaf0ff", "7800ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """A storm comes, breaks and moves on, in 34 seconds. Rain sparkles harder and harder, lightning glows inside the clouds, now in one lamp, now in
    another, and then it strikes: far away first, and closer and closer. Every bolt runs through the home from where it hit and leaves a violet glow."""
    x, night = t % 34, floor(t / 34)
    storm = ease(x / 18) * (1 - ease((x - 28) / 5))
    rain = full(_CLOUD[3], (0.4 + 0.35 * storm) * twinkle(t, z, 1.6, 0.5 + 0.4 * (z.gap < 1)))
    out = [dim(ring(_CLOUD, t / 22 - shade(z) * 0.6), 0.2 + 0.4 * sway(t, z, (0.65, 1.6, 6.5, 0), (0.35, 2.6, -4.8, 0.3))), rain]
    k, age = floor(t / 2.9 + z.home * 1.7), (t / 2.9 + z.home * 1.7) % 1 * 2.9
    if rand(k * 3.3 + z.home * 17) < 0.75:  # inside the clouds
        out.append(full(_AFTER, 0.62 * max(tail(age - 0.3, 0.12, 0.3), 0.8 * tail(age - 0.75, 0.12, 0.6))))
    for i, (when, power) in enumerate(((7, 0.55), (14, 0.8), (19, 0.9), (23, 1.0), (26.5, 1.0))):
        far = abs(z.along - rand(night * 7.7 + 2.3 * i))
        age = x - when - 0.25 * far - (0.1 * (1 - z.up) if z.tall else 0)
        if 0 < age < 7:
            near = power * (1 - 0.35 * far)
            flash = min(1.0, tail(age, 0.06, 0.2) + 0.95 * tail(age - 0.45, 0.06, 0.7))
            out += [full(_BOLT, near * flash), full(_AFTER, 0.75 * near * tail(age - 0.45, 0.3, 1.6))]
    return over(*out)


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
    return full(color, (1 - 0.3 * far) * tail(age - 1.3 - 0.9 * far - (0.35 * (1 - z.up) if z.tall else 0), 0.3, 1.9))


def fireworks(t: float, z: Zone) -> RGB:
    """Every few seconds a rocket climbs a tall lamp and bursts, and its color spreads through the home and fades. Some crackle in gold while they
    fade. The sixth is the finale: five shells on top of each other."""
    k, age = floor(t / SHELL), t % SHELL
    layers = [full(_DARK, 0.26)]
    for n in (k, k - 1):
        since = age + SHELL * (k - n)
        layers.append(_shell(since, n, z))
        if n % 6 == 5:
            layers += [_shell(since - 0.62 * i, n + 3 * i, z) for i in range(1, 5)]
        if n % 3 == 1 or n % 6 == 5:
            layers.append(full(_GOLD, 0.9 * twinkle(t, z, 1.0, 0.7) * tail(since - 2.4, 0.5, 1.2)))
    return over(*layers)


_TUBE = rgb("ff0070", "c000ff", "4020ff", "00a0ff", "00f0ff", "00a0ff", "4020ff", "c000ff")


def neon(t: float, z: Zone) -> RGB:
    """One long neon tube through the home, from hot pink over violet and blue to cyan and back. Pulses race along it; then it goes out and lights
    up again lamp after lamp, like a sign that is switched on; and then its light swings, together, apart and together again."""
    color = shade(z) * 0.75 - warp(t) / 16
    part, age, shows = act(t, 14.4, 11, 17, late=1.4 * z.home)
    if part == 0:
        pulse, _, _ = visit(age, z, 3.6, 1.7, 0.3, 0.9)
        return dim(ring(_TUBE, color + 0.07 * pulse), min(1.0, 0.3 + (0.42 * swell(z, t, 5, 2.0, 0.42) + 0.62 * pulse) * shows))
    if part == 1:
        on = age - 1.2 - 4.4 * spot_in_line(z)  # its turn to light up
        light = max(tail(on, 0.3, 0.9), 0.78 * ease(on / 0.3)) if on > 0 else 0.0
        return dim(ring(_TUBE, color), 0.24 + 0.76 * light * shows)
    return dim(ring(_TUBE, color), 0.32 + 0.68 * ease(1.1 * swing(age - 1, z.route, 2.9, 2.1, 17)) * shows)


_WAX = rgb("a000ff", "ff0080", "ff0820", "ff4000", "ff8c00")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Slow, heavy blobs of light rise through violet oil and glow from red to orange. They rise side by side, drift apart from lamp to lamp and meet
    again, and now and then a big one breaks loose and wanders through all of them."""
    t = warp(t)
    blob, _, _ = visit(t, z, 11, 4, 1.1, 2.2)
    h = max(0.9 * ease(1.1 * swing(t, z.route, 8.5, 1.8, 59) - 0.05), blob)
    return full(ramp(_WAX, h), 0.36 + 0.64 * h)


# a tall lamp in a room of its own ---------------------------------------------
# It plays the same mode as the home, but its own version of it. What looks good on one column of light is what climbs, falls, bounces, fills
# and bursts. The light has to come and go as a whole too: that is what the walls of the room show.
def comet(z: Zone, head: float, length: float, down: bool = False) -> float:
    """Something bright that flies through the lamp and draws a tail. Its head is this far on its way: 0 where it comes in, 1 at the other end."""
    behind = head - (1 - z.up if down else z.up)
    return hill(behind, max(0.13, 0.85 * z.gap)) if behind < 0 else exp(-behind / length)


def filled(z: Zone, level: float, down: bool = False) -> float:
    """1 below the level, 0 above it, with a soft edge. 0 is empty and 1 is full, from the bottom, or from the top."""
    soft = max(0.25, 1.5 * z.gap)
    return ease((level * (1 + soft) - (1 - z.up if down else z.up)) / soft)


def bounce(age: float, fall: float = 0.75, keep: float = 0.74) -> tuple[float, float, float]:
    """A ball that is dropped from the top. Returns how high it is, how long ago it hit the ground, and how hard."""
    if age < fall:
        return 1 - (age / fall) ** 2, -1.0, 0.0
    age, force = age - fall, 1.0
    while force > 0.2:
        force *= keep
        if age < 2 * fall * force:
            x = age / (fall * force) - 1
            return force * force * (1 - x * x), age, force
        age -= 2 * fall * force
    return 0.0, age, force


_COMETS = (2.5, 2.2, 1.9, 1.65, 1.45, 1.3)  # how long each of them takes


def solo_christmas(t: float, z: Zone) -> RGB:
    """A Christmas tree in six movements: it fills up with light that sparkles, green from the bottom, red from the top; comets shoot up and down,
    faster every time, until the lamp bursts open from the middle; an ornament drops, bounces and floods the lamp with its color; it twinkles; its
    lights swing like a garland; and light opens from the middle like a present."""
    part, age, shows = act(t, 14, 15.4, 14, 13, 14.4, 12.6)
    lit = 0.0
    if part == 0:
        k, age = floor(age / 7), age % 7
        level = ease(age / 2.8)
        full_ = filled(z, level, down=k == 1) * (1 - filled(z, ease((age - 5) / 1.7), down=k == 1))
        lit = full_ * (0.58 + 0.42 * max(1 - level, twinkle(t, z, 1.5, 0.9)))
    elif part == 1:
        k, age, wait = rounds(age, _COMETS, 0.0, 0.0)
        length = _COMETS[k]
        if age > length:  # they are all through: it bursts
            k, burst = k + 1, age - length
            lit = max(0.5, tail(burst - 0.3 * abs(2 * z.up - 1), 0.12, 1.1)) * ease(burst / 0.3)
        else:
            flight = comet(z, 3.1 * age / length - 0.25, 0.5, down=k % 2 == 1)
            lit = max(0.24 * ease(age / 0.3), flight) * ease(wait / (0.16 * length))
    elif part == 2:
        k, age = floor(age / 7), age % 7
        height, hit, force = bounce(age)
        flood = age - 4.3
        ball = max(spot(z, height, 0.17), 0.8 * force * tail(hit, 0.06, 0.3) * hill(z.up, 0.4))
        lit = max(max(0.24, ball) * ease(age / 0.3) * (1 - ease(flood / 0.7)), filled(z, ease(flood / 0.9)) * ease((6.8 - age) / 1.1) if flood > 0 else 0.0)
    elif part == 3:
        k, rest = int(age > 6.5), ease(abs(age - 6.5) / 0.6)
        lit = (0.5 + 0.5 * twinkle(t, z, 1.7, 0.9)) * rest
    elif part == 4:
        k, rest = int(age > 7.2), ease(abs(age - 7.2) / 0.6)
        lit = (0.2 + 0.8 * swing(age, z.up, 1.8, 1.6, 14.4)) * rest
    else:
        k, age = floor(age / 3.15), age % 3.15
        lit = tail(age - 0.55 * abs(2 * z.up - 1), 0.4, 1.5) * ease((3.15 - age) / 0.6)
    return dim((_GREEN, _RED)[k % 2], max(0.03, lit * shows))


def solo_fireside(t: float, z: Zone) -> RGB:
    """A real fire: heat rises from the logs and cools on its way up, flames tear off at the top, the fire burns down and blazes up again,
    sparks shoot up, and now and then a draft blows it almost out before it roars up to the ceiling."""
    gust = t % 17 - 6
    blaze = min(1.2, (0.5 + 0.5 * sin(2 * pi * warp(t) / 19)) * (1 - tail(gust, 0.4, 0.5)) + 1.1 * tail(gust - 0.9, 0.4, 1.5))
    top = 0.44 - 0.3 * tail(gust, 0.4, 0.5) + 0.36 * blaze + 0.5 * (noise(t * 1.3, 0.3) - 0.5) + 0.34 * (noise(t * 3.1, 7.6) - 0.5)
    rising = noise(z.up * 3.2 - t * 2.4, 0.3 + t * 0.3)
    heat = ease((top - z.up) / 0.6 + 0.5) * (0.62 + 0.38 * rising)
    k, age = floor(t / 2.3), t % 2.3
    torn = spot(z, 0.35 + 0.95 * age, 0.17) * ease(age / 0.2) * ease((1.1 - age) / 0.6) * (0.35 + 0.5 * blaze) * (rand(k) > 0.25)
    k, age = floor(t / 6.1), t % 6.1 - 2 * rand(floor(t / 6.1) + 0.7)
    spark = comet(z, 1.7 * age - 0.2, 0.22) * ease((2 - age) / 0.6) if 0 < age < 2 else 0.0
    burst = 0.5 * tail(age, 0.15, 0.6) * hill(z.up, 0.5)
    light = max(heat, torn, 0.9 * spark, min(1.0, heat + burst))
    return full(ramp(_FIRE, 0.18 + 0.9 * z.up * (1 - 0.3 * blaze) - 0.35 * max(spark, burst)), 0.14 + 0.86 * light)


def solo_ocean(t: float, z: Zone) -> RGB:
    """Surf: every six seconds a wave washes up the lamp with foam on its edge and drains back slowly, and drops fall into the
    water that is left: their rings run up and down the lamp and come back from its ends. The fourth wave is the big one, it goes over the top."""
    k, age = floor(t / 6.2), t % 6.2
    reach = 1.12 if k % 4 == 3 else 0.55 + 0.3 * rand(k)
    level = 0.1 + (reach - 0.1) * (1 - (1 - min(1.0, age / 1.5)) ** 3) * (1 - ease((age - 1.6) / 4.2))
    water = ease((level - z.up) / 0.3 + 0.5)
    glint = noise(z.up * 2.4 - t * 0.9, t * 0.35)
    foam = hill(z.up - min(level, 1.0), 0.17) * tail(age - 0.1, 0.5, 1.5)
    crash = tail(age - 1.1, 0.5, 1.4) if k % 4 == 3 else 0.0
    sea = full(ramp(_SEA, 0.1 + water * (0.22 + 0.42 * ease(1 - (level - z.up) / 0.75) + 0.25 * glint) + 0.3 * crash), 0.3 + (0.42 + 0.28 * glint) * water + 0.3 * crash)
    rings = 0.0
    for i in (0, 1):
        ripple = age - 2.9 - 1.1 * i
        if ripple > 0:
            source, reach = 0.15 + 0.5 * rand(k + 0.3 * i), 0.75 * ripple
            nearest = min(abs(abs(z.up - y) - reach) for y in (source, -source, 2 - source))  # the rings, and their echoes from both ends
            rings = max(rings, hill(nearest, 0.13) * ease(ripple / 0.15) * exp(-ripple / 1.1))
    sea = over(sea, full(_SEA[4], 0.95 * rings * ease((6.2 - age) / 0.5)))
    return mix(sea, full(_FOAM, max(max(sea), foam)), 0.75 * max(foam, 0.5 * crash))


def solo_northern_lights(t: float, z: Zone) -> RGB:
    """One curtain: it stands on the floor, grows and shrinks, folds run through it, and rays shoot up to the ceiling, now and then three in a row."""
    t = warp(t)
    top = 0.6 + 0.34 * sin(2 * pi * t / 11) + 0.5 * (noise(t * 0.5, 2.2) - 0.5)
    curtain = ease((top - z.up) / 0.7 + 0.5) * (0.5 + 0.5 * noise(z.up * 2 - t * 0.55, t * 0.3))
    ray = 0.0
    for start in (0, 1.1, 2.2, 6.5, 11):  # every 15 seconds
        age = t % 15 - start
        if 0 < age < 3:
            ray = max(ray, comet(z, 1.5 * age - 0.25, 0.5) * ease((3 - age) / 0.8))
    return dim(ring(_AURORA, t / 40 + 0.13 * z.up + 0.05 * ray), min(1.0, 0.16 + 0.72 * curtain + 0.8 * ray))


def solo_shooting_stars(t: float, z: Zone) -> RGB:
    """Stars fall through the lamp one after the other, slow ones and fast ones, over a sky that twinkles. Every half minute there is a shower of them."""
    sky = dim(ring(_NIGHT, t / 34 + 0.1 * z.up), 0.36 + 0.1 * wave(t / 9))
    layers = [sky, full(_TRAIL, 0.6 * twinkle(t, z, 2.2, 0.45))]
    now = t % 28
    shower = now > 20
    every = 1.0 if shower else 2.5
    first = 20 if shower else 0
    for k in (floor((now - first) / every), floor((now - first) / every) - 1, floor((now - first) / every) - 2):
        age = now - first - k * every
        n = rand(floor(t / 28) * 41 + k + 60 * shower)
        if k < 0 or (n < 0.15 and not shower) or first + k * every > 27:
            continue
        shine = (0.75 + 0.25 * n) * comet(z, (1.3 + 1.1 * n) * age - 0.2, 0.3, down=True) * ease((2.2 - age) / 0.6)
        layers.append(full(mix(_TRAIL, _STAR, 1.7 * shine - 0.5), shine))
    return over(*layers)


def solo_sunset(t: float, z: Zone) -> RGB:
    """The sun sinks through the lamp. The sky around it turns from gold to orange, red and violet, night falls and the stars come out, and it rises again."""
    x = t % 44
    sun = 1.05 - 1.4 * ease(x / 20) if x < 24 else -0.35 + 1.4 * ease((x - 26) / 14)
    day = (sun + 0.35) / 1.4
    near = hill(z.up - sun, 0.55)
    haze = 0.72 + 0.28 * sin(2 * pi * (z.up * 0.35 - t / 4.6))  # clouds that drift by
    sky = full(ramp(_EVENING, 0.85 * day + 0.25 * near), (0.66 + 0.1 * day + 0.24 * near) * haze)
    stars = ease((0.12 - day) / 0.12)
    if stars > 0:
        sky = dim(sky, 1 - 0.45 * stars * (1 - twinkle(t, z, 2.0, 0.8)))
    return mix(sky, full(_GOLD, 0.4 + 0.6 * haze), spot(z, sun, 0.22))


def solo_snowfall(t: float, z: Zone) -> RGB:
    """Flakes fall, big ones and small ones, and the snow piles up from the floor. When the lamp is almost full, a gust whirls it all up and away."""
    x = t % 26
    k = floor(t / 26)
    gust = ease((x - 20) / 1.6)
    pile = filled(z, 0.04 + 0.66 * ease(x / 21), False) * (1 - gust)
    ice = dim(ring(_ICE, t / 22 + 0.15 * z.up), 0.3 + 0.2 * wave(z.up * 0.7 + t / 5))
    ice = mix(ice, _DRIFT, 0.85 * pile)
    snow = 0.0
    for i, (seconds, light) in enumerate(((3.4, 1.0), (4.7, 0.8), (2.6, 0.6))):
        y = 1.2 - 1.45 * ((t / seconds + 0.37 * i) % 1)
        snow = max(snow, light * spot(z, y, 0.15) * (1 - pile) * (1 - ease((x - 19.4) / 0.6) * ease((25 - x) / 0.8)))
    for i in range(4):  # the gust
        age = x - 20 - 0.75 * i
        if 0 < age < 2.4:
            snow = max(snow, (1 - 0.12 * i) * comet(z, (1.4 + 0.5 * rand(4 * k + i)) * age - 0.2, 0.4) * ease((2.4 - age) / 0.7))
    return mix(ice, _SNOW, 0.92 * snow)


def solo_party(t: float, z: Zone) -> RGB:
    """Five movements on the beat: a level meter that jumps; a ball of light that flies up on one beat and down on the next; bursts from the
    middle, each in a new color; a rainbow that races up the lamp; and a build-up: the lamp fills with every beat, goes dark, and drops."""
    bars, beat, now = floor(t / (16 * BEAT)), floor(t / BEAT), t % BEAT
    part, age = bars % 5, t % (16 * BEAT)
    if part == 0:
        high = max((0.5 + 0.6 * rand(beat)) * tail(now, 0.1, 0.42), (0.5 + 0.6 * rand(beat - 1)) * tail(now + BEAT, 0.1, 0.42))
        return dim(ring(_DISCO, t / 9 + 0.16 * z.up), 0.24 + 0.76 * filled(z, min(1.0, high)))
    if part == 1:
        lit, color = 0.24, ring(_DISCO, beat * 0.23)
        for k in (beat, beat - 1):
            here = (1 - z.up if k % 2 else z.up) * BEAT
            if (shine := tail(t - k * BEAT - here + 0.06, 0.08, 0.26)) > lit:
                lit, color = shine, ring(_DISCO, k * 0.23)
        return dim(color, lit)
    if part == 2:
        lit, color = 0.24, ring(_DISCO, beat * 0.37)
        for k in (beat, beat - 1):
            if (shine := tail(t - k * BEAT - 0.2 * abs(2 * z.up - 1), 0.09, 0.28)) > lit:
                lit, color = shine, ring(_DISCO, k * 0.37)
        return dim(color, lit)
    if part == 4:
        steps = age / BEAT
        level = min(1.0, (floor(steps) + ease((steps - floor(steps)) / 0.3)) / 14)
        light = 0.24 + (0.36 + 0.4 * tail(now, 0.1, 0.3)) * filled(z, 0.1 + 0.9 * level)
        return dim(ring(_DISCO, 0.75 + 0.42 * level), light if steps < 14 else 0.12 + 0.6 * ease((14.3 - steps) / 0.3))
    run = wave(0.8 * z.up - t / (2 * BEAT)) ** 2
    return dim(ring(_DISCO, t / 4.5 - 0.2 * z.up), 0.24 + 0.76 * max(run, 0.6 * tail(now, 0.1, 0.25)))


def solo_thunderstorm(t: float, z: Zone) -> RGB:
    """Rain runs down the lamp, harder and harder, until lightning strikes from the ceiling to the floor and leaves a violet glow."""
    k, x = floor(t / 9), t % 9
    storm = ease(x / 6)
    glow = tail(x - 2.2 - rand(k), 0.12, 0.35) + 0.8 * tail(x - 2.7 - rand(k), 0.12, 0.5)  # lightning inside the clouds
    out = [full(_AFTER, 0.6 * glow * ease(z.up + 0.35)), dim(ring(_CLOUD, t / 18 + 0.1 * z.up), 0.16 + 0.16 * sway(t, z, (1, 1.5, 5, 0)) + 0.12 * z.up)]
    for i, seconds in enumerate((1.5, 1.9, 2.4)):
        head = 1.9 * ((t / seconds + 0.41 * i) % 1) - 0.25
        out.append(full(_CLOUD[3], (0.46 + 0.34 * storm - 0.08 * i) * comet(z, head, 0.2, down=True) * ease((1.65 - head) / 0.3)))
    age = x - 5.6 - 1.2 * rand(k + 0.3)
    if age > 0:
        flash = max(tail(age - 0.14 * (1 - z.up), 0.05, 0.16), 0.95 * tail(age - 0.46, 0.05, 0.6))
        out += [full(_BOLT, flash), full(_AFTER, 0.8 * tail(age - 0.5 - 0.5 * (1 - z.up), 0.3, 1.2) * ease((8.8 - x) / 0.8))]
    return over(*out)


def solo_fireworks(t: float, z: Zone) -> RGB:
    """A rocket climbs, slows down and bursts; the ball of sparks opens up and sinks. Four kinds take turns: a round one, a golden willow,
    one that crackles, and one that bursts again and again."""
    out = [full(_DARK, 0.26)]
    for k in (floor(t / SHELL), floor(t / SHELL) - 1):
        age, kind = t - k * SHELL, k % 4
        if age < 1.4:
            out.append(full(_FUSE, 0.85 * comet(z, 0.95 * (1 - (1 - min(1.0, age / 1.25)) ** 2) - 0.15, 0.22) * ease((1.4 - age) / 0.25)))
        for delay, high, turn in ((0, 0.75, 0), (0.6, 0.3, 0.125), (1.2, 0.6, 0.25), (1.8, 0.4, 0.375)) if kind == 3 else ((0, 0.72, 0),):
            burst = age - 1.2 - delay
            if burst < 0:
                continue
            center = high - (0.12 if kind == 1 else 0.05) * burst * burst
            open_ = ease((1.15 * (1 - exp(-burst / 0.28)) - abs(z.up - center)) / 0.3 + 0.5)
            color = _GOLD if kind == 1 else ring(_SHELL, k * 0.375 + turn + 0.03 * burst)
            out.append(full(color, open_ * tail(burst, 0.1, 1.6 if kind == 1 else 1.3)))
        if kind == 2 and age > 1.7:
            out.append(full(_GOLD, 0.9 * twinkle(t, z, 0.8, 0.6) * tail(age - 1.7, 0.4, 0.9)))
    return over(*out)


def solo_neon(t: float, z: Zone) -> RGB:
    """A neon sign: pulses run in from both ends and burst where they meet; the tube lights up piece by piece and goes out again; an electric arc
    climbs up it, faster and faster, and snaps at the top; and its light swings in waves that come apart and meet again."""
    part, age, shows = act(t, 12, 12.4, 12, 14)
    lit = 0.0
    if part == 0:
        age %= 2.4
        out = abs(2 * z.up - 1)  # 1 at the ends, 0 in the middle
        lit = max(hill(1 - out - 1.35 * age, 0.3) * ease((1.1 - age) / 0.3), tail(age - 0.74 - 0.35 * out, 0.12, 0.6))
    elif part == 1:
        age %= 6.2
        steps = 1 / z.gap + 1  # one zone after the other
        n = z.up / z.gap
        lit = ease((age - 0.38 * n) / 0.22) * (1 - ease((age - 0.38 * steps - 0.9 - 0.2 * n) / 0.3))
        lit = max(lit, 0.0) * (0.82 + 0.18 * wave(age / 0.9))
    elif part == 2:
        age %= 2.4
        arc = 1.05 * (age / 1.7) ** 1.7
        crackle = 0.72 + 0.28 * noise(t * 9, 3.3)
        lit = spot(z, arc, 0.2) * crackle * ease(age / 0.15) * ease((1.85 - age) / 0.15)
        lit = max(lit, tail(age - 1.72 - 0.25 * (1 - z.up), 0.06, 0.3))
    else:
        lit = swing(age, z.up, 1.7, 1.7, 14) ** 1.4
    return dim(ring(_TUBE, t / 19 + 0.1 * z.up), 0.3 + 0.7 * lit * shows)


def solo_lava_lamp(t: float, z: Zone) -> RGB:
    """A real lava lamp: big blobs come loose from the hot pool at the floor, rise, stretch, cool down at the top and sink back, each at its own pace."""
    t = warp(t)
    pool = (0.5 + 0.25 * sin(2 * pi * t / 9)) * hill(z.up, 0.2)
    wax = 0.0
    for seconds, start, size in ((13, 0.0, 0.19), (17.5, 0.45, 0.24)):
        x = t / seconds + start
        height = 0.5 - 0.62 * cos(2 * pi * x)
        size *= 1 + 0.35 * abs(sin(2 * pi * x))  # it stretches while it moves
        wax += spot(z, height, size) ** 2
    heat = min(1.0, pool + wax)
    return full(ramp(_WAX, heat * (1 - 0.3 * z.up)), 0.3 + 0.7 * heat)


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

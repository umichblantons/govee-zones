"""What every zone shows at a moment in time.

A mode is a function of the clock and of where a zone stands, so all lamps stay
in step without talking to each other. It returns red, green and blue from 0 to
1, brightness included.

These are lamps in a room, not screens: what shows is the color on the walls
and one or two big shapes inside a tall lamp. So every mode is a few bold,
slow moves that travel through the home, without fine detail.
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


def hill(x: float, width: float) -> float:
    """A soft bump, 1 at x = 0."""
    x /= width
    return exp(-x * x) if -4 < x < 4 else 0.0


def spot(z: Zone, y: float, width: float) -> float:
    """Something small at height y, never so narrow that it slips between two zones."""
    return hill(z.up - y, max(width, 0.72 * z.gap))


def tail(age: float, rise: float, fall: float) -> float:
    """Comes up in rise seconds, then fades away."""
    if age < 0:
        return 0.0
    return ease(age / rise) if age < rise else exp((rise - age) / fall)


def mix(a: RGB, b: RGB, x: float) -> RGB:
    x = 0.0 if x < 0 else 1.0 if x > 1 else x
    return (a[0] + (b[0] - a[0]) * x, a[1] + (b[1] - a[1]) * x, a[2] + (b[2] - a[2]) * x)


def full(c: RGB, light: float = 1.0) -> RGB:
    """The color at full strength, then dimmed to light. Keeps blends from going murky."""
    top = max(c)
    if top <= 0:
        return (0.0, 0.0, 0.0)
    k = (0.0 if light < 0 else 1.0 if light > 1 else light) / top
    return (c[0] * k, c[1] * k, c[2] * k)


def rgb(*colors: str) -> list[RGB]:
    return [(int(c[0:2], 16) / 255, int(c[2:4], 16) / 255, int(c[4:6], 16) / 255) for c in colors]


def flow(colors: list[RGB], x: float) -> RGB:
    """Runs through the colors in a loop, easing from each to the next."""
    n = len(colors)
    i = floor(x)
    return mix(colors[i % n], colors[(i + 1) % n], ease(x - i))


def over(*layers: RGB) -> RGB:
    """Lights on top of each other: the brightest wins, channel by channel."""
    return (max(c[0] for c in layers), max(c[1] for c in layers), max(c[2] for c in layers))


def cycle(t: float, z: Zone, every: float, salt: float = 0.0) -> tuple[int, float]:
    """Which round of something that repeats this is, and how far into it."""
    if z.alone:
        t += z.seed * 3.7
    t += salt * every
    k = floor(t / every)
    return k, t - k * every


def passing(t: float, z: Zone, every: float, cross: float, salt: float = 0.0) -> tuple[int, float]:
    """Something that crosses the open space in cross seconds, now and then, from either end.

    Returns which one it is and how long ago it reached this zone.
    """
    k, age = cycle(t, z, every, salt)
    r = rand(k * 1.37 + salt * 11 + 0.5)
    way = 0.0 if z.alone else z.along if r > 0.5 else 1 - z.along
    return k, age - 0.25 * every * r - cross * way


def ramp(colors: list[RGB], x: float) -> RGB:
    """The colors spread from 0 to 1, without a loop."""
    x = (0.0 if x < 0 else 1.0 if x > 1 else x) * (len(colors) - 1)
    i = min(int(x), len(colors) - 2)
    return mix(colors[i], colors[i + 1], x - i)


# the modes -------------------------------------------------------------------
_GARLAND = rgb("ff0804", "ff2c0a", "ffac60", "0aff24", "00ff60", "ffac60")
_CANE = rgb("ff0602", "ff0602", "ffb878", "08ff24", "08ff24", "ffb878")
_GOLD = rgb("ffb84a")[0]


def christmas(t: float, z: Zone) -> RGB:
    """Red, warm white and green roll through the home and climb the tall lamps like a candy cane.

    Now and then a sleigh of gold light flies by.
    """
    if z.tall:
        c = flow(_CANE, z.up * 2.6 - t * 0.42 - (0 if z.alone else z.along * 2))
    else:
        c = flow(_GARLAND, t / 2.7 - z.along * 2.7)
    _, age = passing(t, z, 24, 2.4)
    return full(mix(c, _GOLD, tail(age - (0.5 * z.up if z.tall else 0), 0.35, 1.1)))


_FIRE = rgb("ffb040", "ff8018", "ff4a06", "ff2400", "a00c00")
_EMBER = rgb("ff4606", "ff6810", "ff540a", "ff7c1c")


def fireside(t: float, z: Zone) -> RGB:
    """One hearth: tall lamps are the flames, the others catch the flicker a moment later, a little softer the farther away they stand.

    Now and then a log settles and the fire flares up.
    """
    late = t - 0.35 * z.along
    k, age = cycle(late, z, 17)
    flare = tail(age - 8 * rand(k + 0.7), 0.4, 2.2)
    beat = 0.5 * noise(late * 2.1, 1.5) + 0.3 * noise(late * 4.3, 7.5) + 0.2 * noise(late * 7.0, 3.5 + z.seed)
    beat = min(1.0, beat + 0.45 * flare)
    if not z.tall:
        swing = beat if z.alone else 0.5 + (beat - 0.5) * (1 - 0.3 * z.along)
        return full(mix(flow(_EMBER, t / 2.6 - z.along), _FIRE[0], 0.5 * flare), 0.3 + 0.8 * swing)
    lick = noise(z.up * 2.2 - t * 2.2, z.seed + 0.5)
    heat = 1 - ease((z.up - 0.78 * beat) / 0.8)
    return full(ramp(_FIRE, z.up * 0.65 + 0.35 * (1 - lick)), 0.14 + 0.86 * heat * (0.65 + 0.35 * lick))


_SEA = rgb("0028ff", "006eff", "00e1d7", "1effbe", "0082ff")
_DEEP = rgb("0010b8", "0040ff", "00a8f0", "18f0d0")
_FOAM = rgb("d8fff4")[0]


def ocean(t: float, z: Zone) -> RGB:
    """Waves roll in from one end; in the tall lamps the water rises, crests in foam and falls back.

    Every so often one big wave runs through the whole home.
    """
    _, age = passing(t, z, 23, 2.6, 0.4)
    big = tail(age, 1.1, 1.6)
    swell = 0.5 + 0.5 * sin(t * 0.9 - z.along * 4.5)
    if not z.tall:
        c = flow(_SEA, t / 3.4 - z.along * 1.5 + 0.4 * sin(t / 5.8 - z.along * 3))
        return full(mix(c, _FOAM, min(1.0, 0.5 * swell**6 + 0.85 * big)))
    line = 0.24 + 0.5 * swell + 0.45 * big
    water = full(ramp(_DEEP, 1 - (line - z.up) / max(line, 0.2)))
    c = mix(water, full(_DEEP[2], 0.18), ease((z.up - line) / 0.3))
    return mix(c, _FOAM, 0.9 * spot(z, line, 0.17))


_AURORA = rgb("14ff5a", "00ebaa", "2896ff", "783cff", "e632d7", "3c5aff")
_CURTAIN = rgb("10ff50", "08f58c", "10d8d0", "4a70ff", "9a30ff", "e030c0")
_SURGE = rgb("90ffb0")[0]


def northern_lights(t: float, z: Zone) -> RGB:
    """Slow curtains of light, green at the foot and violet at the top, that flare as a surge sweeps through the home."""
    _, age = passing(t, z, 19, 3.6, 0.2)
    surge = tail(age, 1.2, 2.6)
    if not z.tall:
        c = flow(_AURORA, t / 4.5 - z.along * 1.7 + 0.4 * sin(t / 7.6 - z.along * 3))
        return full(mix(c, _SURGE, 0.45 * surge), 0.62 + 0.25 * noise(t * 0.35 - z.along * 2, z.seed) + 0.4 * surge)
    fold = noise(t * 0.17 + z.along * 2 + z.seed, z.up * 1.2 + t * 0.09)
    reach = 0.4 + 0.6 * noise(t * 0.35 - z.along * 3, z.seed * 3 + 2) + 0.5 * surge
    c = mix(ramp(_CURTAIN, z.up * 0.85 + (fold - 0.5) * 0.9 + 0.06), _SURGE, 0.4 * surge * (1 - z.up))
    return full(c, 0.18 + 0.82 * (1 - ease((z.up - reach) / 0.6)))


_NIGHT = rgb("1c14ff", "4a10e0", "0c50f0", "7a18c8")
_STAR, _TRAIL = rgb("fff2d0", "5a88ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A deep night sky. Every few seconds a star crosses the open space and falls through the tall lamps; every fifth time a shower follows."""
    cloud = noise(t * 0.22 + z.up * 1.2, z.along * 2 + t * 0.1 + (z.seed if z.alone else 0))
    out = full(flow(_NIGHT, t / 8 - z.along * 1.2 + z.up * 0.8), 0.1 + 0.16 * cloud)
    fall = 0.75 * (1 - z.up) if z.tall else 0
    for i in range(3):
        k, age = passing(t - 1.5 * i, z, 7.5, 1.6)
        if i and k % 5:
            continue
        e = tail(age - fall, 0.1 + 0.4 * z.gap if z.tall else 0.3, 0.35 + 0.7 * z.gap if z.tall else 0.7) * (1 - 0.2 * i)
        out = over(out, full(mix(_TRAIL, _STAR, e * 1.4), e))
    return out


_DUSK = rgb("ffb23c", "ff7a20", "ff4a40", "ff3088", "a030d0", "4a28c0")
_SUN = rgb("ffd060", "ff5a10")


def sunset(t: float, z: Zone) -> RGB:
    """The sun sinks through the tall lamps while the sky goes from gold to rose to violet, and rises again.

    One full turn takes two and a half minutes.
    """
    high = cos(t * 2 * pi / 150 - (0 if z.alone else 0.35 * z.along))
    low = 0.5 - 0.5 * high
    if not z.tall:
        return full(ramp(_DUSK, 0.1 + 0.62 * low + 0.12 * sin(t / 5 - z.along * 3)), 1 - 0.3 * low)
    sky = ramp(_DUSK, 0.06 + 0.5 * low + z.up * (0.22 + 0.32 * low) + 0.05 * sin(t / 4 + z.up * 3 + z.along * 4))
    sky = full(sky, 0.8 - 0.3 * low * z.up)
    return mix(sky, mix(_SUN[0], _SUN[1], low * 1.3), spot(z, 0.5 + 0.8 * high, 0.24))


_ICE = rgb("3c78ff", "70a8ff", "4a60ff", "8cc4ff")
_SNOW = rgb("fff8f0")[0]


def snowfall(t: float, z: Zone) -> RGB:
    """Soft white drifts down the tall lamps and passes from lamp to lamp over icy blue; now and then a gust whitens the whole home."""
    _, age = passing(t, z, 18, 2.4, 0.6)
    gust = tail(age, 0.7, 1.8)
    ice = flow(_ICE, t / 4 - z.along * 1.4 + z.up * 0.6)
    if not z.tall:
        flake = max(sin(t * 0.8 - z.along * 7), 0) ** 4
        return full(mix(ice, _SNOW, min(1.0, 0.85 * flake + 0.8 * gust)), 0.8 + 0.2 * max(flake, gust))
    e = 0.85 * gust
    for i in range(2):
        x = t * (0.14 + 0.05 * i) + rand(z.seed + i * 5.3) * 7
        e = max(e, (1 - 0.3 * i) * spot(z, 1.2 + z.gap - (1.4 + 2 * z.gap) * (x - floor(x)), 0.17))
    return full(mix(ice, _SNOW, e), 0.45 + 0.55 * e)


_DISCO = rgb("ff003c", "ff7800", "ffe600", "00ff46", "00c8ff", "4628ff", "ff00dc")
_WHITE = (1.0, 1.0, 1.0)
BEAT = 0.56
ACT = 24 * BEAT


def _spiral(t: float, z: Zone) -> RGB:
    c = flow(_DISCO, t / 1.1 - z.along * 2.6 - (z.up * 2 if z.tall else 0))
    return full(c, 0.7 + 0.3 * tail(t % BEAT, 0.1, 0.25))


def _splash(t: float, z: Zone) -> RGB:
    out = (0.0, 0.0, 0.0)
    span = 2 * BEAT
    k = floor(t / span)
    for n in (k - 2, k - 1, k):  # the newest splash covers the ones before it
        far = 0.2 if z.alone else abs(z.along - rand(n * 3.3))
        age = t - n * span - 0.8 * far - (0.5 * z.up if z.tall else 0)
        out = mix(out, full(flow(_DISCO, n * 2.4), 0.55 + 0.45 * tail(age, 0.1, 0.7)), ease(age / 0.3))
    return out


def _comets(t: float, z: Zone) -> RGB:
    out = full(flow(_DISCO, t / 3 - z.along), 0.12)
    for i in range(2):
        x = t / BEAT / 6 + i / 2
        if z.tall:
            x = (x + z.along * 0.7) * 2 * pi
            y = 0.5 - 0.6 * cos(x)
            behind = (y - z.up) * (1 if sin(x) > 0 else -1)
            e = max(spot(z, y, 0.17), 0.75 * exp(-behind / 0.35) if behind > 0 else 0)
        else:
            e = hill(z.along - ((x % 1) * 1.6 - 0.3), 0.25)
        out = over(out, full(mix(flow(_DISCO, i * 3.1 + t / 4), _WHITE, 0.25 * e * e), e))
    return out


_ACTS = (_spiral, _splash, _comets)


def party(t: float, z: Zone) -> RGB:
    """Three acts on one beat that melt into each other.

    A rainbow that races through the home, splashes of color that spread from
    lamp to lamp, and comets that bounce up and down.
    """
    k = floor(t / ACT)
    now = _ACTS[k % 3](t, z)
    left = (k + 1) * ACT - t
    return now if left > 1.2 else mix(now, _ACTS[(k + 1) % 3](t, z), ease(1 - left / 1.2))


_CLOUD = rgb("324bff", "6040ff", "2c5eff")
_BOLT, _AFTER = rgb("dfe8ff", "8a60ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """Dark clouds roll by. Lightning strikes somewhere in the home, runs down the tall lamps and leaves a violet afterglow.

    The lamps farther away light up later and less, and distant lightning
    glows behind the clouds in between.
    """
    roll = noise(t * 0.45 - z.along * 1.5 + z.up * 1.4, z.seed if z.alone else 2.5)
    out = full(flow(_CLOUD, t / 5 - z.along * 1.2 + z.up * 0.5), 0.05 + 0.24 * roll)
    k, age = cycle(t, z, 9)
    far = 0.25 if z.alone else abs(z.along - rand(k * 7.7 + 2))
    age -= 1 + 4.5 * rand(k + 0.3) + 0.15 * far + (0.1 * (1 - z.up) if z.tall else 0)
    if age > 0:
        near = 1 - 0.55 * far
        flash = min(1.0, tail(age, 0.05, 0.16) + 0.95 * tail(age - 0.42, 0.05, 0.5))
        out = over(out, full(_BOLT, near * flash), full(_AFTER, 0.5 * near * tail(age - 0.42, 0.2, 1.8)))
    k, age = cycle(t, z, 6.4, 0.5)
    behind = tail(age - 2.5 * rand(k * 2.1), 0.2, 0.5) * hill(z.along - rand(k * 4.4 + 1), 0.45)
    return over(out, full(_AFTER, 0.35 * behind))


_SHELL = rgb("ff1e32", "ff961e", "1eff6e", "3278ff", "e128ff", "00e0ff")
_FUSE, _DARK = rgb("ffaa46", "2828ff")


def _shell(age: float, k: int, i: int, z: Zone) -> RGB:
    """One rocket and its burst, age seconds after it was lit."""
    pick = int(rand(k * 1.9 + i * 4.3 + 0.1) * 6)
    one, two = _SHELL[pick % 6], _SHELL[(pick + 2) % 6]
    far = 0.0 if z.alone else abs(z.along - (0.2 + 0.6 * rand(k + i * 2.2)))
    if not z.tall:
        return full(mix(one, two, far * 1.7), tail(age - 1.45 - 0.9 * far, 0.12, 1.6))
    if age < 1.45:
        return full(_FUSE, 0.8 * spot(z, age / 1.25 - 0.05, 0.15))
    e = tail(age - 1.45 - 0.5 * (1 - z.up) - 0.5 * far, 0.12, 1.5)
    return full(mix(one, two, (1 - z.up) * 1.1), e)


def fireworks(t: float, z: Zone) -> RGB:
    """A rocket climbs the tall lamps and bursts, and its color spreads through the home while it falls; every fifth volley is a finale."""
    span = 6.6
    k, age = cycle(t, z, span)
    out = full(_DARK, 0.07)
    for n in (0, 1):  # this volley, and what is left of the one before
        for i in range(4 if (k - n) % 5 == 4 else 1):
            old = age + n * span - i * 0.9
            if 0 < old < 9:
                out = over(out, _shell(old, k - n, i, z))
    return out


_SIGN = rgb("ff008c", "9614ff", "0078ff", "00ebff", "6e28ff")
_TUBE_A = rgb("ff0090", "ff3000", "9010ff", "ff0060")
_TUBE_B = rgb("00dcff", "8a00ff", "00ff90", "2050ff")


def neon(t: float, z: Zone) -> RGB:
    """Two glowing colors slide through each other, and every so often the sign changes its pair of colors."""
    if not z.tall:
        return full(flow(_SIGN, t / 2.6 - z.along * 2))
    turn = t / 18 - (0 if z.alone else z.along * 0.3) - z.up * 0.1
    k = floor(turn)
    x = ease((turn - k - 0.85) / 0.15)
    a = mix(_TUBE_A[k % 4], _TUBE_A[(k + 1) % 4], x)
    b = mix(_TUBE_B[k % 4], _TUBE_B[(k + 1) % 4], x)
    return full(mix(a, b, 0.5 + 0.65 * sin(z.up * 2.8 - t * 0.8 + z.along * 5)))


_WAX = rgb("ff1800", "ff6400", "ff2814", "ff005a", "d200be", "ff003c")
_OILS = rgb("9000a0", "c00050", "3010b0", "a01000")
_BLOBS = rgb("ff3000", "ff7000", "ff00a0", "ffa000")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Big glowing blobs rise and sink in colored oil that slowly changes its hue."""
    if not z.tall:
        return full(flow(_WAX, t / 6 - z.along * 1.8 + 0.4 * sin(t / 10.2 - z.along * 3)))
    e = 0.0
    for i in range(2):
        e += spot(z, 0.5 + 0.65 * sin(t * (0.23 + 0.08 * i) + z.along * 4 + i * 2.6), 0.24)
    hue = t / 38 + z.along
    return mix(full(flow(_OILS, hue), 0.42), flow(_BLOBS, hue), ease(e * 1.15))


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
# how long a bulb that fades by itself takes over each fade, in seconds
FADES = {
    "Northern lights": 1.4, "Fireside": 0.6, "Ocean": 0.9, "Christmas": 0.9, "Shooting stars": 0.5, "Sunset": 3.0,
    "Snowfall": 0.8, "Party": 0.56, "Thunderstorm": 0.5, "Fireworks": 0.5, "Neon": 1.3, "Lava lamp": 2.5,
}


def look(mode: str, t: float, zone: Zone) -> RGB:
    """The color of one zone, 0 to 1."""
    r, g, b = MODES[mode](t, zone)
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0))

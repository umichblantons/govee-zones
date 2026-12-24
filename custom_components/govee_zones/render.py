"""What every zone shows at a moment in time.

A mode is a function of the clock and of where a zone stands, so all lamps stay
in step without talking to each other. It returns red, green and blue from 0 to
1 as the eye sees them; the engine turns that into what an LED needs.

These are lamps in a room, not screens, with only four to seven zones each. What
makes a mode look good on them, learned on real lamps:

    together  light travels through the home, from lamp to lamp, along one route
    wide      a shape covers about half a lamp, or it hops from zone to zone
    contrast  bright ribbons with soft dark valleys between them, so motion shows
    clean     opposite colors meet in the dark, never in a muddy in-between
    apart     the two columns of a pair answer each other instead of copying
    calm      no sudden white on a lamp with one color; there it reads as a flicker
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


def route(along: float, up: float, tall: bool, alone: bool, side: int) -> float:
    """The way through the home: up one lamp, on to the next, up the first bar of a pair and down the second."""
    if not tall:
        return along
    if alone:
        return 0.55 * up
    if side:
        return along - 0.1 + 0.16 * (up if side < 0 else 1 - up)
    return along + 0.2 * up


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
        weight = light**3  # times the color at full strength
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


def around(colors: list[RGB], x: float) -> RGB:
    """The colors in a ring, once around per whole number, at an even pace."""
    x = (x - floor(x)) * len(colors)
    i = int(x) % len(colors)
    return mix(colors[i], colors[(i + 1) % len(colors)], x - int(x))


def ribbons(colors: list[RGB], x: float, floor_light: float = 0.16, sharp: float = 1.5) -> RGB:
    """Soft ribbons of light in a ring, one per color, with a dark valley between neighbors."""
    x = (x - floor(x)) * len(colors)
    i = floor(x + 0.5)
    c = colors[i % len(colors)]
    return full(c, floor_light + (1 - floor_light) * wave(x - i) ** sharp)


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


def front(t: float, z: Zone, every: float, cross: float) -> tuple[int, float, float]:
    """A front walks through the whole home every so often, there and then back.

    Returns the number of the last one that came by, how long ago that was, and
    how long ago the one before it came by.
    """
    k, age = cycle(t, z, every)
    way = z.route if k % 2 == 0 else 1 - z.route
    age -= cross * way
    if age < 0:
        k, age, way = k - 1, age + cross * way + every - cross * (1 - way), 1 - way
    return k, age, age + every + cross * (2 * way - 1)


def acts(t: float, z: Zone, seconds: float, blend: float, *parts) -> RGB:
    """Several parts that take turns and melt into each other."""
    k = floor(t / seconds)
    now = parts[k % len(parts)](t, z)
    left = (k + 1) * seconds - t
    return now if left > blend else mix(now, parts[(k + 1) % len(parts)](t, z), ease(1 - left / blend))


# the modes -------------------------------------------------------------------
_RED, _GREEN, _GOLD = rgb("ff1408", "08e428", "ff9a20")


def _procession(t: float, z: Zone) -> RGB:
    """A golden light walks through the home and turns every lamp it passes from red to green; the next one comes back and turns them red."""
    k, age, before = front(t, z, 7.5, 5)
    rise = 0.7 if z.tall else 1.3
    color = (_RED, _GREEN)[(k - (age < rise)) % 2]  # changes under the brightest gold
    old = tail(before - 0.4, 0.7, 3.5) * (1 - ease(age / 0.7))
    base = full(color, 0.4 + 0.52 * max(tail(age - 0.4, 0.7, 3.5), old))
    return mix(base, _GOLD, min(1.0, 1.1 * tail(age, rise, 0.8)))


def _garland(t: float, z: Zone) -> RGB:
    """Ribbons of red and green wind through the home from lamp to lamp, up one bar and down the other, with dark between them."""
    x = z.route * 1.7 - t / 8.5
    return over(ribbons([_RED, _GREEN], x, 0.13, 1.25), full(_GOLD, 0.24 * wave(2 * x + 0.5)))


def _answer(t: float, z: Zone) -> RGB:
    """Call and answer: every other lamp fills with light while its neighbors sink into the dark, and the colors change places."""
    odd = int(z.side < 0) if z.side else int(z.along * 5.3) % 2
    x = t / 7 + 0.5 * odd - 0.12 * z.along
    light = wave(x)
    if z.tall:
        light = ease((1.45 * light - z.up + 0.15) / 0.6)
    color = (_RED, _GREEN)[(floor(x + 0.5) + odd) % 2]  # changes in the dark
    return mix(full(color, 0.15 + 0.85 * light), _GOLD, 0.1 * light**4)


def christmas(t: float, z: Zone) -> RGB:
    """Red, green and gold in three acts that melt into each other.

    A golden procession that recolors the home as it walks through, a garland
    that winds from lamp to lamp, and lamps that call and answer each other.
    """
    return acts(t, z, 30, 5, _procession, _garland, _answer)


_FIRE = rgb("ffc058", "ff9028", "ff5c10", "f02c06", "a01204")
_EMBER = rgb("ff6a14", "ff8c2c", "ff5a10", "ff9a3c")


def fireside(t: float, z: Zone) -> RGB:
    """One hearth for the whole home: tall lamps are the flames, the others glow with them, and drafts pass from lamp to lamp.

    Now and then a log settles and a flare runs through every lamp.
    """
    late = t - (0 if z.alone else 1.3 * z.along)
    k, age = cycle(late, z, 15)
    flare = tail(age - 7 * rand(k + 0.7), 0.5, 2.4)
    draft = noise(late * 0.9, 3.0)  # everyone feels this one, a moment later the farther away
    beat = 0.5 * draft + 0.3 * noise(late * 1.7, 9.0) + 0.2 * noise(late * 3.4, z.seed + 6)
    beat = ease(1.35 * beat - 0.15)
    beat = min(1.0, beat + 0.5 * flare)
    if not z.tall:
        return full(mix(around(_EMBER, t / 11 - z.along * 0.4), _FIRE[0], 0.55 * flare), 0.36 + 0.64 * beat)
    lick = noise(z.up * 1.9 - t * 1.7, z.seed + 0.5)
    height = 0.3 + 0.75 * beat
    heat = 1 - ease((z.up - height + 0.35) / 0.85)
    return full(ramp(_FIRE, z.up * 0.8 + 0.3 * (0.6 - lick)), 0.2 + 0.8 * heat * (0.7 + 0.3 * lick))


_SEA = rgb("0a48ff", "00a0ff", "10e8e0", "20ffc0", "00b0ff", "1060ff")
_DEEP = rgb("0a20d8", "0868ff", "08bcf8", "30f8dc")
_FOAM = rgb("a8f4ff")[0]


def ocean(t: float, z: Zone) -> RGB:
    """One swell runs through the home: it climbs a tall lamp, crests in foam, moves on to the next lamp and leaves the last one in the dark.

    Between the bars of a pair it sloshes to and fro, and every so often a big
    wave runs through everything.
    """
    _, age = passing(t, z, 21, 3.0, 0.4)
    big = tail(age, 1.2, 1.8)
    place = 0.0 if z.alone else 5.6 * z.along
    if z.side > 0:
        place += pi - 0.95
    swell = 0.5 + 0.5 * sin(t * 1.05 - place + 0.3 * sin(t * 0.37))
    if not z.tall:
        c = ramp(_DEEP, 0.15 + 0.85 * swell)
        return full(mix(c, _SEA[3], 0.35 * big), 0.2 + 0.8 * max(swell**1.5, big))
    line = 0.1 + 0.76 * swell + 0.35 * big
    water = full(ramp(_DEEP, 1 - (line - z.up) / max(line, 0.3)), 0.74 + 0.26 * noise(t * 0.7 - z.up * 2, z.seed))
    c = mix(water, full(_DEEP[1], 0.24), ease((z.up - line) / 0.42 + 0.15))
    return over(c, full(_FOAM, 0.9 * spot(z, line, 0.16)))


_AURORA = rgb("20ff70", "10f0b8", "38a8ff", "8850ff", "f040d8", "5070ff")
_CURTAIN = rgb("28ff60", "14f8a0", "20d0e8", "6078ff", "b040ff", "f048d0")
_SURGE = rgb("b8ffd0")[0]


def northern_lights(t: float, z: Zone) -> RGB:
    """One curtain of light over the whole home, green at the foot and violet at the top. Bright folds drift from lamp to lamp, and now and then a surge sweeps through."""
    _, age = passing(t, z, 17, 3.4, 0.2)
    surge = tail(age, 1.3, 2.8)
    s = z.along * 2.6  # the fold that lights one lamp now lights the next one in a moment
    veil = ease(1.5 * noise(t * 0.36 - s, t * 0.05) - 0.25)
    if not z.tall:
        return full(around(_AURORA, t / 27 - z.along * 0.35), 0.2 + 0.75 * veil + 0.45 * surge)
    fold = noise(t * 0.21 + s, z.up * 0.9 + t * 0.12)
    reach = 0.25 + 0.95 * veil + 0.5 * surge
    drift = wave(z.up * 0.7 - t / 6.5 + s * 0.4)
    c = mix(ramp(_CURTAIN, z.up * 0.8 + (fold - 0.5) * 0.9 + 0.08), _SURGE, 0.4 * surge * (1 - z.up))
    return full(c, 0.2 + 0.8 * (1 - ease((z.up - reach + 0.25) / 0.8)) * (0.55 + 0.45 * drift))


_NIGHT = rgb("3028ff", "7030f0", "1c60f8", "a038e0")
_STAR, _TRAIL = rgb("fff4dc", "78a4ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A deep night sky. Every few seconds a star crosses the open space and falls through the tall lamps, first one bar, then the other; every fifth time a shower follows."""
    cloud = noise(t * 0.3 + z.up * 0.9, z.along * 2 + t * 0.12 + (z.seed if z.alone or z.side else 0))
    _, near = cycle(t, z, 7)
    shine = tail(near - 1.2, 1.0, 1.6)  # the whole sky brightens while a star is on its way
    out = full(around(_NIGHT, t / 30 - z.along * 0.3 + z.up * 0.22), 0.2 + 0.2 * cloud + 0.14 * shine)
    fall = 0.85 * (1 - z.up) if z.tall else 0
    for i in range(3):
        k, age = passing(t - 1.5 * i, z, 7, 3.4)
        if i and k % 5:
            continue
        e = tail(age - fall, 0.14 + 0.4 * z.gap if z.tall else 0.6, 0.45 + 0.7 * z.gap if z.tall else 1.2) * (1 - 0.15 * i) * (1 if z.tall else 0.8)
        out = over(out, full(mix(_TRAIL, _STAR, e * 1.6 - 0.35 if z.tall else 0.25), e))
    return out


_DUSK = rgb("ffc860", "ff9438", "ff5c48", "f83c90", "a848e0", "4c38d0")
_SUN = rgb("ffe08c", "ff6a1c")


def sunset(t: float, z: Zone) -> RGB:
    """The sun walks through the home, from the windows to the door and back. Lamps near it glow gold, those it has left turn rose and then violet.

    In the tall lamps it rises and sinks as it passes. One round takes a minute and a half.
    """
    if z.alone:
        near = 0.5 + 0.5 * cos(t * 2 * pi / 60)
    else:
        near = hill(z.along - (0.5 - 0.62 * cos(t * 2 * pi / 90)), 0.55)
    drift = wave(t / 10 - z.route * 1.4)
    if not z.tall:
        return full(ramp(_DUSK, 0.92 - 0.86 * near - 0.12 * drift), 0.36 + 0.52 * near + 0.12 * drift)
    low = 1 - near
    sky = full(ramp(_DUSK, 0.6 * low + z.up * 0.36 - 0.12 * (drift - 0.5)), 0.36 + 0.26 * near + 0.18 * drift)
    return over(sky, full(mix(_SUN[0], _SUN[1], low * 1.6), min(1.0, 1.6 * near) * spot(z, -0.35 + 1.15 * near, 0.28)))


_ICE = rgb("4c80ff", "6ca8ff", "7078ff", "58c0ff")
_SNOW = rgb("fffaf4")[0]


def snowfall(t: float, z: Zone) -> RGB:
    """Soft white drifts float down the tall lamps, never two at the same time, and pass from lamp to lamp over icy blue; now and then a gust whitens the whole home."""
    _, age = passing(t, z, 17, 2.4, 0.6)
    gust = tail(age, 0.9, 2.0)
    ice = around(_ICE, t / 23 - z.along * 0.4 + z.up * 0.2)
    if not z.tall:
        flake = wave(t / 6.5 - z.along * 1.1) ** 3
        return full(mix(ice, _SNOW, min(1.0, 0.9 * flake + 0.8 * gust)), 0.34 + 0.6 * max(flake, gust))
    x = t / 6.5 - (0 if z.alone else 1.1 * z.along) + (0.35 if z.side > 0 else 0)
    k = floor(x)
    sway = 0.06 * sin(t * 1.3 + z.seed)
    e = max(spot(z, 1.35 - 1.7 * (x - k) + sway, 0.24), 0.9 * gust)
    return over(full(ice, 0.42 + 0.14 * noise(t * 0.4 + z.up, z.seed)), full(mix(ice, _SNOW, e * 1.5), e))


_DISCO = rgb("ff1030", "ff8000", "ffe000", "10ff40", "00d0ff", "5030ff", "ff10d0")
_PAIRS = [rgb(a, b) for a, b in (("ff1060", "10d0ff"), ("ffb000", "7020ff"), ("10ff60", "ff20c0"), ("ff4000", "00b0ff"))]
BEAT = 0.56


def _pulse(t: float) -> float:
    return tail(t % BEAT, 0.12, 0.3)


def _rainbow(t: float, z: Zone) -> RGB:
    """One rainbow for the whole home races from lamp to lamp."""
    return full(around(_DISCO, z.route * 1.15 - t / 3.6), 0.74 + 0.26 * _pulse(t))


def _sweeps(t: float, z: Zone) -> RGB:
    """Color after color sweeps through the home, there and back, bright at the front."""
    k, age, before = front(t, z, 3 * BEAT, 1.35)
    old = full(around(_DISCO, (k - 1) * 0.345), 0.36 + 0.64 * tail(before, 0.16, 0.7))
    return mix(old, full(around(_DISCO, k * 0.345), 0.36 + 0.64 * tail(age, 0.16, 0.7)), ease(age / 0.2))


def _chase(t: float, z: Zone) -> RGB:
    """Two bright ribbons chase each other from lamp to lamp through the dark; their colors change as they go."""
    k = floor(t / (8 * BEAT))
    left = (k + 1) * 8 * BEAT - t
    x = z.route * 1.5 - t / 3
    now = ribbons(_PAIRS[k % 4], x, 0.08, 1.9)
    return now if left > 0.8 else mix(now, ribbons(_PAIRS[(k + 1) % 4], x, 0.08, 1.9), ease(1 - left / 0.8))


def party(t: float, z: Zone) -> RGB:
    """Three acts on one beat, each running through the whole home: a racing rainbow, sweeps of color, and ribbons that chase each other through the dark."""
    return acts(t, z, 28 * BEAT, 1.6, _rainbow, _sweeps, _chase)


_CLOUD = rgb("4058ff", "7a50ff", "3c78ff")
_BOLT, _AFTER = rgb("eaf0ff", "a078ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """Dark clouds roll by. Lightning strikes somewhere in the home, runs down the tall lamps, jumps from one bar to the other and leaves a violet afterglow.

    The lamps farther away light up later and less, and distant lightning
    glows behind the clouds in between.
    """
    roll = noise(t * 0.5 - z.along * 1.5 + z.up * 1.1, z.seed if z.alone else 2.5)
    out = full(around(_CLOUD, t / 16 - z.along * 0.4 + z.up * 0.2), 0.16 + 0.36 * roll)
    k, age = cycle(t, z, 9)
    far = 0.25 if z.alone else abs(z.along - rand(k * 7.7 + 2))
    if z.side and (rand(k * 5.9) > 0.5) == (z.side > 0):
        far += 0.7
    age -= 1 + 4.5 * rand(k + 0.3) + 0.18 * far + (0.12 * (1 - z.up) if z.tall else 0)
    if age > 0:
        near = 1 - 0.4 * min(far, 1.3)
        flash = min(1.0, tail(age, 0.06, 0.2) + 0.95 * tail(age - 0.45, 0.06, 0.6))
        out = over(out, full(_BOLT, near * flash), full(_AFTER, 0.7 * near * tail(age - 0.45, 0.25, 2.0)))
    k, age = cycle(t, z, 6.4, 0.5)
    behind = tail(age - 2.5 * rand(k * 2.1), 0.25, 0.6) * hill(z.along - rand(k * 4.4 + 1), 0.45)
    return over(out, full(_AFTER, 0.55 * behind))


_SHELL = rgb("ff2030", "ff9a18", "20ff58", "00d8ff", "3860ff", "f028f0")  # neighbors blend without going gray
_FUSE, _DARK = rgb("ffc060", "4040ff")


def _shell(age: float, k: int, i: int, z: Zone) -> RGB:
    """One rocket and its burst, age seconds after it was lit."""
    pick = int(rand(k * 1.9 + i * 4.3 + 0.1) * 6)
    one, two = _SHELL[pick % 6], _SHELL[(pick + 1) % 6]
    stage = int(rand(k * 2.7 + i * 1.9) * 3)  # who sends it up: a lamp of its own, the first bar or the second
    if z.alone:
        far = 0.0
    else:
        far = abs(z.along - (0.0, 0.76, 0.93)[stage]) if not z.side else 0.0 if stage == (1 if z.side < 0 else 2) else 0.35
    if age < 1.45:
        mine = z.tall and far < 0.1
        return full(_FUSE, 0.8 * spot(z, age / 1.25 - 0.05, 0.18)) if mine else (0.0, 0.0, 0.0)
    late = age - 1.45 - 1.3 * far - (0.5 * (1 - z.up) if z.tall else 0)
    color = mix(one, two, 1.3 * far + (0.6 * (1 - z.up) if z.tall else 0))
    return full(color, (1 - 0.35 * far) * tail(late, 0.18, 1.9))


def fireworks(t: float, z: Zone) -> RGB:
    """A rocket climbs one of the tall lamps and bursts, and its light spreads through the home, changing color as it goes; every fifth volley is a finale from all sides."""
    span = 6.2
    k, age = cycle(t, z, span)
    out = full(_DARK, 0.16)
    for n in (0, 1):  # this volley, and what is left of the one before
        for i in range(4 if (k - n) % 5 == 4 else 1):
            old = age + n * span - i * 0.95
            if 0 < old < 10:
                out = over(out, _shell(old, k - n, i, z))
    return out


_SIGNS = [rgb(a, b) for a, b in (("ff10a0", "10dcff"), ("ff5020", "9028ff"), ("a030ff", "10ff9c"), ("ff1070", "3868ff"))]


def neon(t: float, z: Zone) -> RGB:
    """Two glowing colors run through the home like one long tube, with a dark edge between them; every so often a new pair of colors sweeps in."""
    turn = t / 16 - z.route * 0.3
    k = floor(turn)
    x = ease((turn - k - 0.86) / 0.14)
    y = z.route * 1.5 - t / 7
    return mix(ribbons(_SIGNS[k % 4], y, 0.3, 0.8), ribbons(_SIGNS[(k + 1) % 4], y, 0.3, 0.8), x)


_WAX = rgb("ff3010", "ff8018", "ff4828", "ff2070", "d828c8", "ff2850")
_OILS = rgb("a020c0", "d01870", "5030d0", "b83010")
_BLOBS = rgb("ff5818", "ff9420", "ff30b0", "ffb828")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Big glowing blobs rise and sink in colored oil. When one sinks in a lamp, the next lamp lights up, and the hue wanders through the home."""
    hue = t / 150 - z.along * 0.3
    x = t * 0.55 - (0 if z.alone else z.along * 4.6) - (1.6 if z.side > 0 else 0)
    if not z.tall:
        glow = 0.5 + 0.5 * sin(x)
        return full(mix(around(_OILS, hue), around(_BLOBS, hue), ease(glow * 1.2)), 0.34 + 0.6 * glow)
    e = spot(z, 0.5 + 0.6 * sin(x), 0.26) + 0.8 * spot(z, 0.5 - 0.6 * sin(x * 0.62 + 1), 0.24)
    return over(full(around(_OILS, hue), 0.36 + 0.08 * sin(t * 0.5 + z.up * 3)), full(around(_BLOBS, hue), min(e, 1.0)))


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
# how long a bulb that fades by itself takes over each fade, in seconds
FADES = {
    "Northern lights": 1.0, "Fireside": 0.6, "Ocean": 0.7, "Christmas": 0.7, "Shooting stars": 0.5, "Sunset": 1.8,
    "Snowfall": 0.7, "Party": 0.56, "Thunderstorm": 0.5, "Fireworks": 0.5, "Neon": 0.7, "Lava lamp": 1.3,
}
# faster than this, a mode would flash too often to be safe for everyone
FASTEST = {"Party": 1.6, "Thunderstorm": 1.8, "Fireworks": 2.0}


def look(mode: str, t: float, zone: Zone) -> RGB:
    """The color of one zone, 0 to 1."""
    r, g, b = MODES[mode](t, zone)
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0))

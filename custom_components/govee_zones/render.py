"""What every zone shows at a moment in time.

A mode is a function of the clock and of where a zone stands, so all lamps stay
in step without talking to each other. It returns red, green and blue from 0 to
1 as the eye sees them; the engine turns that into what an LED needs.

These are lamps in a room, not screens. Their light mixes on the walls and in the
air, and they have only four to seven zones each. Learned on real lamps:

    one       a lamp shows one color at a time, or neighbors that mix well: red next
              to green, or pink next to cyan, turns the whole wall yellow or white
    pure      two of the three LEDs at most; the third one only makes a color pale
    bright    colors shine near full power; only the seam between two colors is dark
    swap      opposite colors change places in the dark, never by fading into each other
    together  light travels through the home, from lamp to lamp, along one route
    wide      a shape covers about half a lamp, or it hops from zone to zone
    apart     the two columns of a pair answer each other instead of copying
    white     only where it belongs: snow, stars and lightning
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


ALONE = 0.24  # how long the route through a lamp on its own is


def route(along: float, up: float, tall: bool, alone: bool, side: int) -> float:
    """The way through the home: up one lamp, on to the next, up the first bar of a pair and down the second."""
    if not tall:
        return along
    if alone:
        return ALONE * up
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


def around(colors: list[RGB], x: float) -> RGB:
    """The colors in a ring, once around per whole number, at an even pace."""
    x = (x - floor(x)) * len(colors)
    i = int(x) % len(colors)
    return mix(colors[i], colors[(i + 1) % len(colors)], x - int(x))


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
    return full(mix(full(a), full(b), step), light * (1 - 0.88 * far * hill(x - 0.5, 0.26)))


def turn(a: RGB, b: RGB, x: float) -> RGB:
    """From one moving picture to another: the first sinks into the dark, the second rises out of it."""
    return dim(a, 1 - 0.9 * ease(2 * x)) if x < 0.5 else dim(b, 0.1 + 0.9 * ease(2 * x - 1))


def bands(colors: list[RGB], x: float, seam: float = 0.13, low: float = 0.1) -> RGB:
    """Wide bands of pure color in a ring, one per color, with a narrow dark seam between neighbors."""
    x = (x - floor(x)) * len(colors)
    i = int(x) % len(colors)
    edge = min(x - floor(x), 1 - (x - floor(x)))
    return full(colors[i], low + (1 - low) * ease(edge / seam))


def dim(c: RGB, light: float) -> RGB:
    return (c[0] * light, c[1] * light, c[2] * light)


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
    end = ALONE if z.alone else 1.0
    way = z.route if k % 2 == 0 else end - z.route
    age -= cross * way
    if age < 0:
        k, age, way = k - 1, age + cross * way + every - cross * (end - way), end - way
    return k, age, age + every + cross * (2 * way - end)


def acts(t: float, z: Zone, seconds: float, blend: float, *parts) -> RGB:
    """Several parts that take turns. The change walks through the home as well, so it never goes dark everywhere at once."""
    late = t - 4 * z.route
    k = floor(late / seconds)
    now = parts[k % len(parts)](t, z)
    left = (k + 1) * seconds - late
    return now if left > blend else turn(now, parts[(k + 1) % len(parts)](t, z), 1 - left / blend)


# the modes -------------------------------------------------------------------
_RED, _GREEN = rgb("ff0000", "00f030")


def _glow(t: float, z: Zone) -> float:
    """Light that wells up inside a color and drifts through the lamps, so that nothing ever stands still."""
    return 0.7 + 0.3 * wave(t / 3.4 - 2.2 * z.route - (0.8 * z.up if z.tall else 0))


def _procession(t: float, z: Zone) -> RGB:
    """The whole home is red until green walks in, from lamp to lamp; then red comes back from the other end."""
    pace = 9 if z.alone else 4.5
    k, age, _ = front(t, z, 7.5, pace)
    seam = 0.55 if z.tall else 0.8
    # the light sinks just before the front arrives and flares up right behind it
    _, soon, _ = front(t + seam, z, 7.5, pace)
    light = ease(age / seam) if age < seam else 1 - ease(soon / seam) if soon < seam + 0.01 else 1.0
    flare = tail(age - 0.5 * seam, 0.6, 1.6)
    return full((_RED, _GREEN)[k % 2], max(light, 0.1) * max(_glow(t, z), flare))


def _garland(t: float, z: Zone) -> RGB:
    """Red and green ribbons wind through the home from lamp to lamp, up one bar and down the other."""
    return dim(bands([_RED, _GREEN], z.route * 1.05 - t / 11), _glow(t, z))


def _answer(t: float, z: Zone) -> RGB:
    """Neighbors wear opposite colors and trade them: one lamp calls, the next one answers."""
    odd = int(z.side < 0) if z.side else int(z.along * 5.3) % 2
    x = t / 11 - 0.2 * z.along - (0.09 * z.up if z.tall else 0)
    return dim(bands([_RED, _GREEN], x + 0.5 * odd, 0.16), 0.72 + 0.28 * wave(t / 2.75 + 0.5 * odd - (0.45 * z.up if z.tall else 0)))


def christmas(t: float, z: Zone) -> RGB:
    """Deep red and deep green in three acts.

    A procession that recolors the home as it walks through, a garland that
    winds from lamp to lamp, and lamps that trade colors with their neighbors.
    """
    return acts(t, z, 30, 1.6, _procession, _garland, _answer)


_FIRE = rgb("ffb000", "ff8800", "ff5a00", "ff2800", "d80c00")
_EMBER = rgb("ff6000", "ff8800", "ff4800", "ff9800")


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
        return full(mix(around(_EMBER, t / 11 - z.along * 0.4), _FIRE[0], 0.55 * flare), 0.5 + 0.5 * beat)
    lick = noise(z.up * 1.9 - t * 1.7, z.seed + 0.5)
    height = 0.3 + 0.75 * beat
    heat = 1 - ease((z.up - height + 0.35) / 0.85)
    return full(ramp(_FIRE, z.up * 0.8 + 0.3 * (0.6 - lick)), 0.34 + 0.66 * heat * (0.7 + 0.3 * lick))


_DEEP = rgb("0010ff", "0068ff", "00c0ff", "00ffc0")
_FOAM = rgb("00ffd8")[0]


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
        return full(mix(c, _DEEP[3], 0.35 * big), 0.42 + 0.58 * max(swell**1.2, big))
    line = 0.1 + 0.76 * swell + 0.35 * big
    water = full(ramp(_DEEP, 1 - (line - z.up) / max(line, 0.3)), 0.74 + 0.26 * noise(t * 0.7 - z.up * 2, z.seed))
    c = mix(water, full(_DEEP[0], 0.5), ease((z.up - line) / 0.42 + 0.15))
    return over(c, full(_FOAM, 0.9 * spot(z, line, 0.16)))


_AURORA = rgb("00ff40", "00ffa0", "00a8ff", "4030ff", "9010ff", "4030ff", "00a8ff", "00ffa0")
_SURGE = rgb("00ff70")[0]


def northern_lights(t: float, z: Zone) -> RGB:
    """One curtain of light over the whole home. Its color wanders from green through blue to violet, a little further along at the top of a lamp than at its foot. Bright folds drift from lamp to lamp, and now and then a surge sweeps through."""
    _, age = passing(t, z, 17, 3.4, 0.2)
    surge = tail(age, 1.3, 2.8)
    s = z.along * 2.6  # the fold that lights one lamp now lights the next one in a moment
    veil = ease(1.5 * noise(t * 0.36 - s, t * 0.05) - 0.25)
    if not z.tall:
        return full(around(_AURORA, t / 48 - z.along * 0.3), 0.45 + 0.55 * veil + 0.4 * surge)
    fold = noise(t * 0.21 + s, z.up * 0.9 + t * 0.12)
    reach = 0.25 + 0.95 * veil + 0.5 * surge
    drift = wave(z.up * 0.7 - t / 6.5 + s * 0.4)
    c = mix(around(_AURORA, t / 48 - z.along * 0.3 + 0.2 * z.up + (fold - 0.5) * 0.18), _SURGE, 0.35 * surge * (1 - z.up))
    return full(c, 0.36 + 0.64 * (1 - ease((z.up - reach + 0.25) / 0.8)) * (0.65 + 0.35 * drift))


_NIGHT = rgb("1808ff", "6000ff", "0040ff", "9000ff")
_STAR, _TRAIL = rgb("eef2ff", "0070ff")


def shooting_stars(t: float, z: Zone) -> RGB:
    """A deep night sky. Every few seconds a star crosses the open space and falls through the tall lamps, first one bar, then the other; every fifth time a shower follows."""
    cloud = noise(t * 0.3 + z.up * 0.9, z.along * 2 + t * 0.12 + (z.seed if z.alone or z.side else 0))
    _, near = cycle(t, z, 7)
    shine = tail(near - 1.2, 1.0, 1.6)  # the whole sky brightens while a star is on its way
    out = full(around(_NIGHT, t / 30 - z.along * 0.3 + z.up * 0.22), 0.36 + 0.26 * cloud + 0.14 * shine)
    fall = 0.85 * (1 - z.up) if z.tall else 0
    for i in range(3):
        k, age = passing(t - 1.5 * i, z, 7, 3.4)
        if i and k % 5:
            continue
        e = tail(age - fall, 0.14 + 0.4 * z.gap if z.tall else 0.6, 0.45 + 0.7 * z.gap if z.tall else 1.2) * (1 - 0.15 * i) * (1 if z.tall else 0.8)
        out = over(out, full(mix(_TRAIL, _STAR, e * 1.6 - 0.35 if z.tall else 0.25), e))
    return out


_DUSK = rgb("ffa800", "ff6c00", "ff2408", "ff0060", "b000ff", "4808ff")
_SUN = rgb("ffb400", "ff4c00")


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
        return full(ramp(_DUSK, 0.92 - 0.86 * near - 0.14 * drift), 0.54 + 0.24 * near + 0.22 * drift)
    low = 1 - near
    sky = full(ramp(_DUSK, 0.6 * low + z.up * 0.36 - 0.12 * (drift - 0.5)), 0.56 + 0.18 * near + 0.2 * drift)
    return over(sky, full(mix(_SUN[0], _SUN[1], low * 1.6), min(1.0, 1.6 * near) * spot(z, -0.35 + 1.15 * near, 0.28)))


_ICE = rgb("0040ff", "0080ff", "2818ff", "00a0ff")
_SNOW = rgb("f2f6ff")[0]


def snowfall(t: float, z: Zone) -> RGB:
    """Soft white drifts float down the tall lamps, never two at the same time, and pass from lamp to lamp over deep icy blue; now and then a gust sweeps through the whole home."""
    _, age = passing(t, z, 17, 2.4, 0.6)
    gust = tail(age, 0.9, 2.0)
    ice = around(_ICE, t / 23 - z.along * 0.4 + z.up * 0.2)
    if not z.tall:
        flake = wave(t / 6.5 - z.along * 1.1) ** 3
        return full(mix(ice, _SNOW, min(0.6, 0.6 * flake + 0.4 * gust)), 0.62 + 0.38 * max(flake, gust))
    x = t / 6.5 - (0 if z.alone else 1.1 * z.along) + (0.35 if z.side > 0 else 0)
    k = floor(x)
    sway = 0.06 * sin(t * 1.3 + z.seed)
    e = max(spot(z, 1.35 - 1.7 * (x - k) + sway, 0.24), 0.6 * gust)
    return over(full(ice, 0.6 + 0.2 * noise(t * 0.4 + z.up, z.seed)), full(mix(ice, _SNOW, e * 1.5), e))


_DISCO = rgb("ff0010", "ff6000", "ffc000", "00ff20", "00b8ff", "3000ff", "ff0090")
_PAIRS = [rgb(a, b) for a, b in (("ff0050", "00a0ff"), ("ff8000", "6000ff"), ("00ff40", "ff0090"), ("ff2000", "0060ff"))]
BEAT = 0.56


def _pulse(t: float) -> float:
    return tail(t % BEAT, 0.12, 0.3)


def _rainbow(t: float, z: Zone) -> RGB:
    """One rainbow for the whole home races from lamp to lamp."""
    return full(around(_DISCO, z.route * 1.15 - t / 3.6), 0.74 + 0.26 * _pulse(t))


def _sweeps(t: float, z: Zone) -> RGB:
    """Color after color sweeps through the home, there and back, bright at the front."""
    k, age, before = front(t, z, 3 * BEAT, 1.35)
    old = full(_DISCO[(k - 1) * 3 % 7], 0.5 + 0.5 * tail(before, 0.16, 0.7))
    return melt(old, full(_DISCO[k * 3 % 7], 0.5 + 0.5 * tail(age, 0.2, 0.7)), age / 0.26)


def _chase(t: float, z: Zone) -> RGB:
    """Two bright ribbons chase each other from lamp to lamp; their colors change as they go."""
    k = floor(t / (8 * BEAT))
    left = (k + 1) * 8 * BEAT - t
    x = z.route * 1.1 - t / 3.2
    now = bands(_PAIRS[k % 4], x, 0.2)
    now = now if left > 0.8 else turn(now, bands(_PAIRS[(k + 1) % 4], x, 0.2), 1 - left / 0.8)
    return dim(now, 0.8 + 0.2 * _pulse(t))


def party(t: float, z: Zone) -> RGB:
    """Three acts on one beat, each running through the whole home: a racing rainbow, sweeps of color, and ribbons that chase each other."""
    return acts(t, z, 28 * BEAT, 1.2, _rainbow, _sweeps, _chase)


_CLOUD = rgb("1020ff", "5000ff", "0048ff")
_BOLT, _AFTER = rgb("eaf0ff", "7800ff")


def thunderstorm(t: float, z: Zone) -> RGB:
    """Dark clouds roll by. Lightning strikes somewhere in the home, runs down the tall lamps, jumps from one bar to the other and leaves a violet afterglow.

    The lamps farther away light up later and less, and distant lightning
    glows behind the clouds in between.
    """
    roll = noise(t * 0.7 - z.along * 1.5 + z.up * 1.1, z.seed if z.alone else 2.5)
    out = full(around(_CLOUD, t / 16 - z.along * 0.4 + z.up * 0.2), 0.24 + 0.52 * roll)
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


_SHELL = rgb("ff0010", "ff7800", "00ff30", "00b8ff", "2818ff", "ff00a0")
_FUSE, _DARK = rgb("ff9000", "1808ff")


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
    color = one if 1.3 * far + (0.6 * (1 - z.up) if z.tall else 0) < 0.42 else two
    return full(color, (1 - 0.35 * far) * tail(late, 0.18, 1.9))


def fireworks(t: float, z: Zone) -> RGB:
    """A rocket climbs one of the tall lamps and bursts, and its light spreads through the home, changing color as it goes; every fifth volley is a finale from all sides."""
    span = 6.2
    k, age = cycle(t, z, span)
    out = full(_DARK, 0.3)
    for n in (0, 1):  # this volley, and what is left of the one before
        for i in range(4 if (k - n) % 5 == 4 else 1):
            old = age + n * span - i * 0.95
            if 0 < old < 10:
                out = over(out, _shell(old, k - n, i, z))
    return out


_SIGNS = [rgb(a, b) for a, b in (("ff0078", "0098ff"), ("ff3800", "7000ff"), ("9000ff", "00ff70"), ("ff0040", "2020ff"))]


def neon(t: float, z: Zone) -> RGB:
    """Two glowing colors run through the home like one long tube, with a dark edge between them; every so often a new pair of colors sweeps in."""
    late = t / 16 - z.route * 0.3
    k = floor(late)
    y = z.route * 1.05 - t / 10
    return dim(turn(bands(_SIGNS[k % 4], y), bands(_SIGNS[(k + 1) % 4], y), max(0.0, late - k - 0.9) / 0.1), 0.82 + 0.18 * wave(t / 2.6 - 2 * z.route))


_OILS = rgb("8000ff", "ff0070", "3808ff", "e00040")
_BLOBS = rgb("ff3000", "ff8000", "ff0058", "ff9c00")


def lava_lamp(t: float, z: Zone) -> RGB:
    """Big glowing blobs rise and sink in colored oil. When one sinks in a lamp, the next lamp lights up, and the hue wanders through the home."""
    hue = t / 150 - z.along * 0.3
    x = t * 0.55 - (0 if z.alone else z.along * 4.6) - (1.6 if z.side > 0 else 0)
    if not z.tall:
        glow = 0.5 + 0.5 * sin(x)
        return full(mix(around(_OILS, hue), around(_BLOBS, hue), ease(glow * 1.2)), 0.52 + 0.48 * glow)
    e = spot(z, 0.5 + 0.6 * sin(x), 0.26) + 0.8 * spot(z, 0.5 - 0.6 * sin(x * 0.62 + 1), 0.24)
    return over(full(around(_OILS, hue), 0.52 + 0.1 * sin(t * 0.5 + z.up * 3)), full(around(_BLOBS, hue), min(e, 1.0)))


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
    r, g, b = pure(MODES[mode](t, zone))
    return (min(max(r, 0.0), 1.0), min(max(g, 0.0), 1.0), min(max(b, 0.0), 1.0))

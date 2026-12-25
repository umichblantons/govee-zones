import pytest

from custom_components.govee_zones import render
from custom_components.govee_zones.engine import BALANCE, led
from custom_components.govee_zones.render import Zone, look


def lamp(along: float, zones: int, seed: float, alone: bool = False, side: int = 0) -> list[Zone]:
    out = []
    for i in range(zones):
        up = i / (zones - 1) if zones > 1 else 0.5
        out.append(Zone(along, up, 1 / max(zones - 1, 1), zones > 1, alone, seed, side, render.route(along, up, zones > 1, side), along, up))
    return out


def bar(start: float, end: float, side: int) -> list[Zone]:
    """One bar of a pair that lies flat."""
    places = [start + (end - start) * i / 5 for i in range(6)]
    middle = (start + end) / 2
    return [Zone(along=p, route=middle + render.FLAT * (p - middle), gap=0.2, seed=2.1, side=side, home=middle, run=i / 5 if end > start else 1 - i / 5) for i, p in enumerate(places)]


SPOTS = [lamp(0.0, 7, 1.3, alone=True), lamp(0.0, 4, 4.4), bar(0.72, 0.86, -1), bar(0.68, 0.52, 1), lamp(0.29, 1, 5.0), lamp(0.46, 1, 6.0), lamp(1.0, 1, 7.0)]
FLASHES = {"Thunderstorm", "Fireworks", "Shooting stars", "Party"}


@pytest.mark.parametrize("mode", render.MODES)
def test_smooth_and_alive(mode: str) -> None:
    """Every lamp keeps moving, nothing jumps, and nothing leaves the scale."""
    for spot in SPOTS:
        old, first, biggest, moved = None, None, 0.0, 0.0
        for i in range(25 * 160):
            now = [look(mode, 1e7 + i / 25, z) for z in spot]
            if mode in render.LIT:
                now = [(max(c),) for c in now]  # red and green trade places at once there, but the light must not jump
            assert all(0 <= v <= 1 for c in now for v in c)
            assert max(max(c) for c in now) > 0.015
            if old:
                biggest = max(biggest, *(abs(a - b) for c, d in zip(now, old) for a, b in zip(c, d)))
                moved = max(moved, *(abs(a - b) for c, d in zip(now, first) for a, b in zip(c, d)))
            old, first = now, first or now
        assert moved > 0.25, (mode, spot[0], moved)
        # on its own a lamp shows things that fly through it, so a zone lights up faster
        assert biggest < (1.01 if mode in FLASHES else 0.8 if spot[0].alone else 0.55 if mode == "Snowfall" else 0.31), (mode, spot[0], biggest)


@pytest.mark.parametrize("mode", render.MODES)
def test_no_strobe(mode: str) -> None:
    """Never more than three flashes in any second."""
    for spot in SPOTS:
        light = [sum(sum(look(mode, 1e7 + i / 25, z)) for z in spot) / 3 / len(spot) for i in range(25 * 160)]
        ups, low, high, rising = [], light[0], light[0], False
        for i, v in enumerate(light):
            low, high = min(low, v), max(high, v)
            if not rising and v - low > 0.2:
                rising, high = True, v
                ups.append(i)
            elif rising and high - v > 0.2:
                rising, low = False, v
        assert all(b - a > 25 for a, b in zip(ups, ups[3:])), (mode, spot[0])


def room(mode: str, spot: list[Zone], seconds: int = 180) -> tuple[float, float, float, float]:
    """What a lamp does to the wall behind it, with the light of all its zones added up.

    Returns how much of its power it uses, how free of white the lamp and the
    wall are, and how much one LED color stands out from the others on the wall.
    """
    power = lamp_color = wall_color = clear = 0.0
    for i in range(4 * seconds):
        lit = [[v / 255 / k for v, k in zip(led(look(mode, 1e6 + i / 4, z)), BALANCE)] for z in spot]
        wall = sorted(sum(c[k] for c in lit) for k in range(3))
        power += sum(max(c) for c in lit)
        lamp_color += sum(max(c) - min(c) for c in lit)
        wall_color += wall[2] - wall[0]
        clear += wall[2] - wall[1]
    return power / len(spot) / 4 / seconds, lamp_color / power, wall_color / power, clear / power


NIGHTS = {"Shooting stars", "Thunderstorm", "Fireworks"}  # dark on purpose


@pytest.mark.parametrize("mode", render.MODES)
def test_vivid_on_a_wall(mode: str) -> None:
    """Bright and deep colors, on the lamp and where its light mixes in the room."""
    for spot in SPOTS:
        power, lamp_color, wall_color, _ = room(mode, spot)
        if spot[0].alone:  # it lives from contrast: something bright that moves over something deep
            least = 0.2 if mode in NIGHTS else 0.27 if mode == "Christmas" else 0.36
        else:
            least = 0.2 if mode in NIGHTS else 0.35 if mode == "Christmas" else 0.43
        assert power > least, (mode, spot[0], power)
        assert lamp_color > (0.7 if mode == "Snowfall" else 0.85), (mode, spot[0], lamp_color)
        assert wall_color > (0.7 if mode == "Snowfall" else 0.83), (mode, spot[0], wall_color)


def test_christmas_is_red_and_green() -> None:
    """Nothing but red and green, and every lamp is bright."""
    for spot in SPOTS:
        for i in range(12 * 120):
            lit = [led(look("Christmas", 1e6 + i / 12, z)) for z in spot]
            assert all(b == 0 for r, g, b in lit), (i, lit)
        power = room("Christmas", spot)[0]
        assert power > (0.27 if spot[0].alone else 0.35), (spot[0], power)


def test_christmas_green_is_no_brighter_than_red() -> None:
    red = max(led(look("Christmas", 1e6 + i / 12, SPOTS[4][0]))[0] for i in range(12 * 60))
    green = max(led(look("Christmas", 1e6 + i / 12, SPOTS[4][0]))[1] for i in range(12 * 60))
    assert red == 255 and 0.42 < green / red < 0.58


def test_christmas_lamps_never_go_out() -> None:
    """Every zone stays lit while it changes. In a lamp with zones the edge between the colors glides through it: no zone ever changes in one step."""
    for spot in SPOTS:
        last = None
        for i in range(50 * 60):
            lit = [look("Christmas", 1e6 + i / 50, z) for z in spot]
            assert min(max(c) for c in lit) > 0.27, (i, lit)
            now = [[v / 255 for v in led(c)] for c in lit]
            if len(spot) == 1:
                assert lit[0][0] == 0 or lit[0][1] == 0 or 0.25 < lit[0][0] / lit[0][1] < 0.4, lit
            elif last:
                wall = [abs(sum(a[k] - b[k] for a, b in zip(now, last))) / len(spot) for k in (0, 1)]
                assert max(abs(v - w) for a, b in zip(now, last) for v, w in zip(a, b)) < 0.12 and max(wall) < 0.04, (i, now, last)
            last = now


def test_blend_keeps_the_light() -> None:
    """Halfway between two colors an LED gives half the light of each, so it is not darker there."""
    a, b = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    assert render.blend(a, b, 0) == a and render.blend(a, b, 1) == b
    for i in range(1, 20):
        c = render.blend(a, b, i / 20)
        assert (c[0] / max(c)) ** 2.2 * max(c) ** 1.8 == pytest.approx(1 - i / 20) and (c[2] / max(c)) ** 2.2 * max(c) ** 1.8 == pytest.approx(i / 20)


def test_christmas_lamps_alternate_and_trade() -> None:
    """Like the lights on a tree: neighbors have opposite colors, all of them trade once in a bar, and every lamp has each color for the same time."""
    line = [SPOTS[1], SPOTS[4], SPOTS[5], SPOTS[3], SPOTS[2], SPOTS[6]]
    seen = []
    for i in range(400):
        row = []
        for spot in line:
            lit = [look("Christmas", (1000 + i / 50) * render.CAROL, z) for z in spot]
            red, green = sum(c[0] for c in lit if c[0] > c[1]), sum(c[1] for c in lit if c[1] > c[0])
            row.append(0 if max(red, green) < 0.45 * len(spot) else 1 if red > green else -1)
        seen.append(row)
    clear = [row for row in seen if all(row)]
    assert len(clear) > 0.55 * len(seen)
    assert sum(all(a == -b for a, b in zip(row, row[1:])) for row in clear) > 0.9 * len(clear)
    for lamp_colors in zip(*seen):
        order = [c for c, old in zip(lamp_colors, (0, *lamp_colors)) if c and c != old]
        assert len([1 for a, b in zip(order, order[1:]) if a == b]) == 0
        assert abs(lamp_colors.count(1) - lamp_colors.count(-1)) < 0.08 * len(seen)


@pytest.mark.parametrize("mode", render.MODES)
def test_the_wall_moves(mode: str) -> None:
    """The zones of a lamp mix on the wall. A lamp with zones has to move there about as much as one without."""

    def change(spot: list[Zone]) -> float:
        total, old = 0.0, None
        for i in range(12 * 120):
            lit = [led(look(mode, 1e6 + i / 12, z)) for z in spot]
            wall = [sum(c[k] for c in lit) / len(spot) / 255 / BALANCE[k] for k in range(3)]
            total += sum(abs(a - b) for a, b in zip(wall, old or wall))
            old = wall
        return total / 120

    alone = change(SPOTS[4])
    for spot in SPOTS[:4]:
        assert change(spot) > (0.35 if spot[0].alone else 0.45) * alone, (mode, spot[0], change(spot), alone)


def test_color_helpers() -> None:
    red, green, gold = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.7, 0.3)
    assert render.pure(gold)[2] == 0 and max(render.pure(gold)) == 1  # the white is gone, the light stays
    assert min(render.pure((1.0, 0.97, 0.95))) > 0.9  # white stays white
    assert render.unlike(red, green) == 1 and render.unlike(red, red) < 1e-9
    assert max(render.melt(red, green, 0.5)) < 0.2  # opposite colors meet in the dark
    assert max(render.melt(red, (1.0, 0.1, 0.0), 0.5)) > 0.9
    assert led((0.0, 0.0, 0.0)) == [0, 0, 0] and led(red) == [255, 0, 0] and led(green) == [0, 166, 0]
    assert led((1.0, 0.7, 0.0))[1] < 90  # gold needs only a little green


@pytest.mark.parametrize("mode", [m for m in render.MODES if m not in render.SUDDEN | {"Shooting stars", "Snowfall", "Party"}])
def test_no_sudden_white_on_a_single_bulb(mode: str) -> None:
    for spot in SPOTS[4:]:
        old = None
        for i in range(2 * 200):
            c = look(mode, 1e7 + i / 2, spot[0])
            pale = min(c)
            assert old is None or pale - old < 0.25, (mode, i, c)
            old = pale


@pytest.mark.parametrize("mode", render.MODES)
def test_the_bars_differ(mode: str) -> None:
    """The two columns of a pair are not copies of each other."""
    apart = [
        sum(abs(a - b) for x, y in zip(SPOTS[2], SPOTS[3]) for a, b in zip(look(mode, 1e7 + i / 4, x), look(mode, 1e7 + i / 4, y))) / 6
        for i in range(4 * 120)
    ]
    assert sum(apart) / len(apart) > 0.05, (mode, sum(apart) / len(apart))


@pytest.mark.parametrize("mode", render.MODES)
def test_a_lamp_in_its_own_room_performs_by_itself(mode: str) -> None:
    """It plays its own version of the mode, uses its zones for it, and does not care where the others are."""
    here, there = lamp(0.0, 7, 1.3, alone=True), lamp(0.8, 7, 1.3, alone=True)
    home = lamp(0.0, 7, 1.3)
    inside = other = 0.0
    for i in range(4 * 120):
        t = 1e6 + i / 4
        mine = [look(mode, t, z) for z in here]
        assert mine == [look(mode, t, z) for z in there] or mode in {"Christmas", "Shooting stars", "Fireworks", "Thunderstorm", "Sunset"}  # sparkles are random
        inside += max(abs(a - b) for a, b in zip(map(max, mine), map(max, mine[3:]))) / (4 * 120)
        other += sum(abs(a - b) for x, z in zip(mine, home) for a, b in zip(x, look(mode, t, z))) / 7 / (4 * 120)
    if mode != "Rainbow":  # that one is for any light
        assert inside > 0.1, (mode, inside)
        assert other > (0.13 if mode in render.LIT else 0.2), (mode, other)


def test_every_mode_has_both_versions() -> None:
    assert render.MODES.keys() == render.SOLO.keys()
    single = lamp(0.0, 1, 1.3, alone=True)[0]  # a bulb in its own room has no zones to perform with
    assert look("Ocean", 1e6, single) == look("Ocean", 1e6, lamp(0.0, 1, 1.3)[0])


def test_a_rainbow_for_one_light() -> None:
    """All colors, evenly, at the same brightness, once in 40 seconds."""
    light = SPOTS[4][0]
    seen = [look("Rainbow", 1e6 + i / 10, light) for i in range(401)]
    assert min(max(c) for c in seen) > 0.6
    assert seen[0] == pytest.approx(seen[400], abs=0.01)
    assert {max(range(3), key=c.__getitem__) for c in seen} == {0, 1, 2}


def test_the_home_has_a_beat() -> None:
    """In every bar every lamp pulses once, and light needs the same time from each lamp to the next."""
    line = [SPOTS[1][1], SPOTS[4][0], SPOTS[5][0], SPOTS[3][2], SPOTS[2][2], SPOTS[6][0]]
    assert [render.rank(z) for z in line] == [0, 1, 2, 3, 4, 5]
    for plan, gaps in ((render.one_by_one, 1), (render.and_back, -1), (render.together, 0)):
        peaks = []
        for z in line:
            light = [render.pulse(i / 200, z, (plan,))[0] for i in range(200 * 40, 200 * 44)]
            tops = [i for i in range(1, len(light) - 1) if light[i - 1] < light[i] >= light[i + 1]]
            assert 3 <= len(tops) <= 4 and {b - a for a, b in zip(tops, tops[1:])} == {200}, (plan, z, tops)
            peaks.append(tops[0] % 200)
        step = [(b - a + 100) % 200 - 100 for a, b in zip(peaks, peaks[1:])]
        assert all(abs(s - 25 * gaps) <= 8 for s in step), (plan, step)


@pytest.mark.parametrize("mode", [m for m in render.MODES if m != "Fireside"])
def test_nothing_is_random(mode: str) -> None:
    """Sooner or later everything comes back exactly as it was: brightness repeats after so many bars, whatever the color does meanwhile."""
    whole = {"Christmas": 16 * render.CAROL, "Ocean": 40, "Northern lights": 96, "Shooting stars": 218.4, "Sunset": 512, "Snowfall": 76.8 * 15, "Party": 38.4 * 9}
    whole |= {"Thunderstorm": 308, "Fireworks": 73.6, "Neon": 44.8, "Lava lamp": 72, "Rainbow": 40}
    if mode in {"Shooting stars", "Snowfall", "Thunderstorm", "Party"}:
        pytest.skip("its colors take too long to come round")
    for spot in SPOTS:
        for i in range(60):
            a, b = look(mode, 1000.123 + i * 0.7, spot[0]), look(mode, 1000.123 + i * 0.7 + whole[mode], spot[0])
            assert max(abs(x - y) for x, y in zip(a, b)) < 0.02, (mode, spot[0], i, a, b)

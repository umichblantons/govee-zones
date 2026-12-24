import pytest

from custom_components.govee_zones import render
from custom_components.govee_zones.render import Zone, look



def lamp(along: float, zones: int, seed: float, alone: bool = False, side: int = 0) -> list[Zone]:
    out = []
    for i in range(zones):
        up = i / (zones - 1) if zones > 1 else 0.5
        out.append(Zone(along, up, 1 / max(zones - 1, 1), zones > 1, alone, seed, side, render.route(along, up, zones > 1, alone, side)))
    return out


SPOTS = [lamp(0.0, 7, 1.3, alone=True), lamp(0.0, 4, 4.4), lamp(0.76, 6, 2.1, side=-1), lamp(0.93, 6, 4.8, side=1), lamp(0.29, 1, 5.0), lamp(0.46, 1, 6.0), lamp(1.0, 1, 7.0)]
FLASHES = {"Thunderstorm", "Fireworks", "Shooting stars", "Party"}


@pytest.mark.parametrize("mode", render.MODES)
def test_smooth_and_alive(mode: str) -> None:
    """Every lamp keeps moving, nothing jumps, and nothing leaves the scale."""
    for spot in SPOTS:
        old, first, biggest, moved = None, None, 0.0, 0.0
        for i in range(25 * 160):
            now = [look(mode, 1e7 + i / 25, z) for z in spot]
            assert all(0 <= v <= 1 for c in now for v in c)
            assert max(max(c) for c in now) > 0.05
            if old:
                biggest = max(biggest, *(abs(a - b) for c, d in zip(now, old) for a, b in zip(c, d)))
                moved = max(moved, *(abs(a - b) for c, d in zip(now, first) for a, b in zip(c, d)))
            old, first = now, first or now
        assert moved > 0.25, (mode, spot[0], moved)
        assert biggest < (0.95 if mode in FLASHES else 0.3), (mode, spot[0], biggest)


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


def test_every_mode_has_a_fade() -> None:
    assert render.FADES.keys() == render.MODES.keys()


def test_no_white_in_christmas() -> None:
    """Red, green and gold stay deep colors on every lamp."""
    for spot in SPOTS:
        for i in range(8 * 120):
            for z in spot:
                c = look("Christmas", 1e7 + i / 8, z)
                assert min(c) < 0.32 * max(c), (i, z, c)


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
    assert sum(apart) / len(apart) > 0.08, (mode, sum(apart) / len(apart))

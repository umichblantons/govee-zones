import pytest

from custom_components.govee_zones import render
from custom_components.govee_zones.render import Zone, look

SPOTS = [
    [Zone(0.0, i / 6, 1 / 6, True, True, 1.3) for i in range(7)],
    [Zone(0.0, i / 3, 1 / 3, True, False, 4.4) for i in range(4)],
    [Zone(0.76, i / 5, 1 / 5, True, False, 2.1) for i in range(6)],
    [Zone(0.29, seed=5.0)],
    [Zone(1.0, seed=7.0)],
]
FLASHES = {"Thunderstorm", "Fireworks", "Shooting stars"}


@pytest.mark.parametrize("mode", render.MODES)
def test_smooth_and_alive(mode: str) -> None:
    """Every lamp keeps moving, nothing jumps, and nothing leaves the scale."""
    for spot in SPOTS:
        old, first, biggest, moved = None, None, 0.0, 0.0
        for i in range(25 * 160):
            now = [look(mode, 1e7 + i / 25, z) for z in spot]
            assert all(0 <= v <= 1 for c in now for v in c)
            assert max(max(c) for c in now) > 0.03
            if old:
                biggest = max(biggest, *(abs(a - b) for c, d in zip(now, old) for a, b in zip(c, d)))
                moved = max(moved, *(abs(a - b) for c, d in zip(now, first) for a, b in zip(c, d)))
            old, first = now, first or now
        assert moved > 0.25, (mode, spot[0], moved)
        assert biggest < (0.95 if mode in FLASHES else 0.45), (mode, spot[0], biggest)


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

"""The whole add-on against pretend lamps, with the real built-in Govee integration in between."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import patch

from fake_lamp import FakeLamp
from homeassistant.components.light import DOMAIN as LIGHT, ColorMode, LightEntity, LightEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, setup_test_component_platform

from custom_components.govee_zones import render
from custom_components.govee_zones.const import DOMAIN, HABITS, Habits
from custom_components.govee_zones.controller import Controller
from custom_components.govee_zones.engine import EPOCH, clock, deepen

ADAPTERS = [{"name": "lo", "index": 1, "enabled": True, "auto": True, "default": True, "ipv4": [{"address": "127.0.0.1", "network_prefix": 8}], "ipv6": []}]


class Bulb(LightEntity):
    """A bulb that fades by itself."""

    _attr_name = "Bulb"
    _attr_unique_id = "bulb"
    _attr_should_poll = False
    _attr_supported_color_modes = {ColorMode.HS}
    _attr_color_mode = ColorMode.HS
    _attr_supported_features = LightEntityFeature.TRANSITION

    def __init__(self) -> None:
        self._attr_is_on, self._attr_brightness, self._attr_hs_color = True, 102, (30.0, 60.0)
        self.calls = []

    async def async_turn_on(self, **kwargs) -> None:
        self.calls.append((time.time(), kwargs))
        self._attr_is_on = True
        self._attr_brightness = kwargs.get("brightness", self._attr_brightness)
        self._attr_hs_color = kwargs.get("hs_color", self._attr_hs_color)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.calls.append((time.time(), "off"))
        self._attr_is_on = False
        self.async_write_ha_state()


@pytest.fixture
async def home(hass: HomeAssistant):
    """Three Govee lamps and a bulb, set up like a real home."""
    lamps = {
        "corner": FakeLamp("127.0.0.2", "H6076", silent=True),
        "bars": FakeLamp("127.0.0.3", "H6056"),
        "lantern": FakeLamp("127.0.0.4", "H1630", on=False),
    }
    bulb = Bulb()
    setup_test_component_platform(hass, LIGHT, [bulb])
    with (
        patch("homeassistant.components.network.async_get_adapters", return_value=ADAPTERS),
        patch("homeassistant.components.govee_light_local.network.async_get_adapters", return_value=ADAPTERS),
    ):
        assert await async_setup_component(hass, LIGHT, {LIGHT: {"platform": "test"}})
        govee = MockConfigEntry(domain="govee_light_local", title="Govee")
        govee.add_to_hass(hass)

        async def announce() -> None:
            for _ in range(20):
                await asyncio.sleep(0.2)
                for lamp in lamps.values():
                    lamp.announce()

        telling = asyncio.ensure_future(announce())
        assert await hass.config_entries.async_setup(govee.entry_id)
        telling.cancel()
        for _ in range(30):
            for lamp in lamps.values():
                lamp.announce()
                lamp._handle(time.time(), "devStatus", {})
            await asyncio.sleep(0.1)
            found = [e for e in er.async_get(hass).entities.values() if e.platform == "govee_light_local"]
            if len(found) == 3:
                break
        ids = {e.unique_id: e.entity_id for e in found}
        entry = MockConfigEntry(domain=DOMAIN, title="Govee Zones")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        names = {k: ids[v.fingerprint] for k, v in lamps.items()} | {"bulb": "light.bulb"}
        for lamp in lamps.values():
            lamp._handle(time.time(), "devStatus", {})
        await asyncio.sleep(0.2)
        yield type("Home", (), {"hass": hass, "lamps": lamps, "bulb": bulb, "ids": names, "entry": entry, "govee": govee})
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_unload(govee.entry_id)
    for lamp in lamps.values():
        lamp.close()


def names(lamp: FakeLamp) -> list[str]:
    return [event for _, event, _ in lamp.log]


async def play(home, who: list[str], mode: str, **more) -> None:
    await home.hass.services.async_call(DOMAIN, "play", {"entity_id": [home.ids[w] for w in who], "mode": mode, **more}, blocking=True)


async def test_play_and_release(home) -> None:
    hass, corner, bars, lantern = home.hass, home.lamps["corner"], home.lamps["bars"], home.lamps["lantern"]
    assert hass.states.get(home.ids["corner"]).attributes["brightness"] == 102
    await play(home, ["corner", "bars", "lantern", "bulb"], "Ocean")
    playing = hass.states.get("sensor.govee_zones_playing")
    assert playing.state == "4" and set(playing.attributes["lamps"].values()) == {"Ocean"}
    await asyncio.sleep(3)

    for lamp, zones in ((corner, 7), (bars, 12), (lantern, 4)):
        assert lamp.kelvin == 0 and lamp.pale == 0  # no white LEDs under the colors
        assert lamp.on and lamp.armed and lamp.brightness == 100
        assert len(lamp.frame) == zones and len(set(lamp.frame)) > 1
        assert "lost frame" not in names(lamp) and "frame while off" not in names(lamp)
        assert names(lamp).count("arm") == 1
        last = [t for t, *_ in lamp.seen if t > time.time() - 2]
        assert 85 < len(last) < 115, len(last)
        # no jump in what the eye sees: brightness times color, zone by zone
        seen = [(t, b, z) for t, on, armed, b, z in lamp.seen if on and z]
        light = [(t, b / 100 * sum(max(c) for c in z) / len(z)) for t, b, z in seen]
        jumps = [abs(b[1] - a[1]) for a, b in zip(light, light[1:])]
        assert sorted(jumps)[-3] < 40, sorted(jumps)[-5:]
    assert hass.states.get(home.ids["bars"]).attributes["brightness"] == 255
    assert len(home.bulb.calls) >= 3 and all("transition" in c for _, c in home.bulb.calls)

    start = time.time()
    await hass.services.async_call(DOMAIN, "release", {}, blocking=True)
    assert 0.9 < time.time() - start < 2.5
    await asyncio.sleep(0.2)
    assert hass.states.get("sensor.govee_zones_playing").state == "0"
    for lamp in (corner, bars):
        assert lamp.on and not lamp.armed and lamp.brightness == 40 and lamp.kelvin == 3000
        assert names(lamp).count("turn") == 0
    assert not lantern.on and not lantern.armed and lantern.kelvin == 3000 and lantern.brightness == 40
    assert hass.states.get("light.bulb").attributes["brightness"] == 102
    assert home.bulb.calls[-1][1]["hs_color"] == pytest.approx((30, 60), abs=1)
    count = len(corner.seen)
    await asyncio.sleep(0.5)
    assert len(corner.seen) - count < 3


async def test_change_mode_without_a_break(home) -> None:
    corner = home.lamps["corner"]
    await play(home, ["corner"], "Christmas")
    await asyncio.sleep(2)
    await play(home, ["corner"], "Ocean")
    await home.hass.services.async_call(DOMAIN, "release", {"entity_id": home.ids["corner"], "mode": "Christmas"}, blocking=True)
    await asyncio.sleep(2)
    assert corner.armed and names(corner).count("arm") == 1 and "disarm" not in names(corner)
    # back to normal, then straight into a mode again while it still fades
    out = asyncio.ensure_future(home.hass.services.async_call(DOMAIN, "release", {}, blocking=True))
    await asyncio.sleep(0.4)
    await play(home, ["corner"], "Neon")
    await out
    await asyncio.sleep(1)
    assert corner.armed and "disarm" not in names(corner)
    await home.hass.services.async_call(DOMAIN, "release", {}, blocking=True)
    await asyncio.sleep(0.2)
    assert corner.brightness == 40 and corner.kelvin == 3000 and not corner.armed


async def test_someone_else_takes_over(home) -> None:
    hass, corner, bars, bulb = home.hass, home.lamps["corner"], home.lamps["bars"], home.bulb
    await play(home, ["corner", "bars", "bulb"], "Party")
    await asyncio.sleep(2)

    # dimming keeps the mode
    await hass.services.async_call(LIGHT, "turn_on", {"entity_id": [home.ids["bars"], "light.bulb"], "brightness_pct": 30}, blocking=True)
    await asyncio.sleep(1.5)
    assert bars.armed and bars.brightness in (29, 30) and names(bars).count("turn") == 0
    assert max(c["brightness"] for t, c in bulb.calls[-2:]) <= 77

    # a plain "on" keeps the mode, too, and opens the channel again if that closed it
    await hass.services.async_call(LIGHT, "turn_on", {"entity_id": home.ids["bars"]}, blocking=True)
    await asyncio.sleep(1)
    assert names(bars).count("turn") == 1 and names(bars).count("arm") == 2 and bars.armed and bars.frame

    # a color takes the lamp out of the mode
    await hass.services.async_call(LIGHT, "turn_on", {"entity_id": [home.ids["bars"], "light.bulb"], "rgb_color": [0, 0, 255], "brightness_pct": 55}, blocking=True)
    assert hass.states.get("sensor.govee_zones_playing").attributes["lamps"] == {home.ids["corner"]: "Party"}
    calls = len(bulb.calls)
    await asyncio.sleep(1.3)
    assert not bars.armed and bars.rgb == (0, 0, 255) and bars.brightness in (54, 55) and len(bulb.calls) == calls

    # off means off, at once, with no light afterwards
    await hass.services.async_call(LIGHT, "turn_off", {"entity_id": home.ids["corner"]}, blocking=True)
    await asyncio.sleep(1)
    assert not corner.on and not corner.armed and hass.states.get("sensor.govee_zones_playing").state == "0"
    assert names(corner).count("frame while off") <= 1


async def test_off_through_a_scene(home) -> None:
    hass, corner = home.hass, home.lamps["corner"]
    assert await async_setup_component(hass, "scene", {"scene": {"name": "Night", "entities": {home.ids["corner"]: "off", home.ids["bars"]: {"state": "on", "brightness": 128, "color_mode": "rgb", "rgb_color": [255, 0, 0]}}}})
    await play(home, ["corner", "bars"], "Fireside")
    await asyncio.sleep(1.5)
    await hass.services.async_call("scene", "turn_on", {"entity_id": "scene.night"}, blocking=True)
    await asyncio.sleep(1.5)
    bars = home.lamps["bars"]
    assert not corner.on and bars.on and not bars.armed and bars.rgb == (255, 0, 0) and bars.brightness == 50
    assert hass.states.get("sensor.govee_zones_playing").state == "0"


async def test_paint(home) -> None:
    corner = home.lamps["corner"]
    task = asyncio.ensure_future(home.hass.services.async_call(DOMAIN, "paint", {"entity_id": home.ids["corner"], "colors": [[255, 0, 0], [0, 255, 0]], "seconds": 3}, blocking=True))
    await asyncio.sleep(2.7)
    assert corner.frame == [(255, 0, 0), (0, 255, 0)] * 3 + [(255, 0, 0)]
    await task
    await asyncio.sleep(0.2)
    assert not corner.armed and corner.kelvin == 3000


async def test_every_mode_plays(home) -> None:
    for mode in render.MODES:
        await play(home, ["corner", "bars", "bulb"], mode, along=[0.76, 0.93])
        await asyncio.sleep(0.4)
    assert home.lamps["corner"].armed
    await home.hass.services.async_call(DOMAIN, "release", {}, blocking=True)


async def test_live_view(home, hass_ws_client) -> None:
    client = await hass_ws_client(home.hass)
    await client.send_json_auto_id({"type": "govee_zones/live"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] == {}
    await play(home, ["corner", "bulb"], "Christmas")
    for _ in range(5):
        event = (await client.receive_json())["event"]
    assert len(event[home.ids["corner"]]) == 7 and len(event["light.bulb"]) == 1


async def test_restart_gives_the_lamps_back(home) -> None:
    await play(home, ["corner", "bars"], "Neon")
    await asyncio.sleep(1)
    await home.hass.config_entries.async_reload(home.entry.entry_id)
    await asyncio.sleep(0.3)
    assert not home.lamps["corner"].armed and not home.lamps["bars"].armed
    await play(home, ["corner"], "Neon")
    await asyncio.sleep(1)
    assert home.lamps["corner"].armed


async def test_speed(home) -> None:
    """Every lamp in a mode follows its speed, and a change never makes the light jump."""
    corner = home.lamps["corner"]
    speeds = home.entry.runtime_data.speeds
    await play(home, ["corner", "bulb"], "Ocean")
    await asyncio.sleep(1.8)
    corner.seen.clear()
    for speed in (300, 25, 100):
        before = speeds.at("Ocean", clock())
        await home.hass.services.async_call(DOMAIN, "speed", {"mode": "Ocean", "speed": speed}, blocking=True)
        assert abs(speeds.at("Ocean", clock()) - before) < 0.2
        assert speeds.of("Ocean") == speed / 100
        await asyncio.sleep(0.8)
    frames = [z for _, _, _, _, z in corner.seen if z and len(z) == 7]
    jumps = [max(abs(a - b) for x, y in zip(f, g) for a, b in zip(x, y)) for f, g in zip(frames, frames[1:])]
    assert max(jumps) < 120
    await home.hass.services.async_call(DOMAIN, "speed", {"mode": "Party", "speed": 400}, blocking=True)
    assert speeds.of("Party") == render.FASTEST["Party"]


async def test_bulb_swaps_opposite_colors_in_the_dark(home) -> None:
    """A bulb fades by itself; from red straight to green it would shine yellow on the way."""
    for habits in (Habits(), Habits(every=0.33, lag=0.4, fade=False)):
        home.bulb.calls.clear()
        with (
            patch.dict(render.MODES, {"Ocean": lambda t, z: (1.0, 0.0, 0.0) if t % 3 < 1.5 else (0.0, 1.0, 0.0)}),
            patch.object(home.entry.runtime_data, "_habits", lambda eid: habits),
        ):
            await play(home, ["bulb"], "Ocean")
            await asyncio.sleep(6)
            await home.hass.services.async_call(DOMAIN, "release", {}, blocking=True)
        calls, light, hue = [], 0, None
        for when, call in home.bulb.calls:
            light, hue = call.get("brightness", light), call.get("hs_color", (hue,))[0]
            calls.append((when, hue, light))
        swaps = [(a, b) for a, b in zip(calls[1:], calls[2:-1]) if abs(a[1] - b[1]) > 60]
        assert len(swaps) >= 3, calls
        for a, b in swaps:
            assert a[2] <= 22 and 0.15 < b[0] - a[0] < 0.6, calls  # dark first
            shown = home.entry.runtime_data.speeds.at("Ocean", b[0] - EPOCH + habits.lag) % 1.5
            assert min(shown, 1.5 - shown) < 0.15, shown  # and in time with the other lamps


async def test_bulb_takes_small_steps(home) -> None:
    """A bulb that jumps at the end of a transition gets steps so small and quick that it never stands still."""
    with patch.object(home.entry.runtime_data, "_habits", lambda eid: Habits(every=0.33, fade=False)):
        await play(home, ["bulb"], "Ocean")
        await asyncio.sleep(6)
    calls = home.bulb.calls[1:]
    gaps = sorted(b[0] - a[0] for a, b in zip(calls, calls[1:]))
    assert len(calls) >= 10 and gaps[-2] < 1.1 and gaps[0] > 0.2, gaps
    assert all(call["transition"] == 0 for _, call in calls)


async def test_a_lamp_that_still_says_it_is_off(home) -> None:
    """A real H1630 can answer with its old state right after it is switched on. That is not someone switching it off."""
    lantern = home.lamps["lantern"]
    lantern.stale = 0.7
    await play(home, ["lantern"], "Christmas")
    await asyncio.sleep(1.5)
    assert home.hass.states.get("sensor.govee_zones_playing").state == "1"
    assert lantern.on and lantern.armed and lantern.kelvin == 0 and lantern.pale == 0
    count = len(lantern.seen)
    await asyncio.sleep(0.5)
    assert len(lantern.seen) - count > 15
    # but someone who does so while it starts is heard
    await home.hass.services.async_call(DOMAIN, "release", {}, blocking=True)
    lantern.stale = 0
    start = asyncio.ensure_future(play(home, ["lantern"], "Christmas"))
    await asyncio.sleep(0.15)
    await home.hass.services.async_call(LIGHT, "turn_off", {"entity_id": home.ids["lantern"]}, blocking=True)
    await start
    await asyncio.sleep(1)
    assert not lantern.on and home.hass.states.get("sensor.govee_zones_playing").state == "0"


async def test_a_bulb_of_a_known_model_with_lan_control(home) -> None:
    """A lamp added through Matter takes its colors directly as soon as it can be reached on the network."""
    zones = home.entry.runtime_data
    assert zones._device("light.bulb") is None
    with patch.object(zones, "_model", lambda eid: "H1630" if eid == "light.bulb" else None):
        assert zones._device("light.bulb").ip == "127.0.0.4"
        assert zones._device(home.ids["corner"]).ip == "127.0.0.2"


async def test_a_swap_stops_when_someone_takes_over(home) -> None:
    """Nothing of a color change may arrive after someone has picked a color."""
    red_green = {"Ocean": lambda t, z: (1.0, 0.0, 0.0) if t % 2 < 1 else (0.0, 1.0, 0.0)}
    with patch.dict(render.MODES, red_green):
        for pause in (1.6, 1.85, 2.1, 2.35):
            await play(home, ["bulb"], "Ocean")
            await asyncio.sleep(pause)
            await home.hass.services.async_call(LIGHT, "turn_on", {"entity_id": "light.bulb", "rgb_color": [0, 0, 255], "brightness_pct": 55}, blocking=True)
            calls = len(home.bulb.calls)
            await asyncio.sleep(1.2)
            assert len(home.bulb.calls) == calls and home.bulb.hs_color[0] == 240, home.bulb.calls[-4:]


async def test_white_goes_off_even_when_the_lamp_does_not_listen_at_first(home) -> None:
    """A real H6076 ignores colors for a moment after it is switched on."""
    lantern = home.lamps["lantern"]
    lantern.deaf = 0.6
    await play(home, ["lantern"], "Christmas")
    await asyncio.sleep(1)
    assert lantern.armed and lantern.kelvin == 0 and lantern.pale == 0
    assert home.entry.runtime_data.timing()["white"][home.ids["lantern"]].startswith("off after")


async def test_bars_that_lie_flat(home) -> None:
    """Start and end of every bar: the pattern runs along them instead of up."""
    await home.hass.services.async_call(DOMAIN, "play", {"entity_id": home.ids["bars"], "mode": "Ocean", "along": [0.72, 0.86, 0.68, 0.52]}, blocking=True)
    stands = home.entry.runtime_data.lamps[home.ids["bars"]].stands
    assert [round(z.along, 3) for z in stands] == [0.72, 0.748, 0.776, 0.804, 0.832, 0.86, 0.68, 0.648, 0.616, 0.584, 0.552, 0.52]
    assert stands[0].run == 0 and stands[5].run == 1 and stands[6].run == 1 and stands[11].run == 0  # things travel one way through both
    assert stands[0].route < stands[5].route and stands[6].route > stands[11].route
    assert not any(z.tall for z in stands)


async def test_timing(home, hass_ws_client) -> None:
    """The frames go out steadily, and anyone can ask how steadily."""
    client = await hass_ws_client(home.hass)
    await play(home, ["corner", "bars", "bulb"], "Ocean")
    await asyncio.sleep(2)
    await client.send_json_auto_id({"type": "govee_zones/timing"})
    result = (await client.receive_json())["result"]
    assert result["zones"]["frames"] > 60 and result["zones"]["late"] < 10
    assert result["commands"]["light.bulb"]["count"] >= 2 and "trace" not in result
    await client.send_json_auto_id({"type": "govee_zones/timing", "trace": True})
    trace = (await client.receive_json())["result"]["trace"]
    assert {what for _, _, what, *_ in trace} == {"told", "says"}


def test_a_small_globe_shines_as_bright_as_it_can() -> None:
    """The orb gives its full light in every color. Only its colors are deeper than those of other bulbs."""
    controller, orb, other = Controller.__new__(Controller), HABITS["H6008"], Habits(every=0.25, fade=False, glow=0.8)
    lamp, rainbow = SimpleNamespace(level=100, mode="Christmas"), SimpleNamespace(level=100, mode="Rainbow")
    green = (0.26, 0.82, 0.0)
    assert controller._bulb(lamp, orb, green)[0] == [0, 255, 0] and controller._bulb(lamp, other, green)[0][0] > 20
    for color in (green, (1.0, 0.0, 0.0), (0.2, 0.0, 1.0), (0.4, 0.0, 0.2), (0.0, 0.3, 0.0)):
        assert controller._bulb(lamp, orb, color)[1] >= controller._bulb(lamp, other, color)[1]
        assert controller._bulb(rainbow, orb, color)[1] == 100
    assert controller._bulb(lamp, orb, (1.0, 0.0, 0.0))[1] == 100 and controller._bulb(lamp, orb, green)[1] > 65


@pytest.mark.parametrize("mode", render.MODES)
def test_frosted_glass_gets_deep_colors_only(mode: str) -> None:
    """Any white in the light makes frosted glass milky, and so do bright yellow and cyan. Nothing of that in any mode, and no jumps because of it."""
    controller, lamp, orb = Controller.__new__(Controller), SimpleNamespace(level=100, mode=mode), HABITS["H6008"]
    zone = render.Zone(0.27, seed=5.0, route=0.3, home=0.27)
    total = milky = 0
    for i in range(4000):
        color = render.MODES[mode](1000 + i * 0.05, zone)
        if max(color) < 0.05:
            continue
        rgb, light = controller._bulb(lamp, orb, color)
        assert min(rgb) <= 1, (color, rgb)  # never all three LEDs
        r, g, b = (v / 255 for v in rgb)
        total += light
        milky += light if g > 0.5 and max(r, b) > 0.5 else 0
    assert milky < (0.12 if mode in ("Party", "Rainbow", "Fireworks", "Northern lights") else 0.03) * total, (mode, milky / total)  # on the way from green to blue


def test_deeper_colors_do_not_jump() -> None:
    last = None
    for i in range(6 * 400 + 1):  # around the whole color wheel, and from white to blue
        side, x = divmod(i / 400, 1)
        up, down = x, 1 - x
        parts = [(1, up, 0), (down, 1, 0), (0, 1, up), (0, down, 1), (up, 0, 1), (1, 0, down)][int(side) % 6]
        now = deepen(parts)
        assert max(now) == pytest.approx(max(parts)) and min(now) == 0
        assert last is None or max(abs(a - b) for a, b in zip(now, last)) < 0.02, (parts, now, last)
        last = now
    for i in range(401):
        x = i / 400
        assert min(deepen((1 - x, 0.69 * (1 - x), 0.94 + 0.06 * x))) == pytest.approx(0, abs=1e-9)
    assert deepen((1.0, 0.69, 0.94))[2] == 1.0 and deepen((0.0, 0.0, 0.0)) == (0.0, 0.0, 0.0)


async def test_a_slow_bulb_changes_its_color_in_the_dark(home) -> None:
    """One that needs half a second for a new color gets it while nothing can be seen, even where the mode goes dark by itself."""
    with patch.object(home.entry.runtime_data, "_habits", lambda eid: HABITS["H6008"]):
        await play(home, ["bulb"], "Christmas", along=[0.27])
        await asyncio.sleep(10)
    light, hue, calls = 0, None, []
    for when, call in home.bulb.calls:
        light, new = call.get("brightness", light), call.get("hs_color", (hue,))[0]
        calls.append((when, new, light, new != hue))
        hue = new
    turns = [i for i, call in enumerate(calls) if call[3] and i > 1]
    assert len(turns) >= 2, calls
    for i in turns:
        before, after = calls[i - 2][2], calls[i + 2][2]
        assert 0.25 * before < calls[i - 1][2] < 0.6 * before and 0.4 * after < calls[i][2] < 0.95 * after, calls[i - 2 : i + 3]  # dim, but not out
        assert calls[i][0] - calls[i - 1][0] > 0.12 and calls[i + 1][0] - calls[i][0] > 0.2, calls[i - 2 : i + 3]
        assert calls[i + 1][2] - 5 <= calls[i + 2][2] <= calls[i + 3][2] + 5, calls[i : i + 4]  # and then only brighter


async def test_a_lamp_that_was_off_goes_out_in_its_own_color(home) -> None:
    """Or it would come on red or green the next time."""
    hass, bulb = home.hass, home.bulb
    call = lambda service, **data: hass.services.async_call(LIGHT, service, {"entity_id": "light.bulb", **data}, blocking=True)
    zones = home.entry.runtime_data
    with patch.object(zones, "_model", lambda eid: "H6008" if eid == "light.bulb" else None):
        await call("turn_on", hs_color=(28, 70), brightness=180)
        await asyncio.sleep(3.3)  # long enough to count as its own color
        await call("turn_off")
        await play(home, ["bulb"], "Christmas")
        await asyncio.sleep(3)
        assert bulb.hs_color[0] != 28
        await hass.services.async_call(DOMAIN, "release", {}, blocking=True)
        assert not bulb.is_on and hass.states.get("light.bulb").state == "off"  # off by the time the release is done
        assert bulb.hs_color == pytest.approx((28, 70), abs=1) and abs(bulb.brightness - 180) < 4


async def test_a_lamp_switched_off_in_a_mode_comes_back_in_its_own_color(home) -> None:
    hass, bulb = home.hass, home.bulb
    call = lambda service, **data: hass.services.async_call(LIGHT, service, {"entity_id": "light.bulb", **data}, blocking=True)
    for data, hue, level in (({}, 30, 102), ({"brightness": 60}, 30, 60), ({"hs_color": (240, 100)}, 240, 102)):
        await call("turn_on", hs_color=(30, 60), brightness=102)
        await play(home, ["bulb"], "Christmas")
        await asyncio.sleep(2.5)
        await call("turn_off")
        await asyncio.sleep(0.3)
        assert hass.states.get("sensor.govee_zones_playing").state == "0" and bulb.hs_color[0] != 30
        await call("turn_on", **data)  # what someone asks for is respected
        await asyncio.sleep(0.4)
        assert bulb.is_on and bulb.hs_color[0] == hue and abs(bulb.brightness - level) < 4, (data, bulb.hs_color, bulb.brightness)
    # a mode that goes on when the lamp comes back is not disturbed
    await play(home, ["bulb"], "Christmas")
    await asyncio.sleep(2.5)
    await call("turn_off")
    await asyncio.sleep(0.3)
    await call("turn_on")
    await play(home, ["bulb"], "Christmas")
    await asyncio.sleep(2.5)
    assert hass.states.get("sensor.govee_zones_playing").state == "1" and bulb.hs_color[0] not in (30, 240)
    await hass.services.async_call(DOMAIN, "release", {}, blocking=True)
    assert bulb.is_on and bulb.hs_color[0] == 240


async def test_usual_color(home) -> None:
    """A lamp that is off is not switched on, but has the color the next time. One in a mode goes back to it."""
    hass, bulb, lantern = home.hass, home.bulb, home.lamps["lantern"]
    usual = lambda who, **color: hass.services.async_call(DOMAIN, "usual", {"entity_id": home.ids[who], **color}, blocking=True)
    await hass.services.async_call(LIGHT, "turn_off", {"entity_id": "light.bulb"}, blocking=True)
    await usual("bulb", hs_color=[26.9, 66.9])
    assert not bulb.is_on
    await hass.services.async_call("homeassistant", "toggle", {"entity_id": "light.bulb"}, blocking=True) if hass.services.has_service("homeassistant", "toggle") else await hass.services.async_call(LIGHT, "toggle", {"entity_id": "light.bulb"}, blocking=True)
    await asyncio.sleep(0.4)
    assert bulb.is_on and bulb.hs_color == pytest.approx((26.9, 66.9)) and bulb.brightness == 102
    # the lantern is off, plays, and goes out in the color it was given meanwhile
    await play(home, ["lantern", "bulb"], "Christmas")
    await asyncio.sleep(2)
    await usual("lantern", color_temp_kelvin=3600)
    await usual("bulb", hs_color=[40, 50])
    await hass.services.async_call(DOMAIN, "release", {}, blocking=True)
    await asyncio.sleep(0.3)
    assert not lantern.on and lantern.kelvin == 3600 and lantern.brightness == 40
    assert bulb.is_on and bulb.hs_color == pytest.approx((40, 50)) and abs(bulb.brightness - 102) < 4


async def test_colors_survive_a_restart(home, hass_storage) -> None:
    zones = home.entry.runtime_data
    await home.hass.services.async_call(DOMAIN, "usual", {"entity_id": "light.bulb", "rgb_color": [255, 160, 60]}, blocking=True)
    await zones._store.async_save({"own": zones._own, "wrong": {"light.bulb": ["color"]}})
    await home.hass.config_entries.async_reload(home.entry.entry_id)
    again = home.entry.runtime_data
    assert again is not zones and list(again._own["light.bulb"]["color"]["rgb_color"]) == [255, 160, 60] and again._wrong == {"light.bulb": {"color"}}


async def test_bulb_dims_without_changing_color(home) -> None:
    """A bulb gets a new color only when the color changes, not with every step of its brightness, and never a big step."""
    with (
        patch.dict(render.MODES, {"Ocean": lambda t, z: render.dim((0.26, 0.82, 0.0), 0.15 + 0.85 * render.wave(t / 6) ** 2)}),
        patch.object(home.entry.runtime_data, "_habits", lambda eid: Habits(every=0.2, fade=False, gamma=2.2, cool=0.12)),
    ):
        await play(home, ["bulb"], "Ocean")
        await asyncio.sleep(7)
    calls = home.bulb.calls[1:]
    assert len(calls) > 16 and sum("hs_color" in call for _, call in calls) == 0, calls
    levels = [call["brightness"] for _, call in calls]
    assert max(abs(a - b) for a, b in zip(levels, levels[1:])) < 50, levels


async def test_rainbow_keeps_the_brightness_of_a_bulb(home) -> None:
    """Only the color moves. Dimming it by hand dims the rainbow, and release brings its own color back at the brightness it has now."""
    turn_on = lambda **data: home.hass.services.async_call(LIGHT, "turn_on", {"entity_id": home.ids["bulb"], **data}, blocking=True)
    await turn_on(hs_color=(30, 60), brightness_pct=60)
    home.bulb.calls.clear()
    await play(home, ["bulb"], "Rainbow", level=60)
    await asyncio.sleep(9)
    calls = [call for _, call in home.bulb.calls]
    hues = {round(call["hs_color"][0]) for call in calls if "hs_color" in call}
    assert len(hues) >= 5 and len(calls) <= 21, calls  # no more than two commands a second
    assert {round(call["brightness"] / 2.55) for call in calls if "brightness" in call} == {60}, calls
    await turn_on(brightness_pct=30)
    await asyncio.sleep(1.5)
    assert home.hass.states.get("sensor.govee_zones_playing").state == "1"
    assert round(home.hass.states.get(home.ids["bulb"]).attributes["brightness"] / 2.55) == 30
    await home.hass.services.async_call(DOMAIN, "release", {"entity_id": home.ids["bulb"]}, blocking=True)
    state = home.hass.states.get(home.ids["bulb"])
    assert state.attributes["hs_color"] == (30, 60) and round(state.attributes["brightness"] / 2.55) == 30


async def test_a_mode_starts_with_its_first_bar(home) -> None:
    """Whoever switches a mode on sees its beginning. A lamp that joins later does not start it again."""
    speeds = home.entry.runtime_data.speeds
    await play(home, ["corner"], "Ocean")
    assert -1.6 < speeds.at("Ocean", clock()) < 0.5
    await asyncio.sleep(2)
    await play(home, ["lantern"], "Ocean")
    assert speeds.at("Ocean", clock()) > 0.4

"""Decides what plays where, and hands every lamp back the way it was."""

import asyncio
from collections.abc import Callable, Coroutine
import logging
from math import ceil, floor
from time import monotonic
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_CALL_SERVICE,
    SERVICE_TOGGLE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, ServiceCall, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.util.color import (
    COLORS as COLOR_NAMES,
    color_hs_to_RGB,
    color_name_to_rgb,
    color_temperature_to_rgb,
    color_xy_to_RGB,
)

from . import protocol, render
from .const import ALIVE, DOMAIN, FADE_IN, FADE_OUT, FADE_PICK, GONE, MODELS, SOURCE, WARM
from .engine import SETTLE, Engine, Lamp, Speeds, clock, led

_LOGGER = logging.getLogger(__name__)
AMBER = (1.0, 0.5, 0.0)  # a pure color to start from when a mode has none

LIGHT = "light"
# anything in a light command that sets a color of its own
COLORS = {
    "color_name", "color_temp", "color_temp_kelvin", "effect", "hs_color", "kelvin", "profile",
    "rgb_color", "rgbw_color", "rgbww_color", "white", "xy_color",
}


SPEED = vol.Schema({vol.Required("mode"): cv.string, vol.Required("speed"): vol.All(vol.Coerce(float), vol.Range(min=10, max=400))})


def _percent(state: State | None) -> float | None:
    light = state.attributes.get("brightness") if state else None
    return None if light is None else max(1.0, light / 2.55)


def _bright(percent: float) -> dict[str, int]:
    """A brightness that survives the rounding down in the Govee integration."""
    return {"brightness": max(1, min(255, ceil(round(percent) * 2.55)))}


def _color(state: State | None) -> dict[str, Any]:
    """The color a lamp has now, as a light command."""
    if state is None:
        return {}
    have = state.attributes
    if (effect := have.get("effect")) and str(effect).lower() not in ("none", "off"):
        return {"effect": effect}
    for mode, key in (("color_temp", "color_temp_kelvin"), ("rgb", "rgb_color"), ("hs", "hs_color"), ("xy", "xy_color")):
        if have.get("color_mode") == mode and have.get(key):
            return {key: have[key]}
    return {"rgb_color": have["rgb_color"]} if have.get("rgb_color") else {}


def _seen(color: dict[str, Any]) -> tuple[int, int, int] | None:
    """How a color from a light command looks."""
    if rgb := color.get("rgb_color"):
        return tuple(rgb)
    if hs := color.get("hs_color"):
        return color_hs_to_RGB(*hs)
    if xy := color.get("xy_color"):
        return color_xy_to_RGB(*xy)
    if name := color.get("color_name"):
        return tuple(color_name_to_rgb(name)) if name in COLOR_NAMES else None
    if kelvin := color.get("color_temp_kelvin") or color.get("kelvin"):
        return tuple(round(v) for v in color_temperature_to_rgb(kelvin))
    return None


class Controller:
    """Everything that is playing."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._white: dict[str, str] = {}  # what became of the white LEDs when the last mode started
        self._took: dict[str, tuple[int, float, float]] = {}  # commands to each lamp: how many, seconds in all, longest
        self.engine = Engine()
        self.speeds = Speeds()
        self.lamps: dict[str, Lamp] = {}
        self.leaving: dict[str, asyncio.Task] = {}
        self._before: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._missing: dict[str, float] = {}
        self._mine = Context()  # tells our own light commands from everyone else's
        self._listeners: list[Callable[[], None]] = []
        self._unwatch: Callable[[], None] | None = None

    async def start(self) -> None:
        self.engine.start()
        self.hass.services.async_register(DOMAIN, "speed", self._on_speed, SPEED)
        websocket_api.async_register_command(self.hass, _timing)
        self.entry.async_on_unload(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._on_command))
        self.entry.async_on_unload(async_track_time_interval(self.hass, self._on_time, ALIVE, name="Govee Zones"))

    def stop(self) -> None:
        for task in [*self._tasks.values(), *self.leaving.values()]:
            task.cancel()
        self.lamps.clear()
        self._watch()
        self.engine.stop()

    # what others can see ----------------------------------------------------
    @callback
    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @property
    def playing(self) -> dict[str, str]:
        return {eid: lamp.mode for eid, lamp in self.lamps.items() if lamp.mode}

    def colors(self) -> dict[str, list[str]]:
        """What every lamp shows at this moment, zone by zone, from the bottom up."""
        out = {}
        for eid, lamp in self.lamps.items():
            shown = lamp.shown if lamp.address else lamp.look(clock())
            dim = lamp.level / 100
            out[eid] = ["".join(f"{round(v * dim * 255):02x}" for v in c) for c in shown]
        return out

    @callback
    def _changed(self) -> None:
        self._watch()
        for listener in list(self._listeners):
            listener()

    # commands ------------------------------------------------------------------
    async def _on_speed(self, call: ServiceCall) -> None:
        """Make a mode run faster or slower, wherever it plays."""
        if call.data["mode"] not in render.MODES:
            raise ServiceValidationError(f"There is no mode {call.data['mode']}")
        self.speeds.set(call.data["mode"], call.data["speed"] / 100)

    async def play(self, eid: str, mode: str, along: list[float], alone: bool, level: float, zones: int | None = None) -> None:
        """Start a mode on a lamp, or adjust the one that is playing."""
        lamp = self.lamps.get(eid)
        if lamp and lamp.mode == mode and not lamp.leave:
            lamp.along, lamp.alone = tuple(along), alone
            lamp.shape()
            if level != lamp.level:
                await self._set_level(lamp, level)
            return
        if lamp:  # from one mode, or on its way out, straight into the next
            if task := self.leaving.pop(eid, None):
                task.cancel()
            lamp.mode, lamp.paint = mode, None
            lamp.along, lamp.alone = tuple(along), alone
            lamp.shape()
            lamp.mix, lamp.leave = (clock(), FADE_IN, list(lamp.shown)), None
            lamp.nudge.set()
            self._changed()
            if level != lamp.level:
                await self._set_level(lamp, level)
            return
        await self._begin(self._lamp(eid, mode, along, alone, level, zones))

    async def paint(self, eid: str, colors: list, seconds: float, zones: int | None) -> None:
        """Show fixed colors for a while, to find out which zone is which."""
        if eid in self.lamps:
            await self.release(eid)
        lamp = self._lamp(eid, "", [0.0], False, 100, zones)
        if not lamp.address:
            raise HomeAssistantError(f"{eid} is not a Govee lamp with LAN control")
        lamp.paint = [tuple(v / 255 for v in c) for c in colors]
        await self._begin(lamp)
        await asyncio.sleep(seconds)
        if self.lamps.get(eid) is lamp:
            await self.release(eid)

    async def release(self, eid: str, mode: str | None = None, fade: float = FADE_OUT) -> None:
        """Fade a lamp back to how it was, and wait until it is."""
        lamp = self.lamps.get(eid)
        if lamp is None or mode and lamp.mode != mode:
            return
        if eid not in self.leaving:
            self.leaving[eid] = self._job(self._end(lamp, fade), f"release {eid}")
            self._changed()
        await asyncio.wait([self.leaving[eid]])

    # one lamp's life ---------------------------------------------------------
    def _device(self, eid: str) -> Any | None:
        """The built-in Govee integration's own object for a lamp."""
        entity = er.async_get(self.hass).async_get(eid)
        if entity is None or entity.platform != SOURCE or not entity.config_entry_id:
            return None
        entry = self.hass.config_entries.async_get_entry(entity.config_entry_id)
        found = getattr(getattr(entry, "runtime_data", None), "devices", None) or []
        return next((d for d in found if d.fingerprint == entity.unique_id), None)

    def _lamp(self, eid: str, mode: str, along: list[float], alone: bool, level: float, zones: int | None) -> Lamp:
        state = self.hass.states.get(eid)
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            raise HomeAssistantError(f"{eid} is not available")
        device = self._device(eid)
        count, columns = MODELS.get(getattr(device, "sku", ""), (0, 1))
        if zones is not None and device is not None:
            count, columns = zones, columns if zones == count else 1
        return Lamp(
            entity_id=eid,
            address=device.ip if device else None,
            speeds=self.speeds,
            zones=count,
            columns=columns,
            along=tuple(along),
            alone=alone,
            mode=mode,
            level=level,
            lit=state.state == STATE_ON,
        )

    async def _begin(self, lamp: Lamp) -> None:
        eid = lamp.entity_id
        state = self.hass.states.get(eid)
        was_on = lamp.lit
        self._before[eid] = {"on": was_on, "color": _color(state), "level": _percent(state)}
        self.lamps[eid] = lamp
        lamp.shown = lamp.look(clock())
        self._changed()
        if not lamp.address:
            self._tasks[eid] = self._job(self._drive(lamp), f"drive {eid}")
            return
        if not was_on:
            # comes on the way it was left, so that is also what it goes back to
            await self._light(eid, **({} if lamp.zones else {"rgb_color": self._rgb(lamp), **_bright(lamp.level)}))
            await self._until_on(lamp)
            if self.lamps.get(eid) is not lamp:
                return
            state = self.hass.states.get(eid)
            if lamp.zones:
                self._before[eid] |= {"color": _color(state), "level": _percent(state)}
        old = self._before[eid]["level"] or lamp.level
        start = self._warm(state, min(1.0, old / lamp.level))
        if lamp.zones:
            # A lamp with separate white LEDs keeps them lit under the zones when it comes from a white,
            # and every color turns pale. A pure color switches them off; the zones then grow out of it.
            pure = render.full(render.pure(max(lamp.look(clock()), key=max)))
            if min(led(pure)) > 12 or max(pure) <= 0:
                pure = AMBER
            await self._no_white(lamp, led(pure))
            if self.lamps.get(eid) is not lamp or lamp.leave:
                return
            start = render.dim(pure, min(1.0, old / lamp.level))
        # zones light up at the lamp's old brightness first, then the lamp's own
        # brightness goes to the mode's level in the same moment as the colors
        lamp.mix = (clock(), FADE_IN, [start])
        lamp.brighten = lamp.zones > 0
        self.engine.add(lamp)
        if lamp.zones:
            await asyncio.sleep(SETTLE + 0.25)
            if self.lamps.get(eid) is lamp and not lamp.leave:
                await self._light(eid, **_bright(lamp.level))  # so that Home Assistant knows, too

    async def _no_white(self, lamp: Lamp, rgb: list[int]) -> None:
        """Bring a lamp into color, and do not go on before it says so. Some ignore what comes right after they are switched on."""
        eid, device = lamp.entity_id, self._device(lamp.entity_id)
        for attempt in range(1, 9):
            await self._light(eid, rgb_color=rgb)
            await asyncio.sleep(0.15)
            if self.lamps.get(eid) is not lamp or lamp.leave:
                return
            asked = getattr(device, "lastseen", None)
            self.engine.send(lamp, protocol.status())
            for _ in range(10):
                await asyncio.sleep(0.03)
                if getattr(device, "lastseen", None) != asked:
                    break
            else:
                self._white[eid] = f"no answer after {attempt}"
                if attempt >= 4:
                    return
                continue
            if not getattr(device, "temperature_color", 0):
                self._white[eid] = f"off after {attempt}"
                return
            self._white[eid] = f"still on after {attempt}"

    async def _end(self, lamp: Lamp, fade: float) -> None:
        eid = lamp.entity_id
        before = self._before.get(eid) or {"on": True, "color": {}, "level": None}
        state = self.hass.states.get(eid)
        level = before["level"]
        if task := self._tasks.pop(eid, None):
            task.cancel()
        goal = (0.0, 0.0, 0.0)
        lamp.leave = (clock(), fade, goal)  # from now on nothing else changes this lamp
        try:
            if not lamp.address:
                if before["on"]:
                    await self._light(eid, transition=fade, **before["color"], **(_bright(level) if level else {}))
                else:
                    await self._light_off(eid, transition=fade)
                return
            now = (_percent(state) or lamp.level) if lamp.zones else lamp.level
            if before["on"]:
                goal = self._warm(before.get("rgb") or before["color"], min(1.0, (level or now) / now))
            lamp.leave = (clock(), fade, goal)
            await asyncio.sleep(fade + 0.05)
            if not before["on"]:
                if lamp.zones and before["color"] and level:
                    # while nothing can be seen, put its own color back, so that it comes on in it the next time
                    await self._light(eid, **_bright(1))
                    self._drop(lamp)
                    await asyncio.sleep(0.1)
                    await self._light(eid, **before["color"])
                    await asyncio.sleep(0.15)
                    self.engine.send(lamp, protocol.brightness(round(level)))
                await self._light_off(eid)
                await asyncio.sleep(0.3)
            # the lamp's own brightness goes back in the same moment as the channel closes
            last = [protocol.brightness(round(level))] if before["on"] and lamp.zones and level else []
            self._drop(lamp, *last)
            if before["on"]:
                await asyncio.sleep(0.1)
                await self._light(eid, **before["color"], **(_bright(level) if level else {}))
        finally:
            self.leaving.pop(eid, None)
            if self.lamps.get(eid) is lamp and not (asyncio.current_task() and asyncio.current_task().cancelling()):
                self._drop(lamp)

    @callback
    def _drop(self, lamp: Lamp, *last: bytes) -> None:
        """Forget a lamp right away."""
        eid = lamp.entity_id
        if self.lamps.get(eid) is not lamp:
            return
        del self.lamps[eid]
        self._missing.pop(eid, None)
        if task := self._tasks.pop(eid, None):
            task.cancel()
        if lamp.address:
            self.engine.drop(lamp, *last)
        self._changed()

    async def _drive(self, lamp: Lamp) -> None:
        """Move a bulb that fades by itself: one long fade after another, each a little longer than the wait."""
        eid = lamp.entity_id
        fresh, sent, busy = True, None, None
        while True:
            beat = min(max(render.FADES[lamp.mode] / self.speeds.of(lamp.mode), 0.45), 3.0)
            now = clock()
            end = (floor(now / beat) + 1) * beat
            if end - now < 0.25 * beat and not lamp.nudge.is_set():
                end += beat
            lamp.nudge.clear()
            color = lamp.look(end + 0.3)[0]
            sudden = lamp.mode in render.SUDDEN
            top = max(color)
            rgb = [round(v / top * 255) for v in color] if top > 0.004 else [0, 0, 1]
            light = max(1, min(100, round(top * lamp.level)))
            news = sent is None or light != sent[1] or max(abs(a - b) for a, b in zip(rgb, sent[0])) > 2
            available = (state := self.hass.states.get(eid)) and state.state != STATE_UNAVAILABLE
            # never pile up commands on a bulb that is slow to answer
            if news and available and now >= lamp.held and (busy is None or busy.done()):
                fade = FADE_IN * 0.7 if fresh else 0.1 if sudden and light > sent[1] + 35 else round(beat * 1.15, 1)
                if not fresh and render.unlike(rgb, sent[0]) > 0.4:
                    job = self._turn(lamp, sent[0], rgb, light, now, end + 0.3)
                else:
                    job = self._light(eid, rgb_color=rgb, transition=fade, **_bright(light))
                busy = self._job(job, f"fade {eid}")
                sent = (rgb, light)
                if fresh:
                    await self._until_on(lamp)
                    fresh = False
            try:
                async with asyncio.timeout(max(end - clock(), 0.05)):
                    await lamp.nudge.wait()
            except TimeoutError:
                pass

    async def _turn(self, lamp: Lamp, old: list[int], new: list[int], light: int, now: float, end: float) -> None:
        """Change to a very different color where the mode is darkest. Left to itself, a bulb would fade from red to green through a pale yellow."""
        low, when = min(((max(lamp.look(now + (end - now) * i / 8)[0]), i / 8) for i in range(9)), default=(0.0, 0.5))
        down = min(max(when, 0.25), 0.7) * (end - now) * 0.8
        dark = max(1, min(8, light, round(low * lamp.level)))
        up = max(end - now - down - 0.1, 0.25)
        steps = (
            ({"rgb_color": old, "transition": round(down, 1), **_bright(dark)}, down),
            ({"rgb_color": new, "transition": 0}, 0.08),
            ({"transition": round(up, 1), **_bright(light)}, 0),
        )
        for data, wait in steps:
            if self.lamps.get(lamp.entity_id) is not lamp or lamp.leave:
                return  # someone else took over, or the mode is ending
            self._job(self._light(lamp.entity_id, **data), f"turn {lamp.entity_id}")
            await asyncio.sleep(wait)

    async def _set_level(self, lamp: Lamp, level: float) -> None:
        lamp.level = level
        lamp.nudge.set()
        if lamp.zones and not lamp.brighten:
            await self._light(lamp.entity_id, **_bright(level))

    # helpers -------------------------------------------------------------------
    def _job(self, work: Coroutine, name: str) -> asyncio.Task:
        return self.entry.async_create_background_task(self.hass, work, f"govee_zones {name}")

    async def _light(self, eid: str, **data: Any) -> None:
        await self._call(SERVICE_TURN_ON, eid, data)

    async def _light_off(self, eid: str, **data: Any) -> None:
        await self._call(SERVICE_TURN_OFF, eid, data)

    async def _call(self, service: str, eid: str, data: dict[str, Any]) -> None:
        start = monotonic()
        try:
            await self.hass.services.async_call(LIGHT, service, {ATTR_ENTITY_ID: eid, **data}, blocking=True, context=self._mine)
        except HomeAssistantError as err:
            _LOGGER.debug("%s %s: %s", service, eid, err)
        count, total, worst = self._took.get(eid, (0, 0.0, 0.0))
        took = monotonic() - start
        self._took[eid] = (count + 1, total + took, max(worst, took))

    def timing(self) -> dict[str, Any]:
        """How steadily everything ran since the last time someone asked."""
        took, self._took = self._took, {}
        return {
            "zones": self.engine.timing(),
            "white": dict(self._white),
            "commands": {eid: {"count": n, "average_ms": round(total / n * 1000), "worst_ms": round(worst * 1000)} for eid, (n, total, worst) in took.items()},
        }

    async def _until_on(self, lamp: Lamp) -> None:
        for _ in range(50):
            if (state := self.hass.states.get(lamp.entity_id)) and state.state == STATE_ON:
                break
            await asyncio.sleep(0.1)
        lamp.lit = True

    def _rgb(self, lamp: Lamp) -> list[int]:
        return [round(v * 255) for v in render.full(lamp.look(clock())[0])]

    def _warm(self, source: State | dict | tuple | None, dim: float) -> render.RGB:
        """The color of a lamp before a mode, as red, green and blue."""
        rgb = None
        if isinstance(source, State):
            rgb = source.attributes.get("rgb_color")
            if rgb:
                self._before.setdefault(source.entity_id, {})["rgb"] = rgb
        elif isinstance(source, tuple | list):
            rgb = source
        elif source:
            rgb = _seen(source)
        return render.full(tuple(v / 255 for v in rgb or WARM), dim)

    # what others do to the lamps -------------------------------------------------
    @callback
    def _watch(self) -> None:
        if self._unwatch:
            self._unwatch()
            self._unwatch = None
        if self.lamps:
            self._unwatch = async_track_state_change_event(self.hass, list(self.lamps), self._on_state)

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        lamp = self.lamps.get(event.data[ATTR_ENTITY_ID])
        new = event.data["new_state"]
        if lamp and lamp.lit and new and new.state == STATE_OFF:
            self._drop(lamp)

    @callback
    def _on_command(self, event: Event) -> None:
        """Runs before the command reaches the lamp."""
        if not self.lamps or event.context.id == self._mine.id or event.data.get("domain") != LIGHT:
            return
        service, data = event.data.get("service"), event.data.get("service_data") or {}
        if service not in (SERVICE_TURN_ON, SERVICE_TURN_OFF, SERVICE_TOGGLE):
            return
        if data.get(ATTR_ENTITY_ID) == "all":
            hit = set(self.lamps)
        else:
            found = async_extract_referenced_entity_ids(self.hass, TargetSelection(data))
            hit = (found.referenced | found.indirectly_referenced) & set(self.lamps)
        for eid in hit:
            lamp = self.lamps[eid]
            if service != SERVICE_TURN_ON:
                lamp.held = clock() + 2  # not another frame, or the lamp could light up again
            elif COLORS & data.keys():
                self._picked(lamp, data)
            elif not lamp.leave:
                if (percent := data.get("brightness_pct")) is None and data.get("brightness") is not None:
                    percent = data["brightness"] / 2.55
                if percent:
                    lamp.level = max(1.0, float(percent))
                    lamp.nudge.set()
                elif lamp.zones and lamp.armed:
                    lamp.reopen = clock() + 0.3  # a bare "on" can close the channel

    @callback
    def _picked(self, lamp: Lamp, data: dict[str, Any]) -> None:
        """Someone chose a color: the lamp leaves its mode and takes it."""
        eid = lamp.entity_id
        if task := self.leaving.pop(eid, None):
            task.cancel()
        if not lamp.zones:
            self._drop(lamp)
            return
        # taken from the command, because the lamp ignores it while the channel is open
        color = {key: data[key] for key in COLORS & data.keys()}
        self._before[eid] = {"on": True, "color": color, "level": None, "rgb": _seen(color)}
        lamp.mode, lamp.paint = "", list(lamp.shown)
        self.leaving[eid] = self._job(self._take(lamp, data), f"pick {eid}")
        self._changed()

    async def _take(self, lamp: Lamp, data: dict[str, Any]) -> None:
        eid = lamp.entity_id
        await asyncio.sleep(0.2)  # by now Home Assistant knows the new brightness
        self._before[eid]["level"] = data.get("brightness_pct") or _percent(self.hass.states.get(eid))
        await self._end(lamp, FADE_PICK)

    @callback
    def _on_time(self, _now: Any) -> None:
        """Some models do not answer while the channel is open; that does not make them unavailable."""
        for eid, lamp in list(self.lamps.items()):
            if lamp.address:
                if device := self._device(eid):
                    lamp.address = device.ip
                    if hasattr(device, "update_lastseen"):
                        device.update_lastseen()
                continue
            state = self.hass.states.get(eid)
            if state and state.state != STATE_UNAVAILABLE:
                self._missing.pop(eid, None)
            elif clock() - self._missing.setdefault(eid, clock()) > GONE:
                self._drop(lamp)


@websocket_api.websocket_command({vol.Required("type"): "govee_zones/timing"})
@callback
def _timing(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Tell how steadily the light runs."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    connection.send_result(msg["id"], entries[0].runtime_data.timing() if entries else {})

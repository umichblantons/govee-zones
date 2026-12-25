"""Decides what plays where, and hands every lamp back the way it was."""

import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
import logging
from math import ceil
from time import monotonic
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_CALL_SERVICE,
    EVENT_STATE_CHANGED,
    SERVICE_TOGGLE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, ServiceCall, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.util.color import (
    COLORS as COLOR_NAMES,
    color_hs_to_RGB,
    color_name_to_rgb,
    color_temperature_to_rgb,
    color_xy_to_RGB,
)

from . import protocol, render
from .const import ALIVE, DOMAIN, FADE_IN, FADE_OUT, FADE_PICK, GONE, HABITS, MODELS, SOURCE, WARM, Habits
from .engine import SETTLE, Engine, Lamp, Speeds, clock, deepen, led

_LOGGER = logging.getLogger(__name__)
AMBER = (1.0, 0.5, 0.0)  # a pure color to start from when a mode has none
STEP = 0.08  # seconds between two looks into the future of a bulb

LIGHT = "light"
# anything in a light command that sets a color of its own
COLORS = {
    "color_name", "color_temp", "color_temp_kelvin", "effect", "hs_color", "kelvin", "profile",
    "rgb_color", "rgbw_color", "rgbww_color", "white", "xy_color",
}


LEVELS = {"brightness", "brightness_pct", "brightness_step", "brightness_step_pct", "profile", "white"}
CALM = 3  # seconds a light has to stay as it is before that counts as its own color

COLOR = {
    vol.Exclusive("color_temp_kelvin", "color"): vol.All(vol.Coerce(int), vol.Range(min=1000, max=12000)),
    vol.Exclusive("hs_color", "color"): vol.All(vol.ExactSequence((vol.All(vol.Coerce(float), vol.Range(0, 360)), vol.All(vol.Coerce(float), vol.Range(0, 100)))), vol.Coerce(tuple)),
    vol.Exclusive("rgb_color", "color"): vol.All(vol.ExactSequence((cv.byte,) * 3), vol.Coerce(tuple)),
}
USUAL = vol.All(vol.Schema({vol.Required(ATTR_ENTITY_ID): cv.entity_ids, **COLOR}), cv.has_at_least_one_key("color_temp_kelvin", "hs_color", "rgb_color"))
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
        self._trace: deque[list] = deque(maxlen=900)  # what every bulb was told, and what it said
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
        self._store = Store(hass, 1, DOMAIN)
        self._own: dict[str, dict[str, Any]] = {}  # the color and brightness every lamp has when nothing plays
        self._wrong: dict[str, set[str]] = {}  # lamps that went out in the middle of a mode, and what of it they would come back with
        self._calm: dict[str, Callable[[], None]] = {}

    async def start(self) -> None:
        saved = await self._store.async_load() or {}
        self._own, self._wrong = saved.get("own", {}), {eid: set(parts) for eid, parts in saved.get("wrong", {}).items()}
        self.engine.start()
        self.hass.services.async_register(DOMAIN, "speed", self._on_speed, SPEED)
        self.hass.services.async_register(DOMAIN, "usual", self._on_usual, USUAL)
        self.entry.async_on_unload(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_light, event_filter=self._is_light))
        websocket_api.async_register_command(self.hass, _timing)
        self.entry.async_on_unload(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._on_command))
        self.entry.async_on_unload(async_track_time_interval(self.hass, self._on_time, ALIVE, name="Govee Zones"))

    def stop(self) -> None:
        for cancel in self._calm.values():
            cancel()
        self._calm.clear()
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
            if not lamp.address and lamp.mode and (habits := self._habits(eid)).deep:
                shown = [tuple((v / 255) ** (1 / 2.2) * max(c) for v in self._bulb(lamp, habits, c)[0]) for c in shown]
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

    async def _on_usual(self, call: ServiceCall) -> None:
        """Say which color a lamp has when nothing plays. It is not switched on for that: it has the color when it comes on the next time."""
        color = {key: call.data[key] for key in ("color_temp_kelvin", "hs_color", "rgb_color") if key in call.data}
        for eid in call.data[ATTR_ENTITY_ID]:
            self._own[eid] = {"level": None} | self._own.get(eid, {}) | {"color": color}
            if eid in self.lamps:
                self._before[eid] = {"on": True, "level": None} | self._before.get(eid, {}) | {"color": color, "rgb": None}
            elif self._off(eid):
                self._wrong.setdefault(eid, set()).add("color")
        self._save()

    async def play(self, eid: str, mode: str, along: list[float], alone: bool, level: float, zones: int | None = None) -> None:
        """Start a mode on a lamp, or adjust the one that is playing."""
        lamp = self.lamps.get(eid)
        if not any(other.mode == mode and not other.leave for other in self.lamps.values()):
            self.speeds.begin(mode, FADE_IN)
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
        lamp.exact = True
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
        if entity is None:
            return None
        found = [
            device
            for entry in self.hass.config_entries.async_loaded_entries(SOURCE)
            for device in getattr(entry.runtime_data, "devices", None) or []
        ]
        if entity.platform == SOURCE:
            return next((d for d in found if d.fingerprint == entity.unique_id), None)
        # added another way, through Matter for example: it can still take colors directly when it is the only one of its model
        same = [d for d in found if d.sku == self._model(eid)]
        return same[0] if len(same) == 1 else None

    def _model(self, eid: str) -> str | None:
        entity = er.async_get(self.hass).async_get(eid)
        device = dr.async_get(self.hass).async_get(entity.device_id) if entity and entity.device_id else None
        return device.model if device else None

    def _habits(self, eid: str) -> Habits:
        """How a bulb behaves. One that is not known is taken to fade the way it is told."""
        return HABITS.get(self._model(eid) or "", Habits())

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
            starting=True,
        )

    async def _begin(self, lamp: Lamp) -> None:
        eid = lamp.entity_id
        state = self.hass.states.get(eid)
        was_on = lamp.lit
        own = self._own.get(eid)
        if was_on and eid not in self._wrong:
            own = {"color": _color(state), "level": _percent(state)}
            if lamp.mode and own != self._own.get(eid):
                self._own[eid] = dict(own)
                self._save()
        self._wrong.pop(eid, None)
        self._before[eid] = {"on": was_on} | (own or {"color": {}, "level": None})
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
                self._before[eid] |= {key: self._before[eid][key] or value for key, value in (("color", _color(state)), ("level", _percent(state)))}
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
                behind = self._off(eid)
                await self._light(eid, **_bright(lamp.level))  # so that Home Assistant knows, too
                if behind:  # it switched the lamp on once more, and that closes the channel
                    lamp.reopen = clock() + 0.3
        lamp.starting = False

    def _off(self, eid: str) -> bool:
        return bool(state := self.hass.states.get(eid)) and state.state == STATE_OFF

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
            if not getattr(device, "temperature_color", 0) and not self._off(eid):
                self._white[eid] = f"off after {attempt}"
                return
            self._white[eid] = f"still on after {attempt}"

    async def _end(self, lamp: Lamp, fade: float) -> None:
        eid = lamp.entity_id
        before = self._before.get(eid) or {"on": True, "color": {}, "level": None}
        state = self.hass.states.get(eid)
        level = lamp.level if before["level"] and lamp.mode in render.EVEN else before["level"]
        if task := self._tasks.pop(eid, None):
            task.cancel()
        goal = (0.0, 0.0, 0.0)
        lamp.leave = (clock(), fade, goal)  # from now on nothing else changes this lamp
        try:
            if not lamp.address:
                if before["on"]:
                    await self._light(eid, transition=fade, **before["color"], **(_bright(level) if level else {}))
                    return
                if before["color"]:
                    # its own color comes back before it goes out, or it would come on in a color of the mode the next time
                    await self._light(eid, transition=fade if self._habits(eid).fade else 0, **before["color"], **_bright(level or lamp.level))
                    await asyncio.sleep(fade)
                await self._light_off(eid, transition=fade)
                await self._until_off(eid)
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
        """Move a bulb that is driven through Home Assistant: small steps, each as soon as the one before is done."""
        eid, habits = lamp.entity_id, self._habits(lamp.entity_id)
        fresh, sent = True, None
        while True:
            lamp.nudge.clear()
            now = clock()
            seen = self._ahead(lamp, habits)
            even = lamp.mode in render.EVEN
            wait = max(habits.every, 0.5) if even else habits.every  # it may run all evening, and a bulb glides from step to step
            state = self.hass.states.get(eid)
            if state and state.state != STATE_UNAVAILABLE and now >= lamp.held:
                swap = next((i for i in range(1, len(seen)) if self._clash(seen[i - 1][1], seen[i][1], habits)), 0)
                if swap and not lamp.sudden:
                    if (left := seen[swap][0] - (0.2 if lamp.mode in render.LIT else habits.dark) - habits.turn) > 0:
                        wait = min(wait, left)  # be back in time
                    elif sent:
                        sent = await self._swap(lamp, habits, sent, now + seen[swap][0])
                        continue
                moment, color = max(seen[: 1 + round(wait / STEP)], key=lambda s: max(s[1])) if lamp.sudden else seen[0]
                rgb, light = self._bulb(lamp, habits, color)
                if sent is None or abs(light - sent[1]) > 1 or max(abs(a - b) for a, b in zip(rgb, sent[0])) > 3:
                    same = sent is not None and max(abs(a - b) for a, b in zip(rgb, sent[0])) <= 3
                    fade = FADE_IN * 0.7 if fresh else wait if habits.fade and not (lamp.sudden and light > sent[1] + 35) else 0
                    await self._light(eid, **({} if same else {"rgb_color": rgb}), transition=round(fade, 1), **({} if even and not fresh and sent[1] == light else _bright(light)))
                    sent = (sent[0] if same else rgb, light)
                    if fresh:
                        await self._until_on(lamp)
                        lamp.starting = fresh = False
            if beat := render.BEATS.get(lamp.mode):
                wait = self._until_beat(lamp, habits, beat, wait)
            try:
                async with asyncio.timeout(max(now + wait - clock(), 0.05)):
                    await lamp.nudge.wait()
            except TimeoutError:
                pass

    @staticmethod
    def _clash(a: render.RGB, b: render.RGB, habits: Habits) -> bool:
        """Opposite colors, one right after the other, and bright enough to see what is in between. A bulb that takes its time to change its color
        would still do so when the mode is bright again, so it needs help even where the mode goes dark by itself."""
        return render.unlike(a, b) > 0.4 and min(max(a), max(b)) > (0.02 if habits.turn else 0.25)

    def _ahead(self, lamp: Lamp, habits: Habits) -> list[tuple[float, render.RGB]]:
        """The next moments of a lamp, counted from when a command sent now can be seen."""
        now = clock() + habits.lag
        return [(i * STEP, lamp.look(now + i * STEP)[0]) for i in range(ceil((habits.every + habits.dark + habits.turn) / STEP) + 2)]

    def _until_beat(self, lamp: Lamp, habits: Habits, beat: float, wait: float) -> float:
        """How long to wait so that the next command shows on a beat, or halfway between two."""
        speed = self.speeds.of(lamp.mode)
        half = beat / 2 * (1 if beat / 2 / speed >= wait * 0.9 else 2)
        shown = self.speeds.at(lamp.mode, clock() + habits.lag) - 0.12  # brightest a moment after the beat
        left = (half - shown % half) / speed
        return left if left > 0.1 else left + half / speed

    def _bulb(self, lamp: Lamp, habits: Habits, color: render.RGB) -> tuple[list[int], int]:
        """What to tell a bulb so that it looks like the Govee lamps next to it."""
        top = max(color)
        if top < 0.004:
            return [0, 0, 1], 1
        power = led(color)
        whole = led(render.full(color))  # the same at any brightness, or a bulb would get a new color with every step
        r, g, b = (v / max(whole) for v in whole)
        if (low := min(r, g, b)) == 0:
            b += habits.cool * g * (1 - r)
            low = min(r, g, b)
            r, g, b = r - low, g - low, b - low  # what is pure stays pure, or its white LEDs would join in
        if habits.deep:
            r, g, b = deepen((r, g, b))
        most = max(r, g, b)
        # what is as bright to the eye as a small globe can take without looking white; white itself may be as bright as it likes
        clear = 1 - (1 - min(1.0, habits.clear * most / (0.21 * r + 0.72 * g + 0.07 * b))) * (1 - min(r, g, b) / most)
        rgb = [round((v / most) ** (1 / habits.gamma) * 255) for v in (r, g, b)]
        if lamp.mode in render.EVEN:
            return rgb, max(1, round(clear**habits.glow * lamp.level))
        return rgb, max(1, min(100, round((max(power) / 255 * clear) ** habits.glow * lamp.level)))

    async def _swap(self, lamp: Lamp, habits: Habits, sent: tuple[list[int], int], when: float) -> tuple[list[int], int]:
        """Change to a very different color at a certain moment, in the dark. Left to itself, a bulb would go from red to green through a pale yellow."""
        lit = render.LIT.get(lamp.mode)  # some modes only get dim for it
        dark = max(1, round(lit * sent[1] if lit else 0.06 * lamp.level))
        await self._light(lamp.entity_id, transition=0.2 if habits.fade else 0, **_bright(dark))
        await asyncio.sleep(max(when - habits.turn - clock(), 0))
        now = clock()
        soon = [c for ahead, c in self._ahead(lamp, habits) if -STEP / 2 < now + ahead - when <= habits.every - STEP / 2]
        rgb, light = self._bulb(lamp, habits, max(soon, key=max))
        if habits.fade or habits.turn:
            dark = max(1, round(0.75 * light)) if lit else dark  # the mode itself is a little dimmer here
            await self._light(lamp.entity_id, rgb_color=rgb, transition=0, **_bright(dark))
            await asyncio.sleep(max(when - clock(), 0))
        await self._light(lamp.entity_id, **({} if habits.turn else {"rgb_color": rgb}), transition=0.3 if habits.fade else 0, **_bright(light))
        await asyncio.sleep(habits.every)  # by then the mode is out of the dark as well
        return rgb, light

    async def _set_level(self, lamp: Lamp, level: float) -> None:
        lamp.level = level
        lamp.nudge.set()
        if lamp.zones and not lamp.brighten:
            await self._light(lamp.entity_id, **_bright(level))

    # helpers -------------------------------------------------------------------
    def _job(self, work: Coroutine, name: str) -> asyncio.Task:
        return self.entry.async_create_background_task(self.hass, work, f"govee_zones {name}")

    async def _light(self, eid: str, **data: Any) -> None:
        if (lamp := self.lamps.get(eid)) and not lamp.address:
            self._trace.append([round(clock(), 2), eid, "told", data.get("rgb_color"), data.get("brightness"), data.get("transition")])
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

    def timing(self, trace: bool = False) -> dict[str, Any]:
        """How steadily everything ran since the last time someone asked."""
        took, self._took = self._took, {}
        return ({"trace": list(self._trace)} if trace else {}) | {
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

    async def _until_off(self, eid: str) -> None:
        """Bulbs say a moment later that they are off, and who waits for the end of a mode wants to know how it ended."""
        for _ in range(20):
            if self._off(eid):
                break
            await asyncio.sleep(0.1)

    def _rgb(self, lamp: Lamp) -> list[int]:
        return [round(v * 255) for v in render.full(lamp.look(clock())[0])]

    def _warm(self, source: State | dict | tuple | None, dim: float) -> render.RGB:
        """The color of a lamp before a mode, as red, green and blue."""
        rgb = None
        if isinstance(source, State):
            rgb = source.attributes.get("rgb_color")
            before = self._before.setdefault(source.entity_id, {})
            if rgb and before.get("color") == _color(source):  # not if that is left over from another mode
                before["rgb"] = rgb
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
        if lamp is None or new is None:
            return
        if not lamp.address:
            self._trace.append([round(clock(), 2), lamp.entity_id, "says", new.attributes.get("hs_color"), new.attributes.get("brightness")])
        if lamp.lit and new.state == STATE_OFF and not lamp.starting:
            if lamp.mode and not lamp.leave and self._own.get(lamp.entity_id):
                self._wrong[lamp.entity_id] = {"color", "level"}
                self._save()
            self._drop(lamp)

    @callback
    def _on_command(self, event: Event) -> None:
        """Runs before the command reaches the lamp."""
        if not (self.lamps or self._wrong) or event.context.id == self._mine.id or event.data.get("domain") != LIGHT:
            return
        service, data = event.data.get("service"), event.data.get("service_data") or {}
        if service not in (SERVICE_TURN_ON, SERVICE_TURN_OFF, SERVICE_TOGGLE):
            return
        if data.get(ATTR_ENTITY_ID) == "all":
            hit = {*self.lamps, *self._wrong}
        else:
            found = async_extract_referenced_entity_ids(self.hass, TargetSelection(data))
            hit = (found.referenced | found.indirectly_referenced) & {*self.lamps, *self._wrong}
        for eid in hit:
            if (lamp := self.lamps.get(eid)) is None:
                if service != SERVICE_TURN_OFF:  # what someone asks for is right
                    self._wrong[eid] -= ({"color"} if COLORS & data.keys() else set()) | ({"level"} if LEVELS & data.keys() else set())
                continue
            if service != SERVICE_TURN_ON:
                lamp.starting = False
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

    # what a lamp is like when nothing plays ---------------------------------------
    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"own": self._own, "wrong": {eid: sorted(parts) for eid, parts in self._wrong.items()}}, 5)

    @callback
    def _is_light(self, data: dict[str, Any]) -> bool:
        return data["entity_id"].startswith("light.") and (new := data["new_state"]) is not None and new.state == STATE_ON

    @callback
    def _on_light(self, event: Event) -> None:
        """A light is on, or changed while it was."""
        eid = event.data[ATTR_ENTITY_ID]
        if eid in self.lamps or not (eid in self._own or (model := self._model(eid)) in HABITS or model in MODELS):
            return
        if eid in self._wrong:
            if (old := event.data["old_state"]) is None or old.state != STATE_ON:
                self._job(self._right(eid), f"right {eid}")
            return
        if cancel := self._calm.pop(eid, None):
            cancel()

        @callback
        def learn(_now: Any) -> None:
            self._calm.pop(eid, None)
            state = self.hass.states.get(eid)
            if eid in self.lamps or eid in self._wrong or state is None or state.state != STATE_ON:
                return
            own = {"color": _color(state), "level": _percent(state)}
            if own != self._own.get(eid):
                self._own[eid] = own
                self._save()

        self._calm[eid] = async_call_later(self.hass, CALM, learn)

    async def _right(self, eid: str) -> None:
        """A lamp comes on again after it went out in the middle of a mode: back to its own color, unless a mode or someone else has other plans."""
        await asyncio.sleep(0.15)
        if eid in self.lamps or eid not in self._wrong:
            return
        parts, own = self._wrong.pop(eid), self._own.get(eid) or {}
        self._save()
        data = dict(own.get("color") or {}) if "color" in parts else {}
        if "level" in parts and own.get("level"):
            data |= _bright(own["level"])
        if data:
            await self._light(eid, **data)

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


@websocket_api.websocket_command({vol.Required("type"): "govee_zones/timing", vol.Optional("trace", default=False): bool})
@callback
def _timing(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Tell how steadily the light runs."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    connection.send_result(msg["id"], entries[0].runtime_data.timing(msg["trace"]) if entries else {})

"""Paints the lamps many times a second, from a thread of its own.

Home Assistant can be busy for a second or two at a time. The thread only needs
the clock, the list of lamps and a socket, so the light keeps moving.
"""

import asyncio
from dataclasses import dataclass, field
import logging
from math import exp
import socket
import threading
import time
from zlib import crc32

from . import protocol, render

_LOGGER = logging.getLogger(__name__)

EPOCH = 1_766_000_000  # a recent moment, so the numbers stay small and exact
SETTLE = 0.3  # a lamp needs a moment after the channel opens
RENEW = 300.0  # opened again now and then, in case the lamp lost its power in between
ZONES, WHOLE = 0.02, 0.1  # seconds between frames: a lamp with zones, one with a single color
# (Wi-Fi hands a dozing lamp its frames in bunches; the more there are, the more evenly it moves)

GAMMA = 1.8  # an LED at half power looks much brighter than half; this makes fades look even
HUE = 2.2  # the same for the balance between red, green and blue
BALANCE = (1.0, 0.69, 0.94)  # green LEDs are much brighter than red ones; without this, gold comes out lemon and cyan nearly white

PALE = 0.35  # how much of its power pure green gives up

type Color = tuple[float, float, float]


def clock() -> float:
    return time.time() - EPOCH


def led(color: Color, pale: float = PALE) -> list[int]:
    """What an LED needs to look like this color."""
    top = max(color)
    if top <= 0:
        return [0, 0, 0]
    parts = [(v / top) ** HUE * k for v, k in zip(color, BALANCE)]
    # pure green is so bright to the eye that it washes out to mint next to other colors; yellow, cyan and white are not touched
    clear = max(0.0, color[1] - max(color[0], color[2])) / top
    light = top**GAMMA * (1 - pale * clear) * 255 / max(parts)
    return [round(v * light) for v in parts]


def deepen(parts: tuple[float, float, float]) -> tuple[float, float, float]:
    """The same light without anything milky in it, for LEDs behind frosted glass. White goes, and what is almost white turns icy blue. Colors between
    two LEDs move to the stronger one: gold to orange, mint and cyan to blue. Violet and pink are deep already."""
    most = max(parts)
    if most <= 0:
        return parts
    white = min(v / k for v, k in zip(parts, BALANCE))
    ice = white * white / most
    r, g, b = (v - white * k + ice * i for v, k, i in zip(parts, BALANCE, (0, 1.35, 1)))
    low = min(r, g, b)
    r, g, b = r - low, (g - low) * (0.46 if b > r else 1), b - low
    top = max(r, g, b)
    if g == top:
        r, b = top * (r / top) ** 3, top * (b / top) ** 3
    else:
        g = g * g / top
    return r / top * most, g / top * most, b / top * most


CALM = 0.09  # seconds


class Speeds:
    """A clock for every mode. It can run faster or slower, and changing its speed never makes the light jump."""

    def __init__(self) -> None:
        self._modes: dict[str, tuple[float, float, float]] = {}  # real time, mode time, speed

    def at(self, mode: str, now: float) -> float:
        start, shown, speed = self._modes.get(mode, (0.0, 0.0, 1.0))
        return shown + (now - start) * speed

    def of(self, mode: str) -> float:
        return self._modes.get(mode, (0.0, 0.0, 1.0))[2]

    def begin(self, mode: str, lead: float) -> None:
        """Start a mode with its first bar, so many seconds from now."""
        speed = self.of(mode)
        self._modes[mode] = (clock(), -lead * speed, speed)

    def set(self, mode: str, speed: float) -> None:
        speed = min(speed, render.FASTEST.get(mode, speed))
        if speed != self.of(mode):
            now = clock()
            self._modes[mode] = (now, self.at(mode, now), speed)


@dataclass
class Lamp:
    """One lamp and what it is doing."""

    entity_id: str
    address: str | None = None  # None: a bulb that is driven through Home Assistant
    speeds: Speeds = field(default_factory=Speeds)
    zones: int = 0  # 0: the lamp has one color
    columns: int = 1
    along: tuple[float, ...] = (0.0,)
    alone: bool = False
    mode: str = ""
    level: float = 100.0
    paint: list[Color] | None = None
    exact: bool = False  # show the painted colors as they are

    lit: bool = False
    starting: bool = False  # what the lamp says about itself can still be from before it was switched on
    held: float = 0.0  # no frames until this moment
    shown: list[Color] = field(default_factory=list)
    mix: tuple[float, float, list[Color]] | None = None  # start, seconds, from
    leave: tuple[float, float, Color] | None = None  # start, seconds, to
    armed: float = 0.0
    reopen: float = 0.0  # open the channel again at this moment
    brighten: bool = False  # bring the lamp's own brightness to level with the next frame
    due: float = 0.0
    sent: tuple | None = None
    calm: tuple[float, list[list[float]], list[list[float]]] | None = None  # when, and the light of every zone after one and two rounds of smoothing
    nudge: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.seed = crc32(self.entity_id.encode()) % 89 / 9
        self.stands: list[render.Zone] = []
        self.pause = ZONES if self.zones else WHOLE
        self.shape()

    def shape(self) -> None:
        """Work out where every zone stands."""
        count = max(self.zones, 1)
        each = max(count // self.columns, 1)
        gap = 1 / (each - 1) if each > 1 else 1.0
        self.stands = []
        lies = each > 1 and len(self.along) == 2 * self.columns  # where every column starts and ends: the lamp lies flat
        for i in range(count):
            column = min(i // each, self.columns - 1)
            if lies:
                start, end = self.along[2 * column : 2 * column + 2]
                place = start + (end - start) * (i - column * each) * gap
                middle = (start + end) / 2
                self.stands.append(
                    render.Zone(
                        along=place,
                        gap=gap,
                        seed=self.seed,
                        side=(1 if column else -1) if self.columns == 2 else 0,
                        route=middle + render.FLAT * (place - middle),
                        home=middle,
                        run=(i - column * each) * gap if end >= start else 1 - (i - column * each) * gap,
                    )
                )
                continue
            along = self.along[min(column, len(self.along) - 1)]
            up = (i - column * each) * gap if each > 1 else 0.5
            side = (1 if column else -1) if self.columns == 2 else 0
            self.stands.append(
                render.Zone(
                    along=along,
                    up=up,
                    gap=gap,
                    tall=each > 1,
                    alone=self.alone,
                    seed=self.seed + column * 2.7,
                    side=side,
                    route=render.route(along, up, each > 1, side),
                    home=along,
                    run=up,
                )
            )

    @property
    def sudden(self) -> bool:
        return self.mode in render.SUDDEN

    def look(self, now: float) -> list[Color]:
        """The color of every zone, without fades."""
        if self.paint:
            return [self.paint[i % len(self.paint)] for i in range(len(self.stands))]
        t = self.speeds.at(self.mode, now)
        return [render.look(self.mode, t, zone) for zone in self.stands]

    def smooth(self, now: float, light: list[list[int]]) -> list[list[int]]:
        """Take the edge off everything that happens in a zone. Without it an eye sees each of the few zones of a lamp change by itself."""
        if self.sudden or self.exact or not self.calm or len(self.calm[1]) != len(light) or now - self.calm[0] > 0.5:
            self.calm = (now, [list(map(float, c)) for c in light], [list(map(float, c)) for c in light])
            return light
        step = 1 - exp(-(now - self.calm[0]) / CALM)
        once = [[old + (new - old) * step for old, new in zip(a, b)] for a, b in zip(self.calm[1], light)]
        twice = [[old + (new - old) * step for old, new in zip(a, b)] for a, b in zip(self.calm[2], once)]
        self.calm = (now, once, twice)
        return [[round(v) for v in c] for c in twice]

    def frame(self, t: float) -> list[Color]:
        """The color of every zone now."""
        now = self.look(t if self.sudden or not self.zones else t + 2 * CALM)  # smoothing takes that long
        if self.mix:
            start, span, old = self.mix
            x = render.ease((t - start) / span)
            if x >= 1:
                self.mix = None
            else:
                now = [render.mix(old[min(i, len(old) - 1)], c, x) for i, c in enumerate(now)]
        if self.leave:
            start, span, goal = self.leave
            x = render.ease((t - start) / span)
            now = [render.mix(c, goal, x) for c in now]
        self.shown = now
        return now


class Engine:
    """Keeps the frames coming."""

    def __init__(self) -> None:
        self.lamps: dict[str, Lamp] = {}
        self._wake = threading.Condition()
        self._running = False
        self._thread: threading.Thread | None = None
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.setblocking(False)
        self._timing = [0, 0, 0.0]  # frames, late ones, longest delay

    def send(self, lamp: Lamp, *packets: bytes) -> None:
        for packet in packets:
            try:
                self._socket.sendto(packet, (lamp.address, protocol.PORT))
            except OSError as err:  # a dropped frame is not worth stopping for
                _LOGGER.debug("%s: %s", lamp.entity_id, err)

    def timing(self) -> dict[str, float]:
        """How steadily the frames went out since the last time someone asked."""
        frames, late, worst = self._timing
        self._timing = [0, 0, 0.0]
        return {"frames": frames, "late": late, "worst_ms": round(worst * 1000)}

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, name="govee_zones", daemon=True)
        self._thread.start()

    def add(self, lamp: Lamp) -> None:
        """Start painting a lamp."""
        with self._wake:
            now = clock()
            lamp.armed = 0
            lamp.calm = None
            lamp.sent = None
            lamp.due = now
            self.lamps[lamp.entity_id] = lamp
            self._wake.notify()

    def drop(self, lamp: Lamp, *last: bytes) -> None:
        """Stop painting a lamp and give it back its ordinary color."""
        with self._wake:
            if self.lamps.get(lamp.entity_id) is lamp:
                del self.lamps[lamp.entity_id]
        if lamp.zones:
            self.send(lamp, *last, protocol.channel(False))

    def stop(self) -> None:
        with self._wake:
            self._running = False
            self._wake.notify()
        if self._thread:
            self._thread.join(2)
        for lamp in list(self.lamps.values()):
            self.drop(lamp)
        self._socket.close()

    def _run(self) -> None:
        while True:
            with self._wake:
                if not self._running:
                    return
                lamps = list(self.lamps.values())
                now = clock()
                pause = min((lamp.due - now for lamp in lamps), default=60)
                if pause > 0:
                    self._wake.wait(min(pause, 60))
                    continue
            for lamp in lamps:
                if lamp.due <= now:
                    self._timing[0] += 1
                    self._timing[1] += now - lamp.due > 0.03
                    self._timing[2] = max(self._timing[2], now - lamp.due)
                    # keep the beat, but do not rush to catch up after a stall
                    lamp.due = max(lamp.due + lamp.pause, now + lamp.pause / 2)
                    try:
                        self._paint(lamp, clock())
                    except Exception:
                        _LOGGER.exception("Could not paint %s", lamp.entity_id)
                        lamp.due = now + 5

    def _paint(self, lamp: Lamp, now: float) -> None:
        if now < lamp.held:
            return
        if lamp.zones and (now - lamp.armed > RENEW or 0 < lamp.reopen <= now):
            first = not lamp.armed
            lamp.armed = now
            lamp.reopen = 0.0
            self._put(lamp, protocol.channel(True))
            if first:
                lamp.held = now + SETTLE
                if lamp.mix:
                    lamp.mix = (lamp.held, *lamp.mix[1:])
                return
        frame = lamp.frame(now)
        if lamp.zones:
            self._put(lamp, protocol.zones(lamp.smooth(now, [led(c, 0 if lamp.exact else PALE) for c in frame])))
            if lamp.brighten:
                lamp.brighten = False
                self._put(lamp, protocol.brightness(round(lamp.level)))
            return
        # one color: full strength color, and the lamp's own brightness for the rest
        color = frame[0]
        top = max(color)
        rgb = tuple(led(render.full(color)))
        light = max(1, min(100, round(top * lamp.level)))
        old = lamp.sent
        if old is None or max(abs(a - b) for a, b in zip(rgb, old[0])) > 1:
            self._put(lamp, protocol.color(rgb))
        else:
            rgb = old[0]
        if old is None or light != old[1]:
            self._put(lamp, protocol.brightness(light))
        lamp.sent = (rgb, light)

    def _put(self, lamp: Lamp, packet: bytes) -> None:
        # a lamp that was dropped a moment ago must not get another frame
        with self._wake:
            if self.lamps.get(lamp.entity_id) is lamp and clock() >= lamp.held:
                self.send(lamp, packet)

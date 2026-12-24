"""A pretend Govee lamp that behaves the way the real ones do on the local network."""

import base64
import json
import socket
import threading
import time


class FakeLamp:
    """Listens on its own loopback address and remembers what it showed."""

    def __init__(self, ip: str, sku: str, on: bool = True, brightness: int = 40, kelvin: int = 3000, silent: bool = False) -> None:
        self.ip, self.sku, self.silent = ip, sku, silent
        self.fingerprint = f"AA:BB:CC:DD:EE:{int(ip.rsplit('.', 1)[1]):02X}"
        self.on, self.brightness, self.kelvin, self.rgb = on, brightness, kelvin, (255, 180, 107)
        self.armed, self.ready, self.frame = False, 0.0, None
        self.log: list[tuple] = []  # time, event, detail
        self.seen: list[tuple] = []  # time, on, armed, brightness, zones
        self.deaf = 0.0  # seconds after being switched on in which it ignores colors, like a real H6076
        self.stale = 0.0  # seconds after being switched on in which it still says that it is off, like a real H1630
        self.since = 0.0
        self.pale = 0  # frames that shone on top of lit white LEDs
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind((ip, 4003))
        self._socket.settimeout(0.1)
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._run = False
        self._thread.join()
        self._socket.close()

    def tell(self, message: dict) -> None:
        self._socket.sendto(json.dumps({"msg": message}).encode(), ("127.0.0.1", 4002))

    def announce(self) -> None:
        self.tell({"cmd": "scan", "data": {
            "ip": self.ip, "device": self.fingerprint, "sku": self.sku, "bleVersionHard": "1", "bleVersionSoft": "1",
            "wifiVersionHard": "1", "wifiVersionSoft": "1"}})

    def _loop(self) -> None:
        while self._run:
            try:
                raw, _ = self._socket.recvfrom(4096)
            except TimeoutError:
                continue
            now = time.time()
            message = json.loads(raw)["msg"]
            self._handle(now, message["cmd"], message["data"])
            zones = self.frame if self.armed else [self.rgb]
            self.seen.append((now, self.on, self.armed, self.brightness, zones))

    def _handle(self, now: float, cmd: str, data: dict) -> None:
        if cmd == "devStatus":
            if not (self.silent and self.armed):
                self.tell({"cmd": "devStatus", "data": {
                    "onOff": int(self.on and now - self.since >= self.stale), "brightness": self.brightness,
                    "color": dict(zip("rgb", self.rgb)), "colorTemInKelvin": self.kelvin}})
            return
        if cmd == "razer":
            return self._razer(now, base64.b64decode(data["pt"]))
        self.log.append((now, cmd, data))
        if cmd == "turn" and data["value"] and not self.on:
            self.since = now
        if cmd == "colorwc" and now - self.since < self.deaf:
            return
        if cmd == "turn":
            self.on = bool(data["value"])
            self.armed = False  # a power command closes the channel
        elif cmd == "brightness":
            self.brightness = data["value"]
        elif cmd == "colorwc" and (not self.armed or data["colorTemInKelvin"]):
            self.kelvin = data["colorTemInKelvin"]
            self.rgb = tuple(data["color"][c] for c in "rgb")
            if self.kelvin:
                self.armed = False
                self.rgb = (255, 180, 107)
        elif cmd == "colorwc":
            self.log.append((now, "ignored", data))

    def _razer(self, now: float, raw: bytes) -> None:
        check = 0
        for byte in raw[:-1]:
            check ^= byte
        assert raw[0] == 0xBB and check == raw[-1] and int.from_bytes(raw[1:3], "big") == len(raw) - 5, raw.hex()
        if raw[3] == 0xB1:
            self.log.append((now, "arm" if raw[4] else "disarm", None))
            if raw[4] and not self.armed:
                self.ready, self.frame = now + 0.15, None
            self.armed = bool(raw[4])
        elif raw[3] == 0xB0 and not self.on:
            self.log.append((now, "frame while off", None))
        elif raw[3] == 0xB0 and self.armed and now >= self.ready:
            assert len(raw) == 7 + 3 * raw[5]
            self.pale += self.kelvin > 0  # opening the channel does not switch the white LEDs off
            self.frame = [tuple(raw[6 + i * 3 : 9 + i * 3]) for i in range(raw[5])]
        elif raw[3] == 0xB0:
            self.log.append((now, "lost frame", None))

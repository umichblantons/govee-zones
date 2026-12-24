"""The local network messages Govee lamps understand.

Everything goes to the lamp's own address on the local network. The fast
per-zone channel ("razer") is documented by OpenRGB and Govee Toolkit:

    BB <length, 2 bytes> <what> <payload> <all bytes before, XORed together>

    what B1, payload 1 or 0   opens or closes the channel
    what B0, payload 0 n rgb… paints n zones, hard edged, zone 1 first

While the channel is open a lamp ignores ordinary color commands, so it must
be closed before anything else sets a color. A lamp closes it by itself after
about a minute without a frame.
"""

import base64
from collections.abc import Sequence
import json

PORT = 4003


def _packet(cmd: str, data: dict) -> bytes:
    return json.dumps({"msg": {"cmd": cmd, "data": data}}, separators=(",", ":")).encode()


def _frame(what: int, payload: bytes) -> bytes:
    body = bytes([0xBB]) + len(payload).to_bytes(2, "big") + bytes([what]) + payload
    check = 0
    for byte in body:
        check ^= byte
    return _packet("razer", {"pt": base64.b64encode(body + bytes([check])).decode()})


def channel(opened: bool) -> bytes:
    """Open or close the per-zone channel."""
    return _frame(0xB1, bytes([1 if opened else 0]))


def zones(colors: Sequence[Sequence[int]], blend: bool = False) -> bytes:
    """Paint every zone at once."""
    return _frame(0xB0, bytes([1 if blend else 0, len(colors)]) + bytes(c for rgb in colors for c in rgb))


def color(rgb: Sequence[int]) -> bytes:
    """Give the whole lamp one color."""
    return _packet("colorwc", {"color": {"r": rgb[0], "g": rgb[1], "b": rgb[2]}, "colorTemInKelvin": 0})


def status() -> bytes:
    """Ask a lamp how it is. It answers the built-in integration."""
    return _packet("devStatus", {})


def brightness(percent: int) -> bytes:
    """Set the brightness of the whole lamp."""
    return _packet("brightness", {"value": percent})

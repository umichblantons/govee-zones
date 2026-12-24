import base64
import json

from custom_components.govee_zones import protocol


def pt(packet: bytes) -> bytes:
    return base64.b64decode(json.loads(packet)["msg"]["data"]["pt"])


def test_channel() -> None:
    assert protocol.channel(True) == b'{"msg":{"cmd":"razer","data":{"pt":"uwABsQEK"}}}'
    assert protocol.channel(False) == b'{"msg":{"cmd":"razer","data":{"pt":"uwABsQAL"}}}'


def test_zones() -> None:
    assert pt(protocol.zones([(255, 0, 0), (0, 255, 0)])).hex() == "bb0008b00002ff000000ff0001"

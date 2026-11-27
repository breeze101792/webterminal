"""The control frame parser and encoder (IF-0003 §2), named in the test plan."""

from __future__ import annotations

import json

import pytest

from webterminal.views import _decode_control, _encode_control


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ('{"type":"resize","cols":120,"rows":40}', ("resize", 40, 120)),
        ('{"rows":1,"cols":1,"type":"resize"}', ("resize", 1, 1)),
        ('{"type":"resize","cols":65535,"rows":65535}', ("resize", 65535, 65535)),
        ('{"type":"resize","cols":0,"rows":40}', None),
        ('{"type":"resize","cols":120,"rows":65536}', None),
        ('{"type":"resize","cols":"120","rows":40}', None),
        ('{"type":"resize","cols":true,"rows":40}', None),
        ('{"type":"resize","cols":120,"rows":40,"x":1}', None),
        ('{"type":"other","cols":120,"rows":40}', None),
        ('{"type":"resize","cols":120}', None),
        ("[1, 2, 3]", None),
        ("not json", None),
        ("", None),
    ],
)
def test_decode_control(message: str, expected) -> None:
    """A buggy resize frame is ignored, never a reason to close the socket."""

    assert _decode_control(message) == expected


def test_encode_control_round_trips() -> None:
    encoded = _encode_control(40, 120)

    assert json.loads(encoded) == {"type": "resize", "cols": 120, "rows": 40}
    assert _decode_control(encoded) == ("resize", 40, 120)

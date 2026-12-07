"""Decode the temperature fields in an encrypted Jacuzzi J-235 status frame."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class JacuzziTemperatures:
    """Wire values; the J-235 capture uses Fahrenheit."""

    current_raw: int | None
    target_raw: int | None


def decode_j235_status(frame: bytes) -> JacuzziTemperatures | None:
    """Decode a C4 status frame already validated by FrameReader."""
    if len(frame) < 30 or frame[3:5] != b"\xaf\xc4":
        return None

    def field(index: int) -> int:
        counter = (frame[1] - index - 2) % 64
        return frame[index] ^ frame[5] ^ 0x19 ^ counter

    hour = field(6)
    minute = (field(27) & 0x3F) ^ 0x08
    if hour > 23 or minute > 59:
        return None
    current = field(15)
    target = field(21)
    return JacuzziTemperatures(
        None if current == 255 else current,
        None if target == 255 else target,
    )

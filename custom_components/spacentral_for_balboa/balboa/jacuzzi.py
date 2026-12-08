"""Decode the temperature fields in an encrypted Jacuzzi J-235 status frame."""

from __future__ import annotations

from dataclasses import dataclass


MAINTENANCE_ALERTS = {
    1: "Change filter",
    2: "Change water",
    3: "Change CLEARRAY bulb",
}


@dataclass(frozen=True)
class JacuzziTemperatures:
    """Wire values; the J-235 capture uses Fahrenheit."""

    current_raw: int | None
    target_raw: int | None
    tub_time: str | None = None
    jets_1: str | None = None
    jets_2: str | None = None
    heat_programme: str | None = None
    lights: str | None = None
    heat_programme_raw: int | None = None
    light_report_hex: str | None = None
    heating: bool | None = None
    clearray_uv_code: str | None = None
    filter_change_days: int | None = None
    water_change_days: int | None = None
    panel_display_code: int | None = None
    panel_alert_code: int | None = None

    @property
    def clearray_active(self) -> bool | None:
        # 0x01 matched the J-245 topside UV indicator on low circulation.
        # 0x00 is the observed baseline; higher codes are unverified.
        return {"0x00": False, "0x01": True}.get(self.clearray_uv_code or "")

    @property
    def panel_alert(self) -> str | None:
        if self.panel_alert_code is None:
            return None
        if self.panel_alert_code == 0:
            return "Clear"
        return MAINTENANCE_ALERTS.get(
            self.panel_alert_code, f"Other panel alert (0x{self.panel_alert_code:02X})"
        )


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
    # Each folded field uses a pair of adjacent encrypted payload bytes.
    pump_speed = (frame[9] ^ frame[10] ^ 1) & 0x18
    pump_two = (frame[7] ^ frame[8] ^ 1) & 0x04
    programme = frame[17] ^ frame[18] ^ 1
    return JacuzziTemperatures(
        None if current == 255 else current,
        None if target == 255 else target,
        tub_time=f"{hour:02d}:{minute:02d}",
        jets_1={0: "off", 8: "low", 16: "high"}.get(pump_speed),
        jets_2="on" if pump_two else "off",
        heating=bool((frame[25] ^ frame[26] ^ 1) & 0x40),
        clearray_uv_code=f"0x{field(7) >> 6:02X}",
        # Folded C4 fields f3 (FC) and f12 (H2O) are maintenance counters.
        filter_change_days=(frame[11] ^ frame[12] ^ 1) ^ 0xFA,
        water_change_days=(frame[29] ^ frame[30] ^ 1) if len(frame) >= 33 else None,
        panel_display_code=(frame[31] ^ frame[32] ^ 1) if len(frame) >= 35 else None,
        # First and last payload bytes of the 0x26-length C4 report.
        # CRC and the trailing delimiter follow the payload.
        panel_alert_code=(frame[5] ^ frame[-3] ^ 0x26)
        if len(frame) == 40 and frame[1] == 0x26 else None,
        heat_programme_raw=programme,
        heat_programme={32: "auto", 34: "eco", 36: "day"}.get(programme),
    )

def decode_j235_lights(frame: bytes) -> str | None:
    """Return on/off from the brightness in a validated CA light report."""
    if len(frame) < 11 or frame[3:5] != b"\xaf\xca":
        return None
    # Folded CA field L1 is the output brightness. The preceding byte
    # can stay nonzero even with the lamps extinguished.
    brightness = frame[7] ^ frame[8] ^ 1
    return "on" if brightness else "off"


# J-200 heating windows are evaluated against the controller's local clock.
def heat_window_offset(programme: str | None, tub_time: str | None) -> int | None:
    """Minutes to opening, negative minutes elapsed inside the window."""
    if programme == "auto":
        return 0
    if programme not in ("day", "eco") or tub_time is None:
        return None
    hour, minute = map(int, tub_time.split(":"))
    now = hour * 60 + minute
    day_start, eco_start = 7 * 60, 17 * 60
    start = day_start if programme == "day" else eco_start
    length = (eco_start - day_start) if programme == "day" else (1440 - eco_start + day_start)
    elapsed = (now - start) % 1440
    return -elapsed if elapsed < length else 1440 - elapsed


def minutes_until_heat_window(programme: str | None, tub_time: str | None) -> int | None:
    """Preserve nonnegative wait times for existing numeric attributes."""
    offset = heat_window_offset(programme, tub_time)
    return None if offset is None else max(0, offset)


def uv_days_remaining(display: int | None, expected: int) -> int | None:
    """Resolve the home-screen byte using a panel-confirmed calendar reference."""
    if display is None:
        return None
    # The offset spa clock may cross midnight on a different local date.
    for days in (display, display + 256):
        if days <= 365 and abs(days - max(0, expected)) <= 1:
            return days
    return None

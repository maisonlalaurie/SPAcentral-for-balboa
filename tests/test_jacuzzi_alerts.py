"""The maintenance message comes from the panel, independently of its counters."""

from balboa.jacuzzi import decode_j235_status


def test_panel_alerts():
    frame = bytearray.fromhex(
        "7e26ffafc4a2aba6a7a8ad0251abadc8ad90b122b6d3b5b7a0"
        "b8bc92bb14bdbedee681828384f07e"
    )
    for code, label in (
        (0, "Clear"), (1, "Change filter"), (2, "Change water"),
        (3, "Change CLEARRAY bulb"), (27, "Other panel alert (0x1B)"),
    ):
        frame[-3] = frame[5] ^ 0x26 ^ code
        report = decode_j235_status(frame)
        assert report is not None and report.panel_alert == label
    assert decode_j235_status(frame[:35]).panel_alert is None

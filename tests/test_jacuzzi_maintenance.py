"""Captured field values from FC and H2O menu edits on encrypted controllers."""

from balboa.jacuzzi import decode_j235_status


def test_maintenance_days():
    frame = bytearray.fromhex(
        "7e26ffafc4a2aba6a7a8ad0251abadc8ad90b122b6d3b5b7a0"
        "b8bc92bb14bdbedee681828384f07e"
    )
    for fc, expected, water in [(250, 0, 0), (238, 20, 30), (228, 30, 60), (210, 40, 90)]:
        frame[12] = frame[11] ^ 1 ^ fc
        frame[30] = frame[29] ^ 1 ^ water
        reading = decode_j235_status(frame)
        assert reading is not None
        assert reading.filter_change_days == expected
        assert reading.water_change_days == water
    for length in (30, 31, 32):
        reading = decode_j235_status(frame[:length])
        assert reading is not None
        assert reading.water_change_days is None

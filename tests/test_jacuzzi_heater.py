"""Encrypted heater output is independent of automatic circulation."""

from balboa.jacuzzi import decode_j235_status


def test_heater_and_uv_fields():
    frame = bytearray.fromhex(
        "7e26ffafc4a2aba6a7a8ad0251abadc8ad90b122b6d3b5b7a0"
        "b8bc92bb14bdbedee681828384f07e"
    )
    for output in (0, 0x40, 0x80, 0xc0):
        frame[26] = frame[25] ^ 1 ^ output
        for code in range(4):
            frame[7] = (code << 6) ^ frame[5] ^ 0x19 ^ ((frame[1] - 9) % 64)
            reading = decode_j235_status(frame)
            assert reading is not None
            assert reading.heating == bool(output & 0x40)
            assert reading.clearray_uv_code == f"0x{code:02X}"

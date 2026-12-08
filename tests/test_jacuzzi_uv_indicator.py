"""CLEARRAY uses the reported UV code independently of jet speed."""

from balboa.jacuzzi import JacuzziTemperatures


def test_uv_indicator():
    for jets in ("off", "low", "high"):
        for code, expected in ((None, None), ("0x00", False), ("0x01", True),
                               ("0x02", None), ("0x03", None)):
            reading = JacuzziTemperatures(None, None, jets_1=jets, clearray_uv_code=code)
            assert reading.clearray_active is expected

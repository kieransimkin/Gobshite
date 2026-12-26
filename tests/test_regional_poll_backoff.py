from gobshite.regional_pipeline import poll_delay


def test_poll_delay_exponential_and_bounded():
    assert [poll_delay(900, n) for n in range(5)] == [
        900, 1800, 3600, 7200, 14400
    ]
    assert poll_delay(900, 8) == 86400
    assert poll_delay(900, 100) == 86400


def test_poll_delay_respects_configured_cadence():
    for interval in (300, 900, 3600, 86400):
        assert poll_delay(interval, 0) == interval
        for failures in range(1, 9):
            assert interval <= poll_delay(interval, failures) <= 86400

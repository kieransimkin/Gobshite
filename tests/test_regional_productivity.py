from gobshite.regional_pipeline import productive_delay


def test_quiet_feed_cadence():
    assert [productive_delay(900, n) for n in (0, 3, 4, 7, 8, 11, 12, 99)] == [
        900, 900, 1800, 1800, 3600, 3600, 7200, 7200
    ]


def test_quiet_feed_daily_cap():
    assert productive_delay(43200, 12) == 86400
    assert productive_delay(86400, 0) == 86400

import pytest
from gobshite.geezer_intake import yt_items

CHANNEL = 'UC' + 'a' * 22
OTHER = 'UC' + 'b' * 22


def feed(header, entry=CHANNEL):
    return f'''<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:yt="http://www.youtube.com/xml/schemas/2015">
        <yt:channelId>{header}</yt:channelId>
        <entry><yt:channelId>{entry}</yt:channelId>
        <yt:videoId>abcdefghijk</yt:videoId>
        <published>2026-12-26T00:00:00Z</published></entry>
        </feed>'''.encode()


@pytest.mark.parametrize('header', [CHANNEL, CHANNEL[2:]])
def test_youtube_header_formats(header):
    assert yt_items(CHANNEL, feed(header))[0]['id'] == 'abcdefghijk'


@pytest.mark.parametrize('header,entry', [(OTHER, CHANNEL), (OTHER[2:], CHANNEL),
                                          (CHANNEL[2:], OTHER)])
def test_wrong_channel_is_rejected(header, entry):
    with pytest.raises(ValueError):
        yt_items(CHANNEL, feed(header, entry))

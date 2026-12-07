import pytest

from tgdl.link_parser import LinkError, MessageRef, is_link, parse


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://t.me/c/1234567890/55", MessageRef(-1001234567890, 55)),
        ("t.me/c/1234567890/55", MessageRef(-1001234567890, 55)),
        ("https://t.me/c/1234567890/12/55", MessageRef(-1001234567890, 55, topic_id=12)),
        ("https://t.me/somechannel/55", MessageRef("somechannel", 55)),
        ("https://t.me/s/somechannel/55", MessageRef("somechannel", 55)),
        ("https://t.me/somechannel/7/55", MessageRef("somechannel", 55, topic_id=7)),
        ("https://t.me/somechannel/55?single", MessageRef("somechannel", 55, single=True)),
        ("https://t.me/somechannel/55?comment=9", MessageRef("somechannel", 55, comment_id=9)),
        ("https://telegram.me/c/99/1", MessageRef(-10099, 1)),
        ("tg://privatepost?channel=1234567890&post=55", MessageRef(-1001234567890, 55)),
        ("tg://resolve?domain=somechannel&post=55", MessageRef("somechannel", 55)),
    ],
)
def test_parse(url, expected):
    assert parse(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/c/1/2",
        "https://t.me/c/1234567890",
        "https://t.me/somechannel",
        "https://t.me/c/abc/5",
        "https://t.me/somechannel/0",
        "https://t.me/+AbCdEfGh",
        "tg://resolve?domain=x&post=1",
    ],
)
def test_parse_invalid(url):
    with pytest.raises(LinkError):
        parse(url)


def test_is_link():
    assert is_link("https://t.me/c/1/2")
    assert is_link("t.me/foo/1")
    assert not is_link("-1001234567890")
    assert not is_link("グループ名")

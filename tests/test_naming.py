from datetime import datetime
from pathlib import Path

import pytest

from tgdl.naming import PATH_MAX, TemplateError, build_path, sanitize, unique_path

TEMPLATE = "{chat_title}_{chat_id}/{date:%Y%m%d_%H%M%S}_{msg_id}_{filename}"


def _build(root=Path("C:/dl"), template=TEMPLATE, **kw):
    values = dict(
        chat_title="テスト",
        chat_id=-1001,
        date=datetime(2026, 12, 7, 14, 3, 5),
        msg_id=55,
        filename="photo.jpg",
        kind="photo",
        ext=".jpg",
        grouped_id=None,
    )
    values.update(kw)
    return build_path(root, template, **values)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ('a<b>c:d"e/f\\g|h?i*j', "a_b_c_d_e_f_g_h_i_j"),
        ("name. ", "name"),
        ("", "_"),
        ("...", "_"),
        ("CON", "_CON"),
        ("nul.txt", "_nul.txt"),
        ("tab\tname", "tab_name"),
    ],
)
def test_sanitize(raw, expected):
    assert sanitize(raw) == expected


def test_sanitize_truncates_but_keeps_extension():
    out = sanitize("a" * 300 + ".mp4", max_len=50)
    assert len(out) == 50
    assert out.endswith(".mp4")


def test_build_path_default():
    assert _build() == Path("C:/dl/テスト_-1001/20261207_140305_55_photo.jpg")


def test_slash_in_title_does_not_create_folder():
    p = _build(chat_title="A/B: 共有")
    assert p.parent.name == "A_B_ 共有_-1001"
    assert p.parent.parent == Path("C:/dl")


def test_long_path_is_shortened():
    p = _build(filename="x" * 200 + ".mp4", chat_title="y" * 100)
    assert len(str(p)) <= PATH_MAX
    assert p.suffix == ".mp4"


def test_template_with_unknown_field():
    with pytest.raises(TemplateError):
        _build(template="{chat_title}/{nope}_{filename}")


def test_template_requires_filename_or_ext():
    with pytest.raises(TemplateError):
        _build(template="{chat_title}/{msg_id}")


def test_template_with_ext_only():
    assert _build(template="{msg_id}.{ext}").name == "55.jpg"


def test_unique_path(tmp_path):
    p = tmp_path / "a.jpg"
    assert unique_path(p) == p
    p.write_bytes(b"1")
    assert unique_path(p) == tmp_path / "a (2).jpg"

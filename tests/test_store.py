from tgdl.store import Store


def test_done_and_failed(tmp_path):
    f = tmp_path / "x.jpg"
    f.write_bytes(b"abc")
    with Store(tmp_path / "h.sqlite3") as s:
        assert s.get(-1, 1) is None
        s.mark_failed(-1, 1, 10, "boom")
        assert s.get(-1, 1).status == "failed"
        assert s.done_path(-1, 1) is None

        s.mark_done(-1, 1, 10, f, 3)
        assert s.get(-1, 1).status == "done"
        assert s.done_path(-1, 1) == f

        # ファイルが消えていれば「未保存」扱い
        f.unlink()
        assert s.done_path(-1, 1) is None

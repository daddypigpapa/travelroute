import gzip
import sqlite3

import pytest

from app import localtiles, main

POLY = """south-korea
1
   127.0   37.0
   128.0   37.0
   128.0   38.0
   127.0   38.0
END
!2
   127.40  37.40
   127.42  37.40
   127.42  37.42
   127.40  37.42
END
END
"""


@pytest.fixture
def local(tmp_path, monkeypatch):
    (tmp_path / "k.poly").write_text(POLY, encoding="utf-8")
    db = sqlite3.connect(tmp_path / "k.mbtiles")
    db.execute("CREATE TABLE tiles (zoom_level, tile_column, tile_row, tile_data)")
    db.execute("CREATE TABLE metadata (name, value)")
    db.execute("INSERT INTO tiles VALUES (12, 3496, ?, ?)", (2 ** 12 - 1 - 1584, gzip.compress(b"pbf-here")))
    db.commit(); db.close()
    monkeypatch.setattr(localtiles, "MBTILES", tmp_path / "k.mbtiles")
    monkeypatch.setattr(localtiles, "POLY", tmp_path / "k.poly")
    monkeypatch.setattr(localtiles, "_rings", None)
    monkeypatch.setattr(localtiles._local, "db", None, raising=False)
    return tmp_path


def test_local_tiles_only_when_fully_inside_boundary(local):
    assert localtiles.get(12, 3496, 1584) == b"pbf-here"      # 경계 안: 압축 풀어 돌려준다(y는 TMS로 뒤집어 찾는다)
    assert localtiles.get(12, 3497, 1584) == b""              # 경계 안인데 자료에 없으면 빈 타일
    assert localtiles.get(8, 218, 99) is None                 # 경계에 걸치는 큰 타일은 OpenFreeMap으로
    assert localtiles.get(12, 3550, 1584) is None             # 경계 밖
    assert not localtiles.covers(14, 13990, 6353)             # 구멍(경계 꼭짓점)이 든 타일
    assert localtiles.covers(14, 13990, 6340)                 # 같은 줄, 구멍 밖


def test_ofm_pbf_prefers_local(local, monkeypatch):
    monkeypatch.setattr(main.labels, "fetch_pbf", lambda *a: pytest.fail("내장 자료가 있는데 받으러 갔다"))
    assert main.ofm_pbf(12, 3496, 1584) == b"pbf-here"


def test_no_local_file_means_online(tmp_path, monkeypatch):
    monkeypatch.setattr(localtiles, "MBTILES", tmp_path / "none.mbtiles")
    assert localtiles.get(12, 3496, 1584) is None

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_highways import runs, simplify  # noqa: E402


def test_runs_split_by_kind_sharing_boundary_points():
    line = [(0, 0, 0), (1, 0, 0), (2, 0, 1), (3, 0, 1), (4, 0, 0), (5, 0, 0)]
    assert runs(line) == [(0, [(0, 0), (1, 0)]), (1, [(1, 0), (2, 0), (3, 0)]), (0, [(3, 0), (4, 0), (5, 0)])]


def test_simplify_keeps_ends_and_corners():
    pts = [(0, 0), (5, 0.5), (10, 0), (10, 10)]
    assert simplify(pts, 1) == [(0, 0), (10, 0), (10, 10)]
    assert simplify([(0, 0), (5, 0), (10, 0)], 1, [0, 5, 0]) == [0, 1, 2]   # 높이로 벗어나면 남긴다
    assert simplify([(0, 0), (5, 0), (10, 0)], 1, [0, 1, 0]) == [0, 2]


def test_highways_file_is_consistent():
    buf = (ROOT / "app" / "static" / "highways.bin").read_bytes()
    L, P = struct.unpack_from("<II", buf)
    o = 8 + L + (-L % 4)
    counts = struct.unpack_from(f"<{L}I", buf, o)
    assert set(buf[8:8 + L]) <= {0, 2} and sum(counts) == P and min(counts) >= 2
    assert len(buf) == o + L * 4 + P * 12
    x, y, z = struct.unpack_from("<3i", buf, o + L * 4)
    assert 13.9e6 < x < 14.5e6 and 3.9e6 < y < 4.6e6 and 0 <= z < 20000   # 남한 안, 높이 0~2000m


def test_clip_cuts_exactly_at_tile_edge():
    from build_highways import clip
    assert clip([(-50, 10), (50, 10), (150, 10)], 100) == [[(0.0, 10.0), (50.0, 10.0), (100.0, 10.0)]]
    assert clip([(10, 10), (150, 10), (150, 50), (10, 50)], 100) == [[(10.0, 10.0), (100.0, 10.0)], [(100.0, 50.0), (10.0, 50.0)]]

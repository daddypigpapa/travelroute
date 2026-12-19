"""산림청 등산로(mountain.zip: 산마다 <산코드>.zip 안 PMNTN_<산이름>_<산코드>.shp, 중부원점 TM 등)를
3D·2D에 그릴 선 모델로 만든다 → app/static/trails.bin (highways.bin과 같은 형식, 종류는 모두 0)
+ app/static/trails.json(산마다 이름·코드·줄 범위 a..a+n·메르카토르 경계상자). 줄은 산 순서로 놓인다

산마다 .prj로 좌표계를 읽어 웹 메르카토르로 바꾸고, 고속도로와 같게 50m마다 고도(z11)를 붙여 옆 10m·높이 4m 넘게
벗어나는 점만 남긴다(등산로는 옆 15m·높이 6m). 끝점이 맞닿는 조각은 이어 붙인다. 산림청 자료라 국립공원 관리 산은 빠져 있을 수 있다.

    .venv/Scripts/python scripts/build_trails.py data/mountain.zip
"""
import io
import json
import struct
import sys
import zipfile
from pathlib import Path

from pyproj import CRS, Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_highways as hw  # noqa: E402

OUT = hw.ROOT / "app" / "static" / "trails.bin"
# 고속도로(옆 10m·높이 4m)보다 느슨하게: 등산로는 가늘고 많다(54만 → 약 절반). 높이 6m < 띠를 띄우는 8m
hw.TOL = 15.0
hw.simplify.__defaults__ = (None, 6.0)   # tol_v 기본값
_tr = {}


def name(i):
    return i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949", "replace")


def polylines(shp):
    o = 100
    while o < len(shp):
        ln = struct.unpack(">i", shp[o + 4:o + 8])[0] * 2
        typ = struct.unpack("<i", shp[o + 8:o + 12])[0]
        if typ in (3, 13, 23):
            np_, nn = struct.unpack("<2i", shp[o + 44:o + 52])
            parts = list(struct.unpack(f"<{np_}i", shp[o + 52:o + 52 + 4 * np_])) + [nn]
            p0 = o + 52 + 4 * np_
            pts = struct.unpack(f"<{2 * nn}d", shp[p0:p0 + 16 * nn])
            for a, b in zip(parts, parts[1:]):
                yield [(pts[2 * k], pts[2 * k + 1]) for k in range(a, b)]
        o += 8 + ln


def mountain(raw):
    z = zipfile.ZipFile(io.BytesIO(raw))
    files = {name(i): i for i in z.infolist()}
    shp = [n for n in files if n.startswith("PMNTN_") and not n.startswith("PMNTN_SPOT") and n.endswith(".shp")]
    for s in shp:
        prj = s[:-4] + ".prj"
        wkt = z.read(files[prj]).decode("ascii", "replace") if prj in files else None
        if not wkt:
            continue
        if wkt not in _tr:
            _tr[wkt] = Transformer.from_crs(CRS.from_wkt(wkt), "EPSG:3857", always_xy=True)
        t = _tr[wkt]
        for line in polylines(z.read(files[s])):
            if len(line) < 2:
                continue
            xs, ys = t.transform([p[0] for p in line], [p[1] for p in line])
            yield list(zip(xs, ys))


def mountain_name(raw):
    """PMNTN_<산이름>_<산코드>.shp 파일 이름에서 산 이름"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    for i in z.infolist():
        n = name(i)
        if n.startswith("PMNTN_") and not n.startswith("PMNTN_SPOT") and n.endswith(".shp"):
            return n[6:-4].rsplit("_", 1)[0]
    return ""


def main(path):
    outer = zipfile.ZipFile(path)
    out, index, n = [], [], 0
    for i in outer.infolist():
        f = i.filename
        if not f.endswith(".zip") or f.endswith(("_geojson.zip", "_gpx.zip")):
            continue
        raw = outer.read(i)
        segs = [s for s in mountain(raw) if 30 < s[0][0] / 1e5 < 300]   # 엉뚱한 좌표 거르기(대략 동경 124~132°)
        if not segs:
            continue
        # 산마다 따로 잇는다(다른 산 길과 섞이지 않게). 산 하나 = trails.bin의 이어진 줄 묶음
        lines = [[(x, y) for x, y, _ in ln] for _, ln in hw.chain([(0, sg) for sg in segs])]
        a0, xs, ys = len(out), [], []
        for line in lines:
            if len(line) < 2:
                continue
            pts, hs = hw.shape(0, line)
            out.append((0, pts, hs))
            n += len(pts)
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        if len(out) > a0:
            index.append({"name": mountain_name(raw), "code": Path(f).stem, "a": a0, "n": len(out) - a0,
                          "box": [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))]})
    buf = bytearray(struct.pack("<II", len(out), n))
    buf += bytes(len(out)) + bytes(-len(out) & 3)
    buf += struct.pack(f"<{len(out)}I", *(len(p) for _, p, _ in out))
    xyz = []
    for _, pts, hs in out:
        for (x, y), h in zip(pts, hs):
            xyz += [round(x), round(y), round(h * 10)]
    buf += struct.pack(f"<{len(xyz)}i", *xyz)
    OUT.write_bytes(buf)
    OUT.with_suffix(".json").write_text(json.dumps({"mountains": index}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"산 {len(index)}, 줄 {len(out)}, 점 {n}, {len(buf) / 1e6:.1f} MB → {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])

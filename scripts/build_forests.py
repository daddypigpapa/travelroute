"""산림청 휴양시설 점(TB_FGDI_FS_HS: 휴양림·수목원·시험림, EPSG:5179)을 app/static/forests.json으로.

사용: python scripts/build_forests.py <TB_FGDI_FS_HS.zip>
"""
import io, json, struct, sys, zipfile
from pathlib import Path

from pyproj import Transformer

OUT = Path(__file__).resolve().parents[1] / "app" / "static" / "forests.json"
TO_WGS = Transformer.from_crs("EPSG:5179", "EPSG:4326", always_xy=True)


def dbf_rows(b):
    n, hl, rl = struct.unpack("<IHH", b[4:12])
    fields = [(b[i:i + 11].split(b"\0")[0].decode(), b[i + 16]) for i in range(32, hl - 1, 32)]
    for r in range(n):
        rec, o, row = b[hl + r * rl + 1: hl + (r + 1) * rl], 0, {}
        for name, ln in fields:
            row[name] = rec[o:o + ln].decode("cp949", "replace").strip()
            o += ln
        yield row


def shp_points(b):
    o = 100
    while o < len(b):
        ln = struct.unpack(">i", b[o + 4:o + 8])[0] * 2
        typ = struct.unpack("<i", b[o + 8:o + 12])[0]
        yield struct.unpack("<2d", b[o + 12:o + 28]) if typ == 1 else None
        o += 8 + ln


def main(path):
    z = zipfile.ZipFile(path)
    get = lambda ext: z.read(next(n for n in z.namelist() if n.lower().endswith(ext)))
    out = []
    for row, pt in zip(dbf_rows(get(".dbf")), shp_points(get(".shp"))):
        if not pt:
            continue
        lng, lat = TO_WGS.transform(*pt)
        url = row["SITE_URL"]
        out.append({"name": row["RCAR_NM"], "kind": row["RCAR_SCTIN"], "owner": row["OWNER_NM"],
                    "address": row["DTADD"], "tel": row["TEL_NO"],
                    "url": url if url.startswith("http") else "", "lat": round(lat, 6), "lng": round(lng, 6)})
    OUT.write_text(json.dumps({"source": "산림청 휴양시설(TB_FGDI_FS_HS)", "items": out},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(out), "곳", sorted({o["kind"] for o in out}))


if __name__ == "__main__":
    main(sys.argv[1])

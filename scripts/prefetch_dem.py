"""한국 범위 고도 타일(z5~z11)을 dem.sqlite에 미리 받는다. 이어받기 가능.
사용: python -m scripts.prefetch_dem [--verify]"""
import sys
from concurrent.futures import ThreadPoolExecutor

from app import dem


def _have():
    c = dem._connect()
    try:
        return set(c.execute("SELECT z, x, y FROM tiles"))
    finally:
        c.close()


def _fetch(t):
    try:
        dem.get_png(*t)
        return True
    except Exception as e:  # 실패 타일은 건너뛰고 끝에 센다
        print(f"실패 {t}: {type(e).__name__}", file=sys.stderr)
        return False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    want = dem.korea_tiles()
    have = _have()
    if "--verify" in argv:
        n = sum(t in have for t in want)
        print(f"{n}/{len(want)} ({100 * n / len(want):.1f}%)")
        return 0 if n == len(want) else 1
    todo = [t for t in want if t not in have]
    print(f"받을 타일 {len(todo)}장 (보유 {len(want) - len(todo)}/{len(want)})")
    fail = 0
    with ThreadPoolExecutor(4) as ex:  # net이 어차피 동시 4개로 묶는다
        for i, ok in enumerate(ex.map(_fetch, todo), 1):
            fail += not ok
            if i % 100 == 0:
                print(f"{i}/{len(todo)}")
    print(f"완료. 실패 {fail}장")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())

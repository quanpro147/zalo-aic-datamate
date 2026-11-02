"""Nạp + làm sạch trước toàn bộ doanh nghiệp của một split (song song), ghi cache pickle.

python khoa/precache.py --data_dir data_raw/public_test/data [--report]
"""
import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datamate.loader import load_business  # noqa: E402


def _one(biz_dir):
    t = time.time()
    tables, meta = load_business(biz_dir)
    return biz_dir, round(time.time() - t, 1), {n: d.shape for n, d in tables.items()}, meta["kinds"], meta["notes"]


def precache(data_dir, workers=None, report=False, only=None):
    bizs = sorted(d for d in os.listdir(data_dir) if os.path.isdir(os.path.join(data_dir, d)))
    if only:
        bizs = [b for b in bizs if b in set(only)]
    workers = workers or min(8, os.cpu_count() or 2, len(bizs) or 1)
    paths = [os.path.join(data_dir, b) for b in bizs]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for biz_dir, sec, shapes, kinds, notes in ex.map(_one, paths):
            print(f"[precache] {os.path.basename(biz_dir)} {sec}s tables={len(shapes)}", flush=True)
            if report:
                for n, shp in shapes.items():
                    txt = [c for c, k in kinds[n].items() if k == "text"]
                    print(f"     {n} {shp} text_cols={txt[:12]}")
                for x in notes:
                    print("     NOTE", x)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", required=True)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    precache(a.data_dir, a.workers, a.report, a.only)

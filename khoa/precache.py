"""Nạp + làm sạch trước toàn bộ doanh nghiệp của một split (song song), ghi cache pickle.

python khoa/precache.py --data_dir data_raw/public_test/data [--report]
"""
import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datamate.loader import load_business  # noqa: E402


def _one(biz_dir, execution_check=False):
    t = time.time()
    tables, meta = load_business(biz_dir)
    notes=list(meta['notes'])
    if execution_check:
        from datamate.semantic import execution_tables
        prepared,execution_meta=execution_tables(tables,meta)
        report=execution_meta.get('execution_sales_report',{})
        notes.append(f'Execution preparation passed: {len(prepared)} tables, {len(report.get("canonical",[]))} canonical aliases')
        notes.extend('Preparation warning: '+str(warning) for warning in report.get('warnings',[]))
    return biz_dir, round(time.time() - t, 1), {n: d.shape for n, d in tables.items()}, meta["kinds"], notes


def precache(data_dir, workers=None, report=False, only=None, execution_check=False):
    bizs = sorted(d for d in os.listdir(data_dir) if os.path.isdir(os.path.join(data_dir, d)))
    if only:
        bizs = [b for b in bizs if b in set(only)]
    workers = workers or min(8, os.cpu_count() or 2, len(bizs) or 1)
    paths = [os.path.join(data_dir, b) for b in bizs]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for index,(biz_dir, sec, shapes, kinds, notes) in enumerate(ex.map(partial(_one,execution_check=execution_check), paths),1):
            print(f"[precache {index}/{len(paths)}] {os.path.basename(biz_dir)} {sec}s tables={len(shapes)}", flush=True)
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
    ap.add_argument('--execution_check',action='store_true',help='Check sandbox execution-table preparation for every business before GPU inference')
    a = ap.parse_args()
    precache(a.data_dir, a.workers, a.report, a.only, a.execution_check)

"""Exercise real business preparation and sandbox startup without models or gold.

The smoke program counts available tables, not business answers. It verifies that
optional normalization failures do not prevent code execution on raw tables.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
from pathlib import Path
import sys
import time

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.loader import load_business
from datamate.semantic import execution_tables
from datamate.sandbox import _run_child


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data_dirs',type=Path,nargs='+',required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():raise FileExistsError(args.out)
    businesses=[path for directory in args.data_dirs for path in sorted(directory.iterdir()) if path.is_dir() and not path.name.startswith('.')]
    results=[]
    for index,path in enumerate(businesses,1):
        start=time.monotonic()
        row={'business':path.name,'source':str(path.parent)}
        try:
            tables,meta=load_business(path)
            prepared,execution_meta=execution_tables(tables,meta)
            report=execution_meta.get('execution_sales_report',{})
            # Exercise the isolated child and the same idempotent preparation
            # used on Linux and Windows. No gold files are passed to the child.
            smoke=_run_child("print('Runtime tables:',sorted(tables))\nanswer('number',len(tables))",
                prepared,execution_meta,pd.DataFrame(),'2026-11-07','Runtime smoke only',30)
            if smoke.get('error'):raise RuntimeError(smoke['error'])
            assert smoke['answer']=={'type':'number','answer':len(prepared)}
            row.update(status='passed',source_tables=len(tables),execution_tables=len(prepared),
                normalized=report.get('normalized',[]),canonical=report.get('canonical',[]),warnings=report.get('warnings',[]))
            del tables,prepared,meta,execution_meta
        except Exception as exc:
            row.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        row['seconds']=round(time.monotonic()-start,3);results.append(row)
        print(f'[{index}/{len(businesses)}] {path.name}: {row["status"]} ({row["seconds"]:.1f}s)',flush=True)
        gc.collect()
    report={'scope':'CPU sandbox initialization and helper binding; not an answer-quality evaluation',
        'models_called':0,'gold_read':False,'businesses':len(results),
        'passed':sum(row['status']=='passed' for row in results),'failed':sum(row['status']=='failed' for row in results),
        'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'datamate').glob('*.py')},
        'results':results}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('results','source_sha256')},ensure_ascii=False))
    if report['failed']:raise SystemExit(1)


if __name__=='__main__':main()

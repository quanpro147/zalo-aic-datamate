"""Killable execution with fresh child state; this is process isolation, not a security boundary.

Linux workers retain loaded tables and fork per attempt (copy-on-write). Windows
uses spawn per attempt so timeout and in-place DataFrame mutations are isolated.
"""
from __future__ import annotations

import contextlib
import io
import json
import multiprocessing as mp
import threading
import time
import traceback
import os

import numpy as np
import pandas as pd

from . import helpers
from .loader import load_business


class LimitedOutput(io.StringIO):
    def write(self, value):
        remaining = max(0, 100_000 - self.tell())
        super().write(value[:remaining])
        return len(value)


def _execute(conn, code, tables, meta, calendar, as_of, rulebook):
    out = LimitedOutput()
    error = None
    try:
        import duckdb
        db = duckdb.connect(':memory:',config={'threads':int(os.environ.get('DATAMATE_SQL_THREADS','1'))})
        for name, df in tables.items(): db.register(name, df)
        namespace = {name: getattr(helpers, name) for name in helpers.__all__}
        namespace.update(tables=tables, pd=pd, np=np, AS_OF=as_of,
                         CALENDAR=calendar, P=helpers.Periods(as_of, calendar),
                         README=meta.get('readme', ''), RULEBOOK=rulebook,
                         sql=lambda q: db.execute(q).fetchdf())
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            exec(compile(code, '<generated>', 'exec'), namespace)
    except BaseException:
        error = traceback.format_exc()[-5000:]
    answers = []
    for line in out.getvalue().splitlines():
        if line.startswith('__ANSWER__'):
            try: answers.append(json.loads(line[len('__ANSWER__'):]))
            except ValueError: pass
    conn.send({'answer': answers[-1] if answers and not error else None,
               'stdout': out.getvalue()[-6000:], 'error': error})
    conn.close()


def _run_child(code, tables, meta, calendar, as_of, rulebook, timeout):
    ctx = mp.get_context('fork' if 'fork' in mp.get_all_start_methods() else 'spawn')
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_execute, args=(send, code, tables, meta, calendar, as_of, rulebook))
    started = time.monotonic()
    process.start()
    send.close()
    try:
        if receive.poll(max(.01, timeout - (time.monotonic()-started))):
            try: result = receive.recv()
            except EOFError: result = {'answer': None, 'error': 'Worker exited without result', 'stdout': ''}
        else: result = {'answer': None, 'error': 'Execution timeout', 'stdout': ''}
    finally:
        if process.is_alive(): process.terminate()
        process.join(timeout=2)
        if process.is_alive(): process.kill(); process.join()
        receive.close()
    result['seconds'] = round(time.monotonic()-started, 3)
    return result


def _business_worker(conn, biz_dir, calendar, rulebook):
    try:
        tables, meta = load_business(biz_dir)
        conn.send({'ready': True})
    except BaseException:
        conn.send({'ready': False, 'error': traceback.format_exc()}); return
    while True:
        request = conn.recv()
        if request is None: break
        conn.send(_run_child(request['code'], tables, meta, calendar, request['as_of'], rulebook, request['timeout']))
    conn.close()


class Sandbox:
    def __init__(self, biz_dir, calendar, rulebook):
        self.biz_dir, self.calendar, self.rulebook = str(biz_dir), calendar, rulebook
        self.lock = threading.Lock()
        self.worker = None
        if 'fork' in mp.get_all_start_methods():
            # spawn the persistent worker safely even when parent has inference threads.
            ctx = mp.get_context('spawn')
            self.conn, child = ctx.Pipe()
            self.worker = ctx.Process(target=_business_worker, args=(child, self.biz_dir, calendar, rulebook))
            self.worker.start(); child.close()
            if not self.conn.poll(180): self.close(); raise TimeoutError('Business load timeout')
            status = self.conn.recv()
            if not status['ready']: self.close(); raise RuntimeError(status['error'])
        else:
            self.tables, self.meta = load_business(biz_dir)

    def run(self, code, as_of, timeout=20):
        with self.lock:
            if self.worker:
                self.conn.send({'code': code, 'as_of': as_of, 'timeout': timeout})
                if not self.conn.poll(timeout+5):
                    self.close()
                    raise TimeoutError('Sandbox supervisor timeout')
                return self.conn.recv()
            return _run_child(code, self.tables, self.meta, self.calendar, as_of, self.rulebook, timeout)

    def close(self):
        if self.worker:
            if self.worker.is_alive(): self.worker.terminate()
            self.worker.join(timeout=3)
            self.conn.close()

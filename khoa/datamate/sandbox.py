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
import sys
import types

import numpy as np
import pandas as pd

from . import helpers
from .loader import load_business
from .verified_tools import VerifiedTools
from .tool_specs import TOOL_SPECS
from .probes import execute_probes
from .debt_binding import dispatch as dispatch_debt
from .verifier_context import measure_evidence, traced_helpers


class LimitedOutput(io.StringIO):
    def write(self, value):
        remaining = max(0, 100_000 - self.tell())
        super().write(value[:remaining])
        return len(value)


def _execute(conn, code, tables, meta, calendar, as_of, rulebook, evidence_hints=None):
    out = LimitedOutput()
    error = None
    tools = VerifiedTools(rulebook, meta.get('readme', ''))
    helper_trace=[]
    evidence={'status':'unavailable'}
    try:
        # A locally constructed inspection request supplies the exact question time hints.
        # For arbitrary generated code the AST can still be inspected independently.
        try: evidence=measure_evidence(code,tables,evidence_hints)
        except Exception as exc: evidence={'status':'unavailable','error':str(exc)[:250]}
        import duckdb
        db = duckdb.connect(':memory:',config={'threads':int(os.environ.get('DATAMATE_SQL_THREADS','1'))})
        for name, df in tables.items(): db.register(name, df)
        def prepare_sales(name):
            """Return normalized flat sales rows and register them as sales_clean for SQL."""
            if name not in tables: raise KeyError('Unknown input table: '+str(name))
            if 'sales_clean' in tables: raise ValueError('sales_clean conflicts with an input table')
            from .semantic import clean_sales_rows
            cleaned=clean_sales_rows(tables[name],meta.get('readme',''))
            db.register('sales_clean',cleaned)
            return cleaned
        namespace = {name: getattr(helpers, name) for name in helpers.__all__}
        traced_helpers(namespace,helper_trace)
        namespace.update(tables=tables, pd=pd, np=np, AS_OF=as_of,
                         tools=tools, inspect_data=lambda plan: execute_probes(tables, plan),
                         dispatch_debt=lambda plan, question: dispatch_debt(tables,plan,tools,as_of,rulebook,meta.get('readme',''),question),
                         CALENDAR=calendar, P=helpers.Periods(as_of, calendar),
                         README=meta.get('readme', ''), RULEBOOK=rulebook,
                         sql=lambda q: db.execute(q).fetchdf(),prepare_sales=prepare_sales)
        # Compatibility for common model-generated forms. These are views of the exact same
        # in-memory objects, not copied data or a second execution API.
        for name,frame in tables.items():
            if name.isidentifier() and name not in namespace:
                namespace[name]=frame
        helper_module=types.ModuleType('helpers')
        helper_module.__all__=list(helpers.__all__)
        for name in helpers.__all__: setattr(helper_module,name,namespace[name])
        helper_module.P=namespace['P']
        helper_module.__all__.append('P')
        table_module=types.ModuleType('tables')
        table_module.tables=tables
        for name,frame in tables.items():
            if name.isidentifier(): setattr(table_module,name,frame)
        tool_module=types.ModuleType('tools')
        for name in (*TOOL_SPECS,'registry'):
            setattr(tool_module,name,getattr(tools,name))
        runtime_module=types.ModuleType('runtime')
        runtime_module.__all__=list(namespace)
        for name,value in namespace.items(): setattr(runtime_module,name,value)
        compat={'helpers':helper_module,'tables':table_module,'tools':tool_module,'runtime':runtime_module}
        previous={name:sys.modules.get(name) for name in compat}
        sys.modules.update(compat)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                exec(compile(code, '<generated>', 'exec'), namespace)
        finally:
            for name,old in previous.items():
                if old is None: sys.modules.pop(name,None)
                else: sys.modules[name]=old
    except BaseException:
        error = traceback.format_exc()[-5000:]
    if any(item.get('status') == 'failed' for item in tools.audit):
        error = error or 'Tool contract failed, including a failure caught by generated code'
    answers = []
    for line in out.getvalue().splitlines():
        if line.startswith('__ANSWER__'):
            try: answers.append(json.loads(line[len('__ANSWER__'):]))
            except ValueError: pass
    conn.send({'answer': answers[-1] if answers and not error else None,
               'stdout': out.getvalue()[-6000:], 'error': error,
               'tool_audit': tools.audit[-30:], 'tool_audit_omitted': max(0, len(tools.audit)-30),
               'independent_evidence':evidence,'helper_trace':helper_trace})
    conn.close()


def _run_child(code, tables, meta, calendar, as_of, rulebook, timeout, evidence_hints=None):
    ctx = mp.get_context('fork' if 'fork' in mp.get_all_start_methods() else 'spawn')
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_execute, args=(send, code, tables, meta, calendar, as_of, rulebook,evidence_hints))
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
        conn.send(_run_child(request['code'], tables, meta, calendar, request['as_of'], rulebook, request['timeout'],request.get('evidence_hints')))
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

    def run(self, code, as_of, timeout=20, evidence_hints=None):
        started=time.monotonic()
        if not self.lock.acquire(timeout=max(.01,timeout)):
            return {'answer':None,'stdout':'','tool_audit':[],
                    'error':'Execution timeout while waiting for business sandbox','seconds':round(time.monotonic()-started,3)}
        try:
            left=max(.01,timeout-(time.monotonic()-started))
            if self.worker:
                self.conn.send({'code': code, 'as_of': as_of, 'timeout': left,'evidence_hints':evidence_hints})
                if not self.conn.poll(left+5):
                    self.close()
                    raise TimeoutError('Sandbox supervisor timeout')
                return self.conn.recv()
            return _run_child(code, self.tables, self.meta, self.calendar, as_of, self.rulebook, left,evidence_hints)
        finally:
            self.lock.release()

    def close(self):
        if self.worker:
            if self.worker.is_alive(): self.worker.terminate()
            self.worker.join(timeout=3)
            self.conn.close()

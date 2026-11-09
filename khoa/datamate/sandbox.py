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
from .semantic import execution_tables
from .call_contracts import guard_call,guard_helpers


class LimitedOutput(io.StringIO):
    def write(self, value):
        remaining = max(0, 100_000 - self.tell())
        super().write(value[:remaining])
        return len(value)


class MappingModule(types.ModuleType):
    """Compatibility imports preserve the same table/tool objects and contracts."""
    def __getitem__(self,key):
        if key not in self.__dict__: raise KeyError(f'{self.__name__}: unknown name {key!r}; inspect runtime signatures/schema')
        return self.__dict__[key]


def _execute(conn, code, tables, meta, calendar, as_of, rulebook, evidence_hints=None):
    out = LimitedOutput()
    error = None
    tools = VerifiedTools(rulebook, meta.get('readme', ''))
    helper_trace=[]
    evidence={'status':'unavailable'}
    try:
        tables,meta=execution_tables(tables,meta)
        # A locally constructed inspection request supplies the exact question time hints.
        # For arbitrary generated code the AST can still be inspected independently.
        try: evidence=measure_evidence(code,tables,evidence_hints)
        except Exception as exc: evidence={'status':'unavailable','error':str(exc)[:250]}
        sql_errors={};db=None
        try:
            import duckdb
            db = duckdb.connect(':memory:',config={'threads':int(os.environ.get('DATAMATE_SQL_THREADS','1'))})
        except Exception as exc:
            sql_errors['__engine__']=f'{type(exc).__name__}: {exc}'
        if db is not None:
            for name,df in tables.items():
                try: db.register(name,df)
                except Exception as exc: sql_errors[name]=f'{type(exc).__name__}: {exc}'
        def sql(query):
            if db is None: raise RuntimeError('DuckDB unavailable: '+sql_errors.get('__engine__','unknown error')+'; Pandas tables are still available')
            statements=db.extract_statements(query)
            if len(statements)!=1 or str(statements[0].type).split('.')[-1]!='SELECT':
                raise ValueError('SQL route accepts exactly one read-only SELECT/WITH query')
            # Binding catches missing/ambiguous identifiers before the actual computation.
            try: db.execute('EXPLAIN '+query)
            except Exception as exc:
                if sql_errors:
                    raise ValueError(str(exc)+'; SQL registration failures: '+str(sql_errors)+'. Inspect and explicitly cast the affected DataFrame; no rows were dropped.') from exc
                raise
            return db.execute(query).fetchdf()
        def sql_result_answer(frame,typ,rounding='none'):
            from .sql_route import format_result
            helpers.answer(typ,format_result(frame,typ,rounding))
        def prepare_sales(input=None, readme=None, *, table=None, rows=None, df=None, name=None, table_name=None, columns=None):
            """Return normalized flat sales rows and register them as sales_clean for SQL."""
            supplied=[v for v in (input,table,rows,df,name,table_name) if v is not None]
            if len(supplied)!=1: raise ValueError('Supply exactly one table name OR DataFrame using input/table/rows/df/name/table_name; do not pass multiple inputs')
            source=supplied[0]
            if isinstance(source,str):
                if source not in tables: raise KeyError('Unknown input table: '+source+'; available: '+', '.join(tables))
                source=tables[source]
            if not isinstance(source,pd.DataFrame): raise TypeError('Input must be a table name or DataFrame; a table dictionary/list/Series is not a sales table')
            if 'sales_clean' in tables: raise ValueError('sales_clean conflicts with an input table')
            from .semantic import clean_sales_rows
            cleaned=clean_sales_rows(source,meta.get('readme','') if readme is None else readme,columns=columns)
            if db is not None: db.register('sales_clean',cleaned)
            return cleaned
        namespace = {name: getattr(helpers, name) for name in helpers.__all__}
        traced_helpers(namespace,helper_trace)
        guard_helpers(namespace,tools.audit)
        sql=guard_call(sql,'sql',tools.audit)
        sql_result_answer=guard_call(sql_result_answer,'sql_result_answer',tools.audit)
        prepare_sales=guard_call(prepare_sales,'prepare_sales',tools.audit)
        namespace.update(tables=tables, pd=pd, np=np, AS_OF=as_of,
                         tools=tools, inspect_data=lambda plan: execute_probes(tables, plan),
                         dispatch_debt=lambda plan, question: dispatch_debt(tables,plan,tools,as_of,rulebook,meta.get('readme',''),question),
                         CALENDAR=calendar, P=helpers.Periods(as_of, calendar),
                         README=meta.get('readme', ''), RULEBOOK=rulebook,
                         sql=sql,sql_result_answer=sql_result_answer,prepare_sales=prepare_sales,clean_sales_rows=prepare_sales,
                         EXECUTION_REPORT={**meta.get('execution_sales_report',{}),'sql_registration_errors':sql_errors})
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
        for name in ('prepare_sales','clean_sales_rows','sql','sql_result_answer'):
            setattr(helper_module,name,namespace[name])
            helper_module.__all__.append(name)
        table_module=MappingModule('tables')
        table_module.tables=tables
        for name,frame in tables.items():
            if name.isidentifier(): setattr(table_module,name,frame)
        tool_module=MappingModule('tools')
        for name in (*TOOL_SPECS,'registry'):
            setattr(tool_module,name,getattr(tools,name))
        runtime_module=types.ModuleType('runtime')
        runtime_module.__all__=list(namespace)
        for name,value in namespace.items(): setattr(runtime_module,name,value)
        compat={'helpers':helper_module,'tables':table_module,'tools':tool_module,'runtime':runtime_module}
        # Models sometimes spell runtime as a child of a compatibility module.
        # All such imports reference the same objects; no alternate data sources.
        for parent in (helper_module,table_module,tool_module):
            parent.__path__=[]
            parent.runtime=runtime_module
            compat[parent.__name__+'.runtime']=runtime_module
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
               'independent_evidence':evidence,'helper_trace':helper_trace,
               'execution_preparation':meta.get('execution_sales_report',{})})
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
        tables, meta = execution_tables(tables,meta)
        conn.send({'ready': True,'execution_report':meta.get('execution_sales_report',{}),
                   'execution_schema':{name:list(frame.columns) for name,frame in tables.items()}})
    except BaseException:
        conn.send({'ready': False, 'error': traceback.format_exc()}); return
    while True:
        request = conn.recv()
        if request is None: break
        try:
            result=_run_child(request['code'], tables, meta, calendar, request['as_of'], rulebook, request['timeout'],request.get('evidence_hints'))
        except Exception as exc:
            result={'answer':None,'stdout':'','error':f'Sandbox child failed: {type(exc).__name__}: {exc}',
                    'recovery':'Child execution failed; no answer was accepted. Retry a corrected slot within the repair budget.'}
        conn.send(result)
    conn.close()


class Sandbox:
    def __init__(self, biz_dir, calendar, rulebook):
        self.biz_dir, self.calendar, self.rulebook = str(biz_dir), calendar, rulebook
        self.lock = threading.Lock()
        self.worker = None
        self.execution_report={}
        self.execution_schema={}
        if 'fork' in mp.get_all_start_methods():
            self._start_worker(180)
        else:
            self.tables, self.meta = load_business(biz_dir)
            self.tables,self.meta=execution_tables(self.tables,self.meta)
            self.execution_report=self.meta.get('execution_sales_report',{})
            self.execution_schema={name:list(frame.columns) for name,frame in self.tables.items()}

    def _start_worker(self,timeout):
        # Spawn safely even when the parent has inference threads. A supervisor
        # crash invalidates this worker only; later repaired slots may restart it.
        ctx=mp.get_context('spawn')
        self.conn,child=ctx.Pipe()
        self.worker=ctx.Process(target=_business_worker,args=(child,self.biz_dir,self.calendar,self.rulebook))
        self.worker.start();child.close()
        if not self.conn.poll(timeout): self.close();raise TimeoutError('Business load timeout')
        status=self.conn.recv()
        if not status['ready']: self.close();raise RuntimeError(status['error'])
        self.execution_report=status.get('execution_report',{})
        self.execution_schema=status.get('execution_schema',{})

    def run(self, code, as_of, timeout=20, evidence_hints=None):
        started=time.monotonic()
        if not self.lock.acquire(timeout=max(.01,timeout)):
            return {'answer':None,'stdout':'','tool_audit':[],
                    'error':'Execution timeout while waiting for business sandbox','seconds':round(time.monotonic()-started,3)}
        try:
            left=max(.01,timeout-(time.monotonic()-started))
            if 'fork' in mp.get_all_start_methods() and (self.worker is None or not self.worker.is_alive()):
                self.close();self._start_worker(left)
                left=max(.01,timeout-(time.monotonic()-started))
            if self.worker:
                self.conn.send({'code': code, 'as_of': as_of, 'timeout': left,'evidence_hints':evidence_hints})
                if not self.conn.poll(left+5):
                    self.close()
                    raise TimeoutError('Sandbox supervisor timeout')
                return self.conn.recv()
            return _run_child(code, self.tables, self.meta, self.calendar, as_of, self.rulebook, left,evidence_hints)
        except (OSError,EOFError,TimeoutError,RuntimeError) as exc:
            self.close()
            return {'answer':None,'stdout':'','tool_audit':[],
                'error':f'Sandbox worker failure: {type(exc).__name__}: {exc}',
                'recovery':'Worker invalidated; the next repair attempt starts a fresh worker. No answer accepted.',
                'seconds':round(time.monotonic()-started,3)}
        finally:
            self.lock.release()

    def close(self):
        if self.worker:
            if self.worker.is_alive(): self.worker.terminate()
            self.worker.join(timeout=3)
            self.conn.close()
            self.worker=None

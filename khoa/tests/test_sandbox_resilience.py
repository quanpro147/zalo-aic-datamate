"""Data-layout and call-contract regressions from the 99-question G4 run."""
from pathlib import Path
import inspect
import sys
from unittest import mock

import pandas as pd
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate import helpers
from datamate.call_contracts import helper_functions
from datamate.code_normalization import normalize_runtime_imports
from datamate.semantic import clean_sales_rows,execution_tables
from datamate.sandbox import _execute
from datamate.verified_tools import static_tool_errors


def register():
    return pd.DataFrame({'order date':pd.to_datetime(['2026-01-01','2026-01-02']),
        'product code':['A','B'],'qty':[1,2],'line amount':[10,20]})


def execute(code,tables=None,meta=None):
    conn=mock.Mock()
    _execute(conn,code,{'sales':register()} if tables is None else tables,meta or {'readme':''},
             pd.DataFrame(),'2026-01-02','runtime rules')
    return conn.send.call_args.args[0]


def test_register_without_order_id_does_not_invent_or_fill_orders():
    source=register();source.loc[1,'order date']=pd.NaT
    result=clean_sales_rows(source)
    assert pd.isna(result.loc[1,'order date'])
    assert 'order_id' not in result
    assert len(result)==2


def test_invoice_headers_do_not_need_a_product_column():
    source=pd.DataFrame({'order_id':['A',None],'order date':[pd.Timestamp('2026-01-01'),pd.NaT],
                         'tong thanh toan':[10,20]})
    result=clean_sales_rows(source)
    assert result.loc[1,'order_id']=='A'
    assert result.loc[1,'order date']==pd.Timestamp('2026-01-01')


def test_explicit_columns_preserve_custom_names_and_input():
    source=pd.DataFrame({'invoice':['A',None],'issued':[pd.Timestamp('2026-01-01'),pd.NaT],'net':[10,20]})
    result=clean_sales_rows(source,columns={'order_id':'invoice','order_date':'issued','line_amount':'net'})
    assert result.loc[1,'invoice']=='A'
    assert pd.isna(source.loc[1,'invoice'])
    with pytest.raises(ValueError,match='existing column'):
        clean_sales_rows(source,columns={'order_date':'missing'})


@pytest.mark.parametrize('call',[
    "prepare_sales('sales')", "prepare_sales(tables['sales'])", "prepare_sales(table='sales')",
    "prepare_sales(rows=tables['sales'])", "prepare_sales(df=tables['sales'])", "prepare_sales(name='sales')",
    "prepare_sales(table_name='sales')", "clean_sales_rows(df=tables['sales'])",
    "prepare_sales(*['sales'], **{'readme':README})",
])
def test_sales_adapter_accepts_unambiguous_argument_forms(call):
    result=execute('df='+call+"\nanswer('number',len(df))")
    assert result['error'] is None,result
    assert result['answer']=={'type':'number','answer':2}


@pytest.mark.parametrize('call',[
    "prepare_sales('sales',table='sales')", "prepare_sales(tables)", "prepare_sales('missing')",
    "prepare_sales(rows=tables['sales']['qty'])", "prepare_sales('sales',unknown=True)",
])
def test_invalid_sales_arguments_cannot_be_suppressed_into_a_guessed_answer(call):
    result=execute('try:\n '+call+"\nexcept Exception:\n pass\nanswer('number',0)")
    assert result['answer'] is None
    assert result['error']
    assert any(x['status']=='failed' for x in result['tool_audit'])


@pytest.mark.parametrize('name',sorted(helper_functions()))
def test_every_public_function_has_static_binding_feedback(name):
    # Invalid argument names are checked for every helper, including imports
    # with aliases. Runtime expanded **kwargs are checked by guarded functions.
    if name in ('prepare_sales','clean_sales_rows','sql','sql_result_answer'):
        code=f'{name}(definitely_invalid_argument=1)'
    else:
        code=f'from helpers import {name} as fn\nfn(definitely_invalid_argument=1)'
    errors=static_tool_errors(code)
    assert errors and any('Exact signature:' in error for error in errors),(name,errors)


def test_runtime_expanded_kwargs_include_signature_and_keep_failure_audit():
    result=execute("kwargs={'order_col':'order_id','date_col':'order date'}\n"
        "try:\n valid_orders(tables['sales'],**kwargs)\nexcept Exception:\n pass\nanswer('number',0)")
    assert result['answer'] is None
    failure=next(x for x in result['tool_audit'] if x['status']=='failed')
    assert 'Exact signature: valid_orders' in failure['error']
    assert 'Filter date/period/channel' in failure['error']


def test_alias_imports_of_tools_are_checked():
    assert static_tool_errors("from tools import safe_sum as summation\nsummation(rows,wrong=1)",['rows'])
    assert static_tool_errors("import tools as t\nt.safe_sum(rows,wrong=1)",['rows'])


def test_helpers_runtime_and_mapping_imports_refer_to_same_data():
    code="""from helpers.runtime import tables, answer, AS_OF
import tables as imported_tables
import tools as imported_tools
assert imported_tables['sales'] is tables['sales']
value=imported_tools['safe_sum'](tables['sales'],column='line amount')
answer('number',value)
"""
    code,audit=normalize_runtime_imports(code)
    assert audit
    assert static_tool_errors(code,['sales'])==[]
    result=execute(code)
    assert result['error'] is None,result
    assert result['answer']=={'type':'number','answer':30}


def test_optional_preparation_failure_preserves_raw_data_and_other_families():
    source=register()
    with mock.patch('datamate.semantic.clean_sales_rows',side_effect=ValueError('unsupported layout')), \
         mock.patch('datamate.operational_metrics.execution_views',side_effect=ValueError('ambiguous ledger')):
        prepared,meta=execution_tables({'sales':source},{'readme':''})
    assert prepared['sales'] is source
    warnings=meta['execution_sales_report']['warnings']
    assert {x['stage'] for x in warnings}>={'clean_sales_rows','operational'}
    result=execute("answer('number',len(tables['sales']))",prepared,meta)
    assert result['error'] is None,result
    assert result['answer']['answer']==2


def test_model_repair_receives_sandbox_failure_instead_of_aborting_question():
    from test_code_vote import VoteSandbox,VoteLLM
    from datamate.agent import Agent
    from datamate.profiler import Profiler
    class FlakySandbox(VoteSandbox):
        def __init__(self):self.calls=0
        def run(self,*args,**kwargs):
            self.calls+=1
            if self.calls==1:raise RuntimeError('worker pipe disappeared')
            return super().run(*args,**kwargs)
    llm=VoteLLM([12,12,12],repairs=[12])
    agent=Agent(llm,Profiler({}, {'readme':''}),FlakySandbox(),'Rules',pd.DataFrame(),
        code_only=True,code_vote=True,code_vote_k=3,code_vote_parallel=False,max_retries=2)
    answer,log=agent.solve({'question':'tổng bao nhiêu','as_of_date':'2026-01-02'})
    assert answer=={'type':'number','answer':12},log
    assert log['code_vote']['programs'][0]['attempt']==2
    assert 'Sandbox execution failed' in next(e for e in log['events'] if e.get('error'))['error']


def test_sql_engine_failure_does_not_disable_pandas_helpers():
    with mock.patch('duckdb.connect',side_effect=RuntimeError('engine unavailable')):
        result=execute("answer('number',len(tables['sales']))")
    assert result['error'] is None,result
    assert result['answer']['answer']==2
    with mock.patch('duckdb.connect',side_effect=RuntimeError('engine unavailable')):
        failed=execute("sql('SELECT 1')\nanswer('number',1)")
    assert failed['answer'] is None
    assert 'Pandas tables are still available' in failed['error']


def test_worker_failure_is_recoverable_on_next_attempt():
    import threading
    from datamate.sandbox import Sandbox
    sandbox=Sandbox.__new__(Sandbox)
    sandbox.lock=threading.Lock();sandbox.worker=None
    def start(timeout):
        sandbox.worker=mock.Mock()
        sandbox.conn=mock.Mock()
        sandbox.conn.poll.return_value=True
        sandbox.conn.recv.return_value={'answer':{'type':'number','answer':12},'error':None}
    with mock.patch('datamate.sandbox.mp.get_all_start_methods',return_value=['fork','spawn']), \
         mock.patch.object(sandbox,'_start_worker',side_effect=start):
        start(10)
        sandbox.conn.send.side_effect=BrokenPipeError('worker disappeared')
        first=sandbox.run("answer('number',12)",'2026-01-02')
        assert first['answer'] is None and 'Worker invalidated' in first['recovery']
        second=sandbox.run("answer('number',12)",'2026-01-02')
        assert second['answer']=={'type':'number','answer':12}
        sandbox.close()

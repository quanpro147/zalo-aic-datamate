"""End-to-end SQL formatting, restored sales, queue reservation and ledger contracts."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.sql_route import compile_request,format_result
from datamate.sandbox import _execute
from datamate.llm import RequestGate
from datamate.llm import LocalLLM
from datamate.agent import cluster_vote_answers,Agent
from datamate.profiler import Profiler
from datamate.operational_metrics import propose,debt_ledger,outstanding
from datamate.extended_metrics import InsufficientEvidence
from datamate.extended_metrics import propose as propose_extended
from datamate.semantic import build_views
from datamate.helpers import Period
from datamate.cleaning import status_kind
from datamate.intent_guard import intent_errors
from datamate.intent_rules import supported_question
from datamate.metrics import Intent

RULES=(Path(__file__).resolve().parents[1]/'samples100_v2/rulebook.md').read_text(encoding='utf8')


def test_shipping_word_does_not_match_cancellation_substring():
    assert status_kind('Đang vận chuyển')=='dang_giao'
    assert status_kind('Đã huỷ')=='huy'
    assert status_kind('Order cancelled by customer')=='huy'


def test_prescription_complement_is_not_stock_and_cannot_be_inverted():
    question='Trừ thuốc kê đơn ra, tháng 8/2026 các mặt hàng còn lại bán được bao nhiêu tiền?'
    assert supported_question(question)
    wrong=Intent('revenue',{'start':'2026-08-01','end':'2026-08-31'},filters={'prescription':'yes'})
    assert any('complement' in error for error in intent_errors(wrong,question,'2026-09-01'))
    assert not supported_question('Cuối ngày các mặt hàng còn lại mấy cái trong kho?')


def test_product_names_with_ko_prefix_do_not_trigger_unsold_products_metric():
    sales=pd.DataFrame({'order_id':['A'],'order date':['2026-01-01'],'status':['completed'],
        'product name':['Chống thấm Kova CT-11A tường 20kg'],'qty':[1],'line amount':[100]})
    tables={'sales':sales};views=build_views(tables,{})
    q={'question':'Xem giúp tháng 1/2026 mặt hàng Chống thấm Kova CT-11A tường 20kg bán được tổng cộng bao nhiêu thùng?',
       'as_of_date':'2026-02-01'}
    assert propose_extended(q,views,tables,RULES,pd.DataFrame()) is None


def execute(code,tables=None):
    conn=Mock()
    _execute(conn,code,tables or {},{},pd.DataFrame(),'2026-02-01',RULES)
    return conn.send.call_args.args[0]


@pytest.mark.parametrize('query,typ,rounding,expected',[
    ('SELECT 10.5 AS v','number','money',11),
    ('SELECT 12.345 AS v','percent','none',12.35),
    ("SELECT 'Tên thật' AS v",'string','none','Tên thật'),
    ("SELECT DATE '2026-01-02' AS v",'date','none','2026-01-02'),
    ('SELECT FALSE AS v','boolean','none',False),
    ('SELECT 10 AS added,20 AS repaid','list','money',[10,20]),
    ("SELECT 'Lan' AS khach_hang,12 AS so_tien_no",'table','money',{'columns':['khach_hang','so_tien_no'],'rows':[['Lan',12]]}),
])
def test_typed_sql_executes_and_formats_real_duckdb_results(query,typ,rounding,expected):
    result=execute(compile_request({'query':query,'type':typ,'rounding':rounding,'reason':''}))
    assert result['error'] is None,result
    assert result['answer']=={'type':typ,'answer':expected}


def test_sql_decline_and_null_are_distinct_from_zero():
    result=execute(compile_request({'query':'','type':'unanswerable','rounding':'none','reason':'No receipts recorded'}))
    assert result['answer']['type']=='unanswerable'
    for query in ('SELECT NULL AS x','SELECT 1 AS x,2 AS y','SELECT 1; SELECT 2','CREATE TABLE x(v INT)'):
        result=execute(compile_request({'query':query,'type':'number','rounding':'none','reason':''}))
        assert result['error'] and result['answer'] is None
    with pytest.raises(ValueError): format_result(pd.DataFrame({'x':[1]}),'boolean')


def test_continuation_rows_are_restored_before_python_or_sql_filters():
    sales=pd.DataFrame({'order_id':['A',None,'B',None],
        'order date':pd.to_datetime(['2026-01-01',None,'2026-01-02',None]),
        'status':['completed',None,'cancelled',None],
        'product name':['Tea','Coffee','Tea','Coffee'],'qty':[1,2,1,2],'line amount':[10,30,100,300]})
    code="df=tables['sales']; x=df[df['order date']=='2026-01-01']; answer('number',int(x['line amount'].sum()))"
    result=execute(code,{'sales':sales})
    assert result['answer']['answer']==40,result
    assert sales['order date'].isna().sum()==2  # Caller/raw source is not mutated.
    request={'query':'SELECT SUM(line_amount) FROM dm_sales WHERE is_valid_sale',
             'type':'number','rounding':'money','reason':''}
    result=execute(compile_request(request),{'sales':sales})
    assert result['answer']['answer']==40,result
    assert result['execution_preparation']['normalized']==['sales']


def test_reserved_short_slot_and_release_preserve_capacity():
    gate=RequestGate(3)
    assert gate.acquire(False,0) and gate.acquire(False,0)
    assert not gate.acquire(False,0)
    assert gate.acquire(True,0)
    assert not gate.acquire(True,0)
    gate.release(True);gate.release(False);gate.release(False)
    assert gate.active==gate.long_active==0
    assert gate.acquire(False,0)
    assert cluster_vote_answers([{'member':'sql','answer':{'type':'abstain'}}])==[]


def test_real_agent_sql_stage_has_sql_schema_and_no_python_example_context():
    class LLM(LocalLLM):
        def __init__(self): super().__init__();self.requests=[]
        def complete_n(self,role,system,prompt,n,stage='',**kwargs):
            self.requests.append((stage,system,prompt))
            if stage=='sql':
                return [json.dumps({'query':'SELECT 12 AS x','type':'number','rounding':'none','reason':''})]
            return ["answer('number',12)"]
    class Runtime:
        def run(self,code,as_of,**kwargs):return execute(code)
    llm=LLM()
    agent=Agent(llm,Profiler({}, {'readme':''}),Runtime(),RULES,pd.DataFrame(),code_vote=True,
                code_vote_k=3,code_vote_strategy='chase',max_retries=0)
    result,log=agent.solve({'question':'tồn kho cuối ngày là bao nhiêu','as_of_date':'2026-01-31'})
    assert result=={'type':'number','answer':12},log
    sql_requests=[row for row in llm.requests if row[0]=='sql']
    assert len(sql_requests)==1
    assert 'ILLUSTRATIVE VERIFIED CODE PATTERNS' not in sql_requests[0][2]
    assert 'HELPER SIGNATURES' not in sql_requests[0][1]
    assert 'primitive_registry' not in sql_requests[0][2]
    assert not any(row[0]=='chase_plan' for row in llm.requests)


def ledger_fixture():
    frame=pd.DataFrame({'Mã hóa đơn':['a','b','c','d'],
        'Ngày đặt':pd.to_datetime(['2026-01-01']*4),'Tổng thanh toán':[100,80,500,900],
        'Hình thức thanh toán':['ghi nợ','ghi nợ','COD','ghi nợ']})
    orders=pd.DataFrame({'order_id':['a','b','c','d'],'status_kind':['hoan_thanh','tra','hoan_thanh','huy'],
        'pay_kind':['ghi_no','ghi_no','cod','ghi_no'],'channel':['counter']*4,
        'customer_key':['k1','k2','k3','k4'],'customer_name':['Lan','Bình','C','D']})
    receipts=pd.DataFrame({'Mã phiếu thu':['p1','p2','p3'],'Mã hóa đơn':['a','a','b'],
        'Ngày thu':pd.to_datetime(['2026-01-01','2026-01-03','2026-01-10']),'Số tiền thu':[20,30,50]})
    views=SimpleNamespace(valid=lambda _:True,orders=orders,report={'mapping':{'orders':{'table':'headers',
        'columns':{'order_id':'Mã hóa đơn','order_date':'Ngày đặt','pay_kind':'Hình thức thanh toán'}}}})
    return {'headers':frame,'thanh_toan':receipts},views


def test_debt_binding_uses_dated_receipts_keeps_returns_and_excludes_cod_cancel():
    tables,views=ledger_fixture()
    headers,payments,evidence=debt_ledger(tables,views)
    result=outstanding(headers,payments,'2026-01-05')
    assert dict(zip(result.order_id,result.balance))=={'a':50,'b':80}
    question={'question':'top 2 khách có công nợ lớn nhất đến hết ngày 05/01/2026 và số nợ từng người',
              'as_of_date':'2026-02-01'}
    answer,_=propose(question,views,tables,RULES,pd.DataFrame())
    assert answer=={'type':'table','answer':{'columns':['khach_hang','so_tien_no'],'rows':[['Bình',80],['Lan',50]]}}
    tables['thanh_toan'].loc[1,'Mã phiếu thu']='p1'
    with pytest.raises(InsufficientEvidence):debt_ledger(tables,views)


@pytest.mark.parametrize('receipt_column,order_column',[
    ('Mã GD','Mã giao dịch'),('Mã GD','Số CT'),('Mã phiếu thu','Mã hóa đơn')])
def test_receipt_identity_is_separate_from_invoice_fk(receipt_column,order_column):
    tables,views=ledger_fixture()
    tables['thanh_toan']=tables['thanh_toan'].rename(columns={
        'Mã phiếu thu':receipt_column,'Mã hóa đơn':order_column})
    headers,payments,_=debt_ledger(tables,views)
    assert dict(zip(outstanding(headers,payments,'2026-01-05').order_id,
                    outstanding(headers,payments,'2026-01-05').balance))=={'a':50,'b':80}


def test_debt_contract_requires_complete_reconciled_journal_and_recognizes_natural_topk():
    tables,views=ledger_fixture()
    tables['headers']['Khách đã trả']=[50,50,0,0]
    q={'question':'Tính đến hết ngày 05/01/2026, 2 khách nào đang nợ nhiều nhất, mỗi người còn nợ bao nhiêu?',
       'as_of_date':'2026-02-01'}
    result,evidence=propose(q,views,tables,RULES,pd.DataFrame())
    assert result['answer']['rows']==[['Bình',80],['Lan',50]]
    assert evidence['release_direct'] and evidence['journal_reconciled']
    # A missing later receipt changes historical coverage guarantees, even if this
    # particular cutoff's arithmetic happens to stay correct.
    tables['thanh_toan']=tables['thanh_toan'].iloc[:2]
    with pytest.raises(InsufficientEvidence,match='reconcile'):
        propose(q,views,tables,RULES,pd.DataFrame())


def delivery_fixture():
    return {'phieu_giao':pd.DataFrame({'Mã đơn hàng':['A','A','A','B','A'],
        'Lần giao':[1,1,2,1,3],
        'Ngày giao hàng':['2026-01-03','2026-01-03','2026-01-04','2026-01-04','2026-02-01'],
        'Tên hàng hóa':['Tea','Coffee','Tea','Tea','Tea']})}


@pytest.mark.parametrize('text',[
    'Giúp mình đếm số đợt giao hàng trong tháng 1/2026.',
    'Tháng 1/2026 xe đã giao tổng cộng mấy đợt hàng?',
    'Tháng này cửa hàng đã chở giao bao nhiêu đợt hàng cho khách nhỉ'])
def test_delivery_counts_events_across_orders_and_lines_with_partial_current_month(text):
    q={'question':text,'as_of_date':'2026-01-31'}
    result,evidence=propose(q,None,delivery_fixture(),RULES,pd.DataFrame())
    assert result=={'type':'number','answer':3}
    assert evidence['release_direct']


def test_delivery_rejects_named_filters_conflicting_dates_and_empty_keys():
    from datamate.operational_metrics import delivery_events,execution_views
    for suffix in ['cho khách Lan','ở Hà Nội','của nhân viên An','theo từng ngày']:
        q={'question':'Tháng 1/2026 giao tổng cộng mấy đợt hàng '+suffix,'as_of_date':'2026-02-01'}
        assert propose(q,None,delivery_fixture(),RULES,pd.DataFrame()) is None
    tables=delivery_fixture()
    frames,_=execution_views(tables,None)
    assert len(frames['dm_delivery_events'])==4
    request={'query':"SELECT COUNT(*) FROM dm_delivery_events WHERE delivery_date < DATE '2026-02-01'",
             'type':'number','rounding':'none','reason':''}
    assert execute(compile_request(request),tables)['answer']['answer']==3
    tables['phieu_giao'].loc[1,'Ngày giao hàng']='2026-01-05'
    with pytest.raises(InsufficientEvidence,match='multiple dates'):delivery_events(tables)
    tables=delivery_fixture();tables['phieu_giao'].loc[0,'Mã đơn hàng']=' '
    with pytest.raises(InsufficientEvidence,match='keys missing'):delivery_events(tables)


@pytest.mark.parametrize('metric',['debt','delivery'])
def test_agent_releases_operational_contract_without_requesting_code_votes(metric):
    from datamate.semantic import Views
    class NoLLM(LocalLLM):
        def complete(self,*args,**kwargs):raise AssertionError('Unnecessary LLM call')
        def complete_n(self,*args,**kwargs):raise AssertionError('Unnecessary LLM call')
    if metric=='debt':
        tables,stub=ledger_fixture()
        tables['headers']['Khách đã trả']=[50,50,0,0]
        report={**stub.report,'roles':{'orders':{'ok':True},'order_identity':{'ok':True}}}
        views=Views(orders=stub.orders,report=report)
        question='Cho bảng 2 khách còn nợ nhiều nhất tính đến hết ngày 05/01/2026, kèm số tiền còn nợ.'
        expected={'type':'table','answer':{'columns':['khach_hang','so_tien_no'],'rows':[['Bình',80],['Lan',50]]}}
    else:
        tables=delivery_fixture();views=Views()
        question='Tháng 1/2026 xe đã giao tổng cộng mấy đợt hàng?'
        expected={'type':'number','answer':3}
    agent=Agent(NoLLM(),Profiler(tables,{}),None,RULES,pd.DataFrame(),views=views,
                code_vote=True,code_vote_k=3,code_vote_strategy='chase',max_retries=2)
    result,log=agent.solve({'question':question,'as_of_date':'2026-02-01'})
    assert result==expected,log
    assert log['path']=='extended_fast' and not log['events']


def test_debt_totals_keep_walkins_customer_counts_do_not_and_age_uses_order_date():
    tables,views=ledger_fixture()
    views.orders.loc[1,'customer_key']=''
    q={'question':'Đến hết ngày 05/01/2026, khách còn nợ tổng cộng bao nhiêu tiền?', 'as_of_date':'2026-02-01'}
    assert propose(q,views,tables,RULES,pd.DataFrame())[0]=={'type':'number','answer':130}
    q['question']='Đến hết ngày 05/01/2026, có bao nhiêu khách còn nợ?'
    assert propose(q,views,tables,RULES,pd.DataFrame())[0]=={'type':'number','answer':1}
    q['question']='Đến hết ngày 05/01/2026, tổng tiền khách còn nợ ở các đơn đã đặt quá 4 ngày là bao nhiêu?'
    assert propose(q,views,tables,RULES,pd.DataFrame())[0]=={'type':'number','answer':0}


@pytest.mark.parametrize('wording,expected',[
    ('ghi nợ thêm bao nhiêu và thu nợ bao nhiêu',[160,80]),
    ('thu nợ bao nhiêu và ghi nợ thêm bao nhiêu',[80,160]),
    ('thu nợ bao nhiêu và ghi nợ thêm bao nhiêu? Trả lời hai số: nợ thêm, trả được',[160,80]),
    ('ghi nợ thêm bao nhiêu',160)])
def test_debt_cashflows_keep_requested_measure_count_and_order(wording,expected):
    tables,views=ledger_fixture()
    q={'question':'Tháng 1/2026 cửa hàng '+wording,'as_of_date':'2026-02-01'}
    result,_=propose(q,views,tables,RULES,pd.DataFrame())
    assert result=={'type':'list' if isinstance(expected,list) else 'number','answer':expected}

"""Adversarial checks for new retail metric candidates and abstention boundaries."""
import sys
from pathlib import Path
import pandas as pd
import pytest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.extended_metrics import (InsufficientEvidence, slow_mover_count, gross_profit,
    net_profit, purchase_total, weighted_purchase_price, debt_total, price_effect, selling_price,
    top_gross_profit, propose)
from datamate.helpers import Period
from datamate.semantic import build_views

RULES=(Path(__file__).resolve().parents[1]/'samples100_v2'/'rulebook.md').read_text(encoding='utf-8')


def test_slow_mover_excludes_fee_and_future_with_exact_boundaries():
    df=pd.DataFrame({'order_id':['a','b','c','d','e'],
        'order_date':pd.to_datetime(['2026-01-01','2026-01-02','2026-01-03','2026-01-02','2026-01-08']),
        'product_code':['X','X','Y','fee','Z'],'product_name':['X','X','Y','Phí phục vụ','Z']})
    result=slow_mover_count(df,Period('2026-01-02','2026-01-07'))
    assert result.value==0
    assert result.evidence['previous_products']==1


def test_profit_uses_sold_quantity_and_rejects_missing_cost():
    df=pd.DataFrame({'line_amount':[1000,200],'qty':[2,1],'qty_base':[48,1],'cost_unit':[300,100]})
    assert gross_profit(df).value==500
    assert net_profit(df,pd.DataFrame({'amount':[150,50]})).value==300
    df.loc[0,'cost_unit']=None
    with pytest.raises(InsufficientEvidence): gross_profit(df)


def test_purchase_requires_one_header_per_document():
    df=pd.DataFrame({'purchase_id':['A','B'],'purchase_date':['2026-01-01','2026-01-31'],'amount':[10,20]})
    assert purchase_total(df,Period('2026-01-01','2026-01-31')).value==30
    df.loc[1,'purchase_id']='A'
    with pytest.raises(InsufficientEvidence): purchase_total(df,Period('2026-01-01','2026-01-31'))


def test_purchase_average_is_quantity_weighted_not_mean_of_prices():
    rows=pd.DataFrame({'qty':[1,3],'unit_price':[100,200]})
    assert weighted_purchase_price(rows).value==175


def test_debt_cutoff_and_aggregation():
    headers=pd.DataFrame({'order_id':['A','B'],'order_date':['2026-01-01','2026-01-02'],'total':[100,80]})
    payments=pd.DataFrame({'payment_id':['p1','p2','p3'],'order_id':['A','A','B'],
                           'payment_date':['2026-01-03','2026-01-10','2026-01-03'],'amount':[30,70,90]})
    assert debt_total(headers,payments,'2026-01-05').value==70
    payments.loc[1,'payment_id']='p1'
    with pytest.raises(InsufficientEvidence): debt_total(headers,payments,'2026-01-05')


def test_price_effect_counts_both_windows_and_zero_denominator():
    sales=pd.DataFrame({'order_date':['2026-01-01','2026-01-02','2026-01-03','2026-01-04'],
                        'qty_base':[2,3,4,6]})
    assert price_effect(sales,'2026-01-03',2).value==100
    with pytest.raises(InsufficientEvidence): price_effect(sales,'2026-01-01',2)


def test_selling_price_converts_sold_unit_and_rejects_multiple_prices():
    rows=pd.DataFrame({'unit_price':[240,10],'qty':[1,2],'qty_base':[24,2]})
    assert selling_price(rows).value==10
    rows.loc[1,'unit_price']=12
    with pytest.raises(InsufficientEvidence): selling_price(rows)


def test_top_gross_profit_aggregates_by_product():
    rows=pd.DataFrame({'product_code':['B','A','A'],'product_name':['Beta','Alpha','Alpha'],
        'line_amount':[90,70,80],'qty':[1,1,1],'cost_unit':[10,20,20]})
    assert top_gross_profit(rows).value=='Alpha'


def test_candidate_fails_closed_for_unknown_rules_and_ambiguous_question():
    sales=pd.DataFrame({'order_id':['A','B'],'order date':pd.to_datetime(['2026-01-01','2026-01-08']),
        'status':['completed','completed'],'product name':['X','Y'],'qty':[1,1],'line amount':[10,20]})
    views=build_views({'sales':sales},{})
    q={'question':'Số món trong 7 ngày gần nhất không bán được lần nào','as_of_date':'2026-01-08'}
    assert propose(q,views,{'sales':sales},RULES,pd.DataFrame())[0]['answer']==1
    with pytest.raises(InsufficientEvidence): propose(q,views,{'sales':sales},'other rules',pd.DataFrame())
    q['question']='Số món trong 7 ngày gần nhất không bán được lần nào của nhân viên An'
    assert propose(q,views,{'sales':sales},RULES,pd.DataFrame()) is None


def test_non_prescription_sales_is_not_misread_as_slow_moving_stock():
    sales=pd.DataFrame({'order_id':['A'],'order date':['2026-01-01'],'status':['completed'],
        'product name':['Mask'],'qty':[1],'line amount':[10]})
    views=build_views({'sales':sales},{})
    q={'question':'Tháng 1/2026 hàng không kê đơn bán được bao nhiêu tiền?',
       'as_of_date':'2026-02-01'}
    assert propose(q,views,{'sales':sales},RULES,pd.DataFrame()) is None


def test_exact_selling_price_is_a_direct_contract_candidate():
    sales=pd.DataFrame({'order_id':['A','B'],'order date':pd.to_datetime(['2026-01-02','2026-01-02']),
        'status':['cancelled','completed'],'product name':['Tea','Tea'],'qty':[1,1],
        'unit':['box','box'],'unit price':[240,240],'line amount':[240,240]})
    conversions=pd.DataFrame({'product name':['Tea'],'large unit':['box'],'factor':[24],'base unit':['bag']})
    views=build_views({'sales':sales,'conversions':conversions},{})
    q={'question':'Ngày 02/01/2026 giá bán một bag Tea là bao nhiêu?', 'as_of_date':'2026-01-03'}
    answer,evidence=propose(q,views,{'sales':sales,'conversions':conversions},RULES,pd.DataFrame())
    assert answer=={'type':'number','answer':10}
    assert evidence['release_direct'] is True


def test_purchase_average_binds_unique_header_detail_source():
    sales=pd.DataFrame({'order_id':['A'],'order date':['2026-01-02'],'status':['completed'],
        'product name':['Tea'],'qty':[1],'unit price':[10],'line amount':[10]})
    headers=pd.DataFrame({'Mã nhập hàng':['P1','P2'],'Thời gian':['2026-01-03','2026-01-04'],
        'Trạng thái':['Đã nhập','Đã nhập']})
    details=pd.DataFrame({'Mã nhập hàng':['P1','P2'],'STT':[1,1],'Tên hàng':['Tea','Tea'],
        'ĐVT':['box','box'],'Số lượng':[1,3],'Đơn giá':[100,200]})
    tables={'sales':sales,'DanhSachNhapHang':headers,'DanhSachChiTietNhapHang':details}
    views=build_views(tables,{})
    q={'question':'Tháng 1/2026 giá nhập bình quân một box Tea là bao nhiêu?',
       'as_of_date':'2026-02-01'}
    answer,evidence=propose(q,views,tables,RULES,pd.DataFrame())
    assert answer=={'type':'number','answer':175}
    assert evidence['metric']=='weighted_purchase_price'


def test_extended_fast_requires_code_vote_confirmation():
    from datamate.agent import Agent
    from datamate.profiler import Profiler
    candidate={'type':'number','answer':5}
    agent=Agent(Mock(),Profiler({}, {'readme':''}),Mock(),'rules',pd.DataFrame(),code_vote=True)
    agent._code_path=Mock(return_value={'type':'number','answer':6})
    with patch('datamate.extended_metrics.propose',return_value=(candidate,{'metric':'test'})):
        result,log=agent.solve({'question':'test','as_of_date':'2026-01-01'})
    assert result['type']=='abstain'
    assert agent._code_path.call_args.kwargs['independent_answer']==candidate
    agent._code_path.return_value=candidate
    with patch('datamate.extended_metrics.propose',return_value=(candidate,{'metric':'test'})):
        result,log=agent.solve({'question':'test','as_of_date':'2026-01-01'})
    assert result==candidate
    assert log['extended_fast']['metric']=='test'


def test_versioned_extended_contract_bypasses_code_generation():
    from datamate.agent import Agent
    from datamate.profiler import Profiler
    candidate={'type':'number','answer':5}
    agent=Agent(Mock(),Profiler({}, {'readme':''}),Mock(),'rules',pd.DataFrame(),code_vote=True)
    agent._code_path=Mock(side_effect=AssertionError('direct contract must not call code path'))
    evidence={'metric':'test','release_direct':True,'contract':'test@1'}
    with patch('datamate.extended_metrics.propose',return_value=(candidate,evidence)):
        result,log=agent.solve({'question':'test','as_of_date':'2026-01-01'})
    assert result==candidate
    assert log['path']=='extended_fast'
    assert log['corroboration']=='deterministic_metric_contract'
    agent._code_path.assert_not_called()

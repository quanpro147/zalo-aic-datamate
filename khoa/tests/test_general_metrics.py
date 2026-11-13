"""Independent synthetic schemas: deliberately not copied from training answers."""
from pathlib import Path
from types import SimpleNamespace
import sys
import pandas as pd
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.general_metrics import (unit_factor,purchase_views,inventory_views,lot_views,
    snapshot_date,expense_view,propose,requested_factor,InsufficientEvidence)
from datamate.cleaning import col_key,infer_and_convert
from datamate.semantic import build_views
from datamate.metrics import Intent,run
from datamate.helpers import Periods
from datamate.intent_rules import parse_intent_rules

RULES=(Path(__file__).resolve().parents[1]/'samples100_v2/rulebook.md').read_text(encoding='utf8')
README='Dữ liệu có đến hết 31/01/2026. Nhập hàng theo phiếu. Tồn cuối kỳ theo đơn vị cơ bản.'


def fixture():
    products=pd.DataFrame({'code':['A','B'],'name':['Industrial bolt','Tea'],'base_unit':['cái','gói'],'group':['hardware','food']})
    views=SimpleNamespace(products=products,report={'unit_conversions':[
        {'code':'A','unit':'hop','base_unit':'cái','factor':5.}],
        'mapping':{'products':{'table':'catalogue'}}},valid=lambda role:True,
        orders=pd.DataFrame({'order_id':['s1','s2'],'status_kind':['tra','huy']}))
    tables={'catalogue':pd.DataFrame({'Mã hàng':['A','B'],'Tên hàng':['Industrial bolt','Tea'],
        'Loại hàng hóa':['Hàng hóa','Hàng hóa'],'Giá vốn':[25,7]}),
        'phieu_nhap':pd.DataFrame({'Mã phiếu nhập':['p1','p2'],'Ngày nhập':['2026-01-01','2026-01-02'],
            'Trạng thái':['Hoàn thành','Huỷ'],'Tổng tiền':[220,100],'Mã NCC':['n1','n2']}),
        'chi_tiet_nhap':pd.DataFrame({'Mã phiếu nhập':['p1','p2'],'STT':[1,1],'Mã hàng':['A','B'],
            'Số lượng':[2,10],'ĐVT':['hộp','gói'],'Đơn giá':[100,10],'Lô':['l1','l2']}),
        'ton_kho':pd.DataFrame({'Mã hàng':['A','B'],'Tồn cuối kỳ':[5,0],'ĐVT':['cái','gói']}),
        'lo_hang':pd.DataFrame({'Mã phiếu nhập':['p1','p2'],'Mã hàng':['A','B'],'Lô':['l1','l2'],
            'Hạn sử dụng':['2026-02-15','2026-02-20'],'Số lượng (ĐVT cơ bản)':[10,10]}),
        'sales_lot':pd.DataFrame({'Mã hóa đơn':['s1','s2'],'STT':[1,1],'Lô':['l1','l1'],
            'Số lượng (ĐVT cơ bản)':[7,500],'Số lượng trả (ĐVT cơ bản)':[2,0]})}
    return tables,views


def test_acronym_columns_and_quantity_abbreviations_remain_compatible():
    assert col_key('SLNhapQuyDoi')=='sl nhap quy doi'
    assert col_key('SLQuyDoi')=='sl quy doi'
    assert infer_and_convert(pd.Series(['1m','2m']),'SLg')[0].tolist()==[1,2]


def test_explicit_conversion_graph_and_conflicting_paths():
    _,v=fixture()
    v.report['unit_conversions']=[{'code':'A','unit':'thung','base_unit':'hộp','factor':4},
        {'code':'A','unit':'hop','base_unit':'cái','factor':5}]
    assert unit_factor(v,'A','thùng')==20
    v.report['unit_conversions'].append({'code':'A','unit':'thung','base_unit':'cái','factor':30})
    with pytest.raises(InsufficientEvidence):unit_factor(v,'A','thùng')


def test_requested_units_come_from_schema_including_nonstandard_industries():
    _,v=fixture();v.products.loc[0,'base_unit']='ml'
    v.report['unit_conversions']=[{'code':'A','unit':'lit','base_unit':'ml','factor':1000}]
    assert requested_factor('cuối ngày có bao nhieu lit',v,'A')==1000
    with pytest.raises(InsufficientEvidence):requested_factor('con may kg',v,'A')


def test_purchase_headers_preserve_document_total_and_cancel_whole_document():
    t,v=fixture();frames,_=purchase_views(t,v,README)
    assert frames['dm_purchase_headers']['amount'].tolist()==[220]  # Detail is 200.
    assert frames['dm_purchase_lines']['line_amount'].tolist()==[200]
    t['chi_tiet_nhap'].loc[0,'Mã phiếu nhập']='unknown'
    with pytest.raises(InsufficientEvidence):purchase_views(t,v,README)


def test_flat_purchase_line_amounts_are_grouped_once_not_header_repeated():
    t,v=fixture();t={n:f for n,f in t.items() if 'nhap' not in n}
    t['SoNhapHang']=pd.DataFrame({'Số phiếu':['p1','p1','p2'],'Product':['Industrial bolt','Tea','Tea'],
        'Ngày nhập':['2026-01-02']*3,'Nội dung':['Nhập đầu kỳ','Nhập đầu kỳ','Đã huỷ'],
        'SL nhập':[2,3,100],'ĐVT nhập':['hộp','gói','gói'],'Thành tiền':[200,30,1000]})
    frames,_=purchase_views(t,v,README)
    assert frames['dm_purchase_headers']['amount'].tolist()==[230]
    assert len(frames['dm_purchase_lines'])==2


def test_lot_cost_uses_remaining_stock_and_original_purchase_unit():
    t,v=fixture();frames,_=lot_views(t,v,README)
    lot=frames['dm_lots'].iloc[0]
    assert lot['qty_base']==5  # 10 received -7 sold +2 actually returned.
    assert lot['cost_base']==20  # 100 per box /5 per base unit.
    q={'question':'Tiền vốn các lô còn tồn có hạn dùng từ 31/01/2026 đến hết 02/03/2026 là bao nhiêu?',
       'as_of_date':'2026-01-31'}
    ans,_=propose(q,v,t,RULES,pd.DataFrame(),README)
    assert ans=={'type':'number','answer':100}
    t['sales_lot']=pd.concat([t['sales_lot'],t['sales_lot'].iloc[[0]]],ignore_index=True)
    with pytest.raises(InsufficientEvidence,match='grain'):lot_views(t,v,README)


def test_snapshot_cannot_answer_a_historical_date_and_missing_item_is_not_zero():
    t,v=fixture()
    assert str(snapshot_date(README).date())=='2026-01-31'
    q={'question':'Tồn kho Industrial bolt cuối ngày hôm nay là bao nhiêu cái?', 'as_of_date':'2026-01-30'}
    with pytest.raises(InsufficientEvidence,match='another date'):propose(q,v,t,RULES,pd.DataFrame(),README)
    q['as_of_date']='2026-01-31'
    ans,_=propose(q,v,t,RULES,pd.DataFrame(),README)
    assert ans=={'type':'number','answer':5}
    t['ton_kho']=t['ton_kho'].iloc[1:]
    with pytest.raises(InsufficientEvidence,match='absent'):propose(q,v,t,RULES,pd.DataFrame(),README)


def test_snapshot_duplicate_keys_and_ambiguous_ledger_chronology_are_rejected():
    t,v=fixture();t['ton_kho']=pd.concat([t['ton_kho'],t['ton_kho'].iloc[[0]]],ignore_index=True)
    with pytest.raises(InsufficientEvidence,match='duplicated'):inventory_views(t,v,README)


def test_inventory_value_uses_catalogue_cost_not_purchase_price():
    t,v=fixture()
    result,_=propose({'question':'Giá trị hàng tồn kho hôm nay là bao nhiêu?',
        'as_of_date':'2026-01-31'},v,t,RULES,pd.DataFrame(),README)
    assert result=={'type':'number','answer':125}  # 5 remaining *25 catalogue cost.


def test_out_of_stock_counts_purchased_goods_without_requiring_service_inventory():
    t,v=fixture()
    v.products=pd.concat([v.products,pd.DataFrame([{'code':'S','name':'Installation','base_unit':'lần','group':'service'}])],ignore_index=True)
    t['catalogue']=pd.concat([t['catalogue'],pd.DataFrame([{'Mã hàng':'S','Tên hàng':'Installation',
        'Loại hàng hóa':'Dịch vụ','Giá vốn':0}])],ignore_index=True)
    result,_=propose({'question':'Cuối ngày hôm nay có mấy mặt hàng đang hết hàng?',
        'as_of_date':'2026-01-31'},v,t,RULES,pd.DataFrame(),README)
    assert result=={'type':'number','answer':1}


def test_profit_uses_sold_unit_and_every_expense_category():
    rows=pd.DataFrame({'order id':['a'],'order date':['2026-01-01'],'status':['completed'],
        'product name':['Machine part'],'qty':[2],'qty base':[10],'unit':['hộp'],
        'line amount':[300],'cost unit':[100]})
    tables={'sales':rows,'expenses':pd.DataFrame({'date':['2026-01-01','2026-01-02'],
        'amount':[25,50],'kind':['rent','equipment replacement']})}
    v=build_views(tables,{})
    q={'question':'Xem giúp trừ hết chi phí rồi thì tháng 1/2026 còn lãi ròng bao nhiêu?',
       'as_of_date':'2026-02-01'}
    result,_=propose(q,v,tables,RULES,pd.DataFrame(),'')
    assert result=={'type':'number','answer':25}
    del tables['expenses']
    with pytest.raises(InsufficientEvidence,match='Expense'):propose(q,v,tables,RULES,pd.DataFrame(),'')


def test_informal_top_gross_profit_is_an_entity_answer_not_a_total():
    rows=pd.DataFrame({'order id':['a','b'],'order date':['2026-02-01']*2,'status':['completed']*2,
        'product name':['Alpha','Beta'],'qty':[1,1],'line amount':[300,250],'cost unit':[100,200]})
    tables={'sales':rows};views=build_views(tables,{})
    for wording in ('2/2026 hàng mô lãi gộp nhiều nhất rứa?',
                    'th2/2026 sp nao lãi gộp cao nhut z ta'):
        answer,evidence=propose({'question':wording,'as_of_date':'2026-03-01'},
                                views,tables,RULES,pd.DataFrame(),'')
        assert answer=={'type':'string','answer':'Alpha'}
        assert evidence['metric']=='top_gross_profit'


def test_informal_expiring_lot_count_does_not_fall_through_to_product_list():
    tables,views=fixture()
    answer,evidence=propose({'question':'hiện còn bn lô chưa bán hết mà hạn dùng rơi vô 120 ngày tới',
        'as_of_date':'2026-01-31'},views,tables,RULES,pd.DataFrame(),README)
    assert answer=={'type':'number','answer':1}
    assert evidence['metric']=='expiring_lot_count'


def test_canonical_unit_table_targets_product_base_not_its_own_unit_column():
    t={'sales':pd.DataFrame({'order id':['a'],'order date':['2026-01-01'],'status':['completed'],
        'product code':['A'],'qty':[1],'unit':['hộp'],'line amount':[100]}),
        'catalogue':pd.DataFrame({'product code':['A'],'product name':['Widget'],'base unit':['cái']}),
        'units':pd.DataFrame({'product code':['A'],'Đơn vị':['hộp'],'Bằng':[5]})}
    v=build_views(t,{})
    assert v.report['unit_conversions']==[{'code':'A','unit':'hop','factor':5.,'base_unit':'cái'}]
    assert v.lines['qty_base'].tolist()==[5.]
    del t['units']
    missing=build_views(t,{})
    assert not missing.valid('qty')
    assert missing.lines['qty_base'].isna().all()  # Never invent factor 1.


def test_multilevel_units_are_resolved_before_sales_aggregation():
    t={'sales':pd.DataFrame({'order id':['a'],'order date':['2026-01-01'],'status':['completed'],
        'product code':['A'],'qty':[2],'unit':['thùng'],'line amount':[100]}),
        'catalogue':pd.DataFrame({'product code':['A'],'product name':['Widget'],'base unit':['cái']}),
        'units':pd.DataFrame({'product code':['A','A'],'large unit':['thùng','hộp'],
            'base unit':['hộp','cái'],'factor':[4,5]})}
    v=build_views(t,{})
    assert v.lines['qty_base'].tolist()==[40.]
    assert v.lines['base_unit'].tolist()==['cái']


def test_trend_checks_every_adjacent_month_and_deduplicates_explanatory_months():
    from datamate.sales_composition import propose as composed
    rows=pd.DataFrame({'order id':['a','b','c'],'order date':['2026-01-01','2026-02-01','2026-03-01'],
        'status':['completed']*3,'product name':['Tea']*3,'qty':[1]*3,'line amount':[10,30,20]})
    tables={'sales':rows};v=build_views(tables,{})
    q={'question':'Xu hướng doanh thu 3 tháng 1/2026, 2/2026, 3/2026: có phải tháng 2/2026 cao hơn tháng 1/2026 và tháng 3/2026 cao hơn tháng 2/2026?',
        'as_of_date':'2026-04-01'}
    result,evidence=composed(q,v,tables,RULES,pd.DataFrame(),'')
    assert result=={'type':'boolean','answer':False}
    assert len(evidence['intent']['periods'])==3


@pytest.mark.parametrize('month,year,asof',[(3,2025,'2026-08-01'),(1,2026,'2026-06-10')])
def test_leading_previous_month_clause_is_anchored_to_explicit_month(month,year,asof):
    from datamate.sop import parse_time_expr
    from datamate.intent_guard import intent_errors
    question=f'So với tháng trước đó, doanh thu tháng {month}/{year} tăng hay giảm mấy phần trăm?'
    intent=parse_intent_rules(question,asof,sales_views(),pd.DataFrame())
    start=pd.Timestamp(year=year,month=month,day=1);previous=start-pd.Timedelta(days=1)
    assert intent.period['start']==str(start.date())
    assert intent.compare_to['start']==str(previous.replace(day=1).date())
    hints=parse_time_expr(question,asof)['periods']
    assert hints[0]['end']==str(previous.date())
    bad=Intent.from_dict({**intent.to_dict(),'period':{'start':'2026-05-01','end':'2026-05-31'}})
    assert any('anchor' in err for err in intent_errors(bad,question,asof))


def test_comparison_guards_reject_reversed_year_and_malformed_mtd_periods():
    from datamate.intent_guard import intent_errors
    reversed_intent=Intent('revenue',{'start':'2025-04-01','end':'2025-04-30'},
        compare_to={'start':'2026-04-01','end':'2026-04-30'},operation='growth',output_type='percent')
    q='So với T4/2025 thì T4/2026 doanh thu tăng trưởng bao nhiêu %?'
    assert any('direction' in x for x in intent_errors(reversed_intent,q,'2026-05-01'))
    wrong_year=Intent('revenue',{'start':'2026-02-01','end':'2026-02-28'},
        compare_to={'start':'2026-01-01','end':'2026-01-31'},operation='growth',output_type='percent')
    q='Doanh thu tháng 2/2026 so với cùng kỳ năm rồi thay đổi bao nhiêu %?'
    assert any('aligned by year' in x for x in intent_errors(wrong_year,q,'2026-03-01'))
    wrong_mtd=Intent('revenue',{'start':'2025-08-14','end':'2025-08-14'},
        compare_to={'start':'2025-08-13','end':'2025-08-13'},operation='growth',output_type='percent')
    q='Doanh thu từ đầu tháng đến hết hôm nay so với cùng kỳ tháng trước chênh bao nhiêu phần trăm?'
    assert any('prior-month days' in x for x in intent_errors(wrong_mtd,q,'2025-08-14'))


def test_composed_sales_repairs_only_explicit_comparison_alignment():
    from datamate.sales_composition import _align_comparison_periods
    from datamate.sop import parse_time_expr
    cases=[
        ('So với T4/2025 thì T4/2026 doanh thu tăng trưởng bao nhiêu %?','2026-05-01',
         {'start':'2026-04-01','end':'2026-04-30'},{'start':'2025-04-01','end':'2025-04-30'}),
        ('Doanh thu tháng 2/2026 so với cùng kỳ năm rồi thay đổi bao nhiêu %?','2026-03-01',
         {'start':'2026-02-01','end':'2026-02-28'},{'start':'2025-02-01','end':'2025-02-28'}),
        ('Doanh thu tháng 5/2026 so với tháng 5 năm ngoái thay đổi bao nhiêu %?','2026-06-01',
         {'start':'2026-05-01','end':'2026-05-31'},{'start':'2025-05-01','end':'2025-05-31'}),
        ('Doanh thu từ đầu tháng đến hết hôm nay so với cùng kỳ tháng trước thay đổi bao nhiêu %?',
         '2025-08-14',{'start':'2025-08-01','end':'2025-08-14'},
         {'start':'2025-07-01','end':'2025-07-14'}),
    ]
    malformed=Intent('revenue',{'start':'2025-08-14','end':'2025-08-14'},
        compare_to={'start':'2025-08-13','end':'2025-08-13'},operation='growth',output_type='percent')
    for question,asof,current,previous in cases:
        hints=parse_time_expr(question,asof)['periods']
        fixed=_align_comparison_periods(malformed,question,hints,asof)
        assert fixed.period==current and fixed.compare_to==previous


def test_purchase_wording_is_not_released_as_quantity_sold():
    from datamate.intent_guard import intent_errors
    intent=Intent('qty_sold',{'start':'2025-06-01','end':'2025-06-30'},
        filters={'product':'A'},unit='vien')
    errors=intent_errors(intent,'Tháng 6/2025 nhập về bao nhiêu viên Widget?','2025-07-01')
    assert any('Purchase/import' in x for x in errors)
    errors=intent_errors(intent,'Widget nhập zìa trừ số bán ra còn bao nhiêu?','2025-07-01')
    assert any('Purchase/import' in x for x in errors)


def test_monthly_always_higher_wording_is_a_boolean_trend():
    questions=[
        'Từ th5/2025 đến th7/2025 dthu tháng sau có luôn hơn tháng trước hông?',
        'Từ th 1/25 tới th 3/25, dthu tháng sau đều cao hơn tháng trước hả?',
    ]
    for question in questions:
        intent=parse_intent_rules(question,'2026-01-01',sales_views(),pd.DataFrame())
        assert intent.operation=='trend'
        assert intent.output_type=='boolean'
        assert len(intent.periods)==3


def test_price_effect_uses_sku_across_line_spelling_variants():
    from datamate.extended_metrics import propose as extended
    rows=pd.DataFrame({'order id':['a','b','c','d'],'order date':['2026-01-01','2026-01-04','2026-01-05','2026-01-06'],
        'status':['completed']*4,'product code':['A']*4,'product name':['Widget','WIDGET alias','Widget','WIDGET alias'],
        'qty':[1,3,1,7],'qty base':[1,3,1,7],'unit price':[10,10,12,12],'line amount':[10,30,12,84]} )
    tables={'sales':rows,'catalogue':pd.DataFrame({'product code':['A'],'product name':['Widget'],'base unit':['cái']})}
    v=build_views(tables,{})
    # Both windows must be covered by observed rows for this narrow contract.
    q={'question':'Ngày 05/01/2026 Widget tăng giá. Trong 2 ngày kể từ ngày đó so với 2 ngày trước đó thay đổi bao nhiêu phần trăm?',
       'as_of_date':'2026-02-01'}
    result,evidence=extended(q,v,tables,RULES,pd.DataFrame())
    assert result=={'type':'percent','answer':166.67}
    assert evidence['before_qty']==3 and evidence['after_qty']==8


def test_prescription_complement_keeps_goods_without_a_drug_catalogue_match():
    from datamate.sales_composition import propose as composed
    t={'sales':pd.DataFrame({'order id':['a','b','c'],'order date':['2026-01-01']*3,
        'status':['completed']*3,'product code':['A','B','C'],'qty':[1]*3,'line amount':[10,20,30]}),
        'catalogue':pd.DataFrame({'product code':['A','B','C'],'product name':['Rx','OTC','Mask'],
            'base unit':['cái']*3}),
        'drug':pd.DataFrame({'product code':['A','B'],'prescription':[True,False]})}
    v=build_views(t,{})
    q={'question':'Trừ thuốc kê đơn ra, tháng 1/2026 các mặt hàng còn lại bán được bao nhiêu tiền?',
        'as_of_date':'2026-02-01'}
    result,_=composed(q,v,t,RULES,pd.DataFrame(),'')
    assert result=={'type':'number','answer':50}


def test_plain_order_count_requires_a_complete_whole_shop_question():
    from datamate.sales_composition import propose as composed
    v=sales_views();q={'question':'hnay bán được mấy đơn hàng?','as_of_date':'2026-01-01'}
    result,_=composed(q,v,{},RULES,pd.DataFrame(),'')
    assert result=={'type':'number','answer':3}
    q['question']='hnay khách Lan bán được mấy đơn hàng?'
    assert composed(q,v,{},RULES,pd.DataFrame(), '') is None


def test_unsold_products_accepts_negative_after_verb_and_an_explicit_range():
    from datamate.extended_metrics import propose as extended
    t={'sales':pd.DataFrame({'order id':['a','b'],'order date':['2026-01-01','2026-01-05'],
        'status':['completed']*2,'product code':['A','B'],'product name':['Tea','Bolt'],
        'qty':[1,1],'line amount':[10,20]})}
    v=build_views(t,{})
    q={'question':'Giai đoạn từ 03/01/2026 đến heets 06/01/2026 có mấy mặt hàng ees, bán ko dc món nào?',
        'as_of_date':'2026-01-06'}
    result,_=extended(q,v,t,RULES,pd.DataFrame())
    assert result=={'type':'number','answer':1}


def sales_views():
    # Two morning orders, one afternoon order; cancelled/returned orders are
    # excluded from sales but remain in the cancellation-rate denominator.
    rows=pd.DataFrame({'order id':['a','b','c','d','e'],'order date':['2026-01-01']*5,
        'Thời gian tạo':pd.to_datetime(['2026-01-01 06:00','2026-01-01 13:59','2026-01-01 14:00','2026-01-01 21:59','2026-01-01 22:00']),
        'status':['completed','completed','completed','cancelled','returned'],
        'product name':['Tea']*5,'qty':[1]*5,'line amount':[10,20,90,100,500]})
    return build_views({'sales':rows},{})


@pytest.mark.parametrize('first,second,expected',[('sáng','chiều',100.),('chiều','sáng',-50.)])
def test_shift_comparison_respects_both_directions(first,second,expected):
    v=sales_views()
    q=f'Tháng 1/2026 số đơn ca {first} so với ca {second} thay đổi bao nhiêu phần trăm?'
    intent=parse_intent_rules(q,'2026-02-01',v,pd.DataFrame())
    assert intent.compare_filters and intent.filters['shift']!=intent.compare_filters['shift']
    assert run(intent,v,Periods('2026-02-01'),RULES)=={'type':'percent','answer':expected}


def test_cancel_rate_includes_returns_and_valid_sale_count_does_not():
    v=sales_views()
    assert run(Intent('cancel_rate',{'start':'2026-01-01','end':'2026-01-31'},output_type='percent'),v,Periods('2026-02-01'),RULES)=={'type':'percent','answer':20.}
    assert run(Intent('order_count',{'start':'2026-01-01','end':'2026-01-31'}),v,Periods('2026-02-01'),RULES)=={'type':'number','answer':3}

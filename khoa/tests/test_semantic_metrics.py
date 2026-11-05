"""Synthetic semantic/metric regressions, independent of train answers."""
from pathlib import Path
import sys
import unittest
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.semantic import build_views
from datamate.metrics import Intent,run,NotApplicable
from datamate.intent_rules import parse_intent_rules
from datamate.helpers import Periods
from datamate.rule_variants import KNOWN

RULES='\n'.join('| '+k+' | '+v+' |' for k,v in KNOWN['train'].items())


def fixture():
    orders=pd.DataFrame({'order_id':['A','B','C','D'],'order date':pd.to_datetime(['2026-01-02','2026-01-03','2026-01-04','2026-01-05']),
                         'status':['completed','cancelled','returned','shipping'],'customer name':['Lan','Lan','An','An']})
    lines=pd.DataFrame({'order_id':['A','A','B','C','D'],'product name':['Tea','Coffee','Tea','Tea','Coffee'],
                        'qty':[1,2,1,1,3],'line amount':[10,40,900,800,60],'unit':['cup']*5})
    return build_views({'orders':orders,'sales lines':lines},{})


class SemanticTests(unittest.TestCase):
    def test_quantity_units_do_not_use_money_abbreviations(self):
        from datamate.cleaning import infer_and_convert,parse_quantity,parse_number
        values,kind=infer_and_convert(pd.Series(['1 m','2m','3,5 m','4m']),'So luong hang')
        self.assertEqual(kind,'number')
        self.assertEqual(values.tolist(),[1,2,3.5,4])
        self.assertEqual(parse_number('1m'),1000000)
        self.assertEqual(parse_quantity('1vi'),1)
        self.assertEqual(parse_quantity('1bao25kg'),1)
        self.assertEqual(parse_quantity('2m2'),2)
        self.assertEqual(parse_quantity('(1m)'),-1)
        self.assertEqual(infer_and_convert(pd.Series(['1m','2m']),'SLg')[0].tolist(),[1,2])
        money,kind=infer_and_convert(pd.Series(['1m','2m']),'Thanh tien')
        self.assertEqual(money.tolist(),[1000000,2000000])

    def test_customer_code_is_identity_even_when_name_is_absent(self):
        sales=pd.DataFrame({'order_id':['A','B','C'],'order date':pd.to_datetime(['2026-01-02']*3),
                            'status':['completed']*3,'customer id':['C2','C1',''],
                            'product name':['Tea']*3,'qty':[1,1,1],'line amount':[30,50,100]})
        v=build_views({'sales':sales},{})
        intent=Intent('top_customers',{'start':'2026-01-01','end':'2026-01-31'},output_type='string',rank_by='revenue')
        self.assertEqual(run(intent,v,Periods('2026-01-31'),RULES)['answer'],'C1')

    def test_header_lines_revenue_count_cancel_and_rounding(self):
        v=fixture()
        self.assertTrue(v.valid('orders'),v.report)
        self.assertTrue(v.valid('lines'),v.report)
        P=Periods('2026-01-31')
        period={'start':'2026-01-01','end':'2026-01-31'}
        for metric,value in [('revenue',110),('order_count',2),('cancel_count',1),('cancel_rate',25),('avg_order',55)]:
            i=Intent(metric,period,output_type='percent' if metric=='cancel_rate' else 'number')
            self.assertEqual(run(i,v,P,RULES)['answer'],value,metric)

    def test_blank_continuations_are_filled_without_crossing_sheet(self):
        df=pd.DataFrame({'order_id':['A',None,'B',None],'order date':pd.to_datetime(['2026-01-02',None,'2026-01-03',None]),
                         'status':['completed',None,'cancelled',None],'product name':['Tea','Coffee','Tea','Coffee'],
                         'qty':[1,2,1,2],'line amount':[10,40,10,40],'_sheet':['one']*4})
        v=build_views({'sales':df},{})
        self.assertEqual(len(v.orders),2)
        self.assertEqual(v.lines.groupby('order_id')['line_amount'].sum().to_dict(),{'A':50,'B':50})
        i=Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'})
        self.assertEqual(run(i,v,Periods('2026-01-31'),RULES)['answer'],50)

    def test_unknown_status_and_bad_join_disable_views(self):
        v=fixture()
        tables={'orders':pd.DataFrame({'order_id':['A'],'order date':pd.to_datetime(['2026-01-01']),'status':['unrecognized code']}),
                'lines':pd.DataFrame({'order_id':['NOPE'],'qty':[1],'line amount':[10]})}
        bad=build_views(tables,{})
        self.assertFalse(bad.valid('orders'))
        self.assertFalse(bad.valid('lines'))
        self.assertEqual(bad.report['roles']['lines']['join_rate'],0)
        v.report['roles']['qty']['ok']=False
        intent=Intent('qty_sold',{'start':'2026-01-01','end':'2026-01-31'})
        self.assertIsInstance(run(intent,v,Periods('2026-01-31'),RULES),NotApplicable)

    def test_missing_ids_are_not_fabricated_as_order_counts(self):
        sales=pd.DataFrame({'order date':pd.to_datetime(['2026-01-02']*2),'status':['completed']*2,
                            'product name':['Tea']*2,'qty':[1,1],'line amount':[10,10]})
        v=build_views({'sales':sales},{})
        period={'start':'2026-01-01','end':'2026-01-31'}
        self.assertEqual(run(Intent('revenue',period),v,Periods('2026-01-31'),RULES)['answer'],20)
        self.assertIsInstance(run(Intent('order_count',period),v,Periods('2026-01-31'),RULES),NotApplicable)

    def test_whole_order_returns_from_negative_line(self):
        sales=pd.DataFrame({'order_id':['A','A','B'],'order date':pd.to_datetime(['2026-01-02']*3),
                            'status':['completed']*3,'product name':['Tea']*3,
                            'qty':[2,-1,1],'line amount':[20,-10,10]})
        v=build_views({'sales':sales},{})
        self.assertEqual(v.orders.set_index('order_id').loc['A','status_kind'],'tra')
        result=run(Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'}),v,Periods('2026-01-31'),RULES)
        self.assertEqual(result['answer'],10)

    def test_header_goods_total_audit_and_numeric_order_ids(self):
        tables={'orders':pd.DataFrame({'order_id':pd.Series([1,2],dtype='Int64'),
                                      'order date':pd.to_datetime(['2026-01-02']*2),'status':['completed']*2,
                                      'goods total':[100,200]}),
                'lines':pd.DataFrame({'order_id':[1,2],'qty':[1,1],'line amount':[99,50]})}
        v=build_views(tables,{})
        self.assertFalse(v.valid('lines'))
        self.assertEqual(v.report['roles']['lines']['header_sum_rate'],.5)


class MetricAndIntentTests(unittest.TestCase):
    def test_explicit_tet_this_year_uses_calendar_even_before_tet(self):
        calendar=pd.DataFrame({'date':['2025-01-22','2025-02-07','2026-02-10','2026-02-26'],
                               'lunar_year':[2024,2025,2025,2026],'lunar_month':[12,1,12,1],'lunar_day':[23,10,23,10]})
        intent=parse_intent_rules('Doanh thu Tet nam nay tang hay giam bao nhieu % so voi nam truoc',
                                  '2026-01-05',fixture(),calendar)
        self.assertEqual(intent.period,{'start':'2026-02-10','end':'2026-02-26'})
        self.assertEqual(intent.compare_to,{'start':'2025-01-22','end':'2025-02-07'})

    def test_month_comparison_uses_requested_month_not_asof(self):
        i=parse_intent_rules('Doanh thu tháng 5/2025 tăng hay giảm bao nhiêu phần trăm so với tháng trước?',
                             '2026-09-15',fixture())
        self.assertEqual(i.compare_to,{'start':'2025-04-01','end':'2025-04-30'})
        self.assertEqual(i.metric,'revenue')

    def test_current_month_and_ytd_do_not_shrink_to_today(self):
        for q,start in [('Doanh thu từ đầu tháng này đến hết hôm nay','2026-01-01'),
                        ('Doanh thu từ đầu năm đến hết hôm nay','2026-01-01')]:
            i=parse_intent_rules(q,'2026-01-20',fixture())
            self.assertEqual(i.period,{'start':start,'end':'2026-01-20'})

    def test_quarter_shorthand_previous_week_and_no_plan(self):
        for q,start,end in [('Số đơn quý 2/2026','2026-04-01','2026-06-30'),
                            ('dthu tuần rồi','2026-01-12','2026-01-18'),
                            ('dthu Th 1/26','2026-01-01','2026-01-31')]:
            i=parse_intent_rules(q,'2026-01-20',fixture())
            self.assertEqual(i.period,{'start':start,'end':end})

    def test_unknown_runtime_rule_falls_back_but_unrelated_change_does_not(self):
        v=fixture();i=Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'})
        changed=RULES.replace(KNOWN['train']['Doanh thu một đơn'],'Use customer payments instead.')
        self.assertIsInstance(run(i,v,Periods('2026-01-31'),changed),NotApplicable)
        self.assertNotIsInstance(run(i,v,Periods('2026-01-31'),RULES+'\nUnrelated instruction.'),NotApplicable)

    def test_unmapped_role_falls_back_but_outside_coverage_is_unanswerable(self):
        v=fixture();p={'start':'2026-01-01','end':'2026-01-31'}
        self.assertIsInstance(run(Intent('revenue',p,filters={'staff':'S1'}),v,Periods('2026-01-31'),RULES),NotApplicable)
        self.assertEqual(run(Intent('revenue',{'start':'2020-01-01','end':'2020-01-31'}),v,Periods('2026-01-31'),RULES)['type'],'unanswerable')

    def test_ranking_tie_uses_code_and_list_stays_list(self):
        v=fixture()
        p={'start':'2026-01-01','end':'2026-01-31'}
        result=run(Intent('top_products',p,k=2,output_type='list'),v,Periods('2026-01-31'),RULES)
        self.assertEqual(result['answer'],['Coffee','Tea'])
        result=run(Intent('top_products',p,k=1,output_type='list'),v,Periods('2026-01-31'),RULES)
        self.assertEqual(result['answer'],['Coffee'])

    def test_percent_in_product_name_is_not_percent_output(self):
        v=fixture();v.products.loc[0,'name']='Solution 0,1%'
        i=parse_intent_rules('Tháng 1/2026 bán Solution 0,1% bao nhiêu chai','2026-01-31',v)
        self.assertEqual(i.output_type,'number')

    def test_two_hundred_orders_threshold_is_not_ranking_k(self):
        i=parse_intent_rules('Tháng 1/2026 có bao nhiêu mặt hàng xuất hiện trong ít nhất 202 đơn?',
                             '2026-01-31',fixture())
        self.assertEqual(i.metric,'products_over')
        self.assertEqual(i.threshold,202)
        self.assertEqual(i.output_type,'number')


def staff_fixture():
    orders=pd.DataFrame({'ma hoa don':['A','B','C'],'ngay ban':pd.to_datetime(['2026-01-02','2026-01-03','2026-01-04']),
                         'trang thai':['completed']*3,'ma nhan vien':['NV1','NV2','NV1'],'nguon don':['store','zalo_oa','phone'],
                         'ma khach':['K1','K2','K1']})
    lines=pd.DataFrame({'ma hoa don':['A','B','C'],'ten hang':['Tea','Tea','Coffee'],'so luong':[1,1,1],'thanh tien':[10,20,40]})
    staff=pd.DataFrame({'ma nhan vien':['NV1','NV2'],'ho ten':['Bùi Dũng Lan','Trần Văn Bình']})
    customers=pd.DataFrame({'ma khach':['K1','K2'],'ten khach':['An','Bo'],'loai hinh khach':['Cá nhân']*2,'hang':['thân thiết','sỉ']})
    return build_views({'don hang':orders,'chi tiet':lines,'nhan vien':staff,'khach hang':customers},{})


class GeneralRuleTests(unittest.TestCase):
    """Language/schema rules that must hold for unseen businesses too."""
    def test_staff_name_resolves_to_code_and_unknown_staff_falls_back(self):
        v=staff_fixture()
        self.assertEqual(v.staff_names.get('NV1'),'Bùi Dũng Lan')
        i=parse_intent_rules('nhan vien Bui Dung Lan thang 1/2026 ban duoc bao nhieu tien','2026-03-01',v)
        self.assertEqual(i.filters.get('staff'),'NV1')
        self.assertEqual(run(i,v,Periods('2026-03-01'),RULES)['answer'],50)
        self.assertIsNone(parse_intent_rules('nhan vien Ngo Thi Hoa thang 1/2026 ban duoc bao nhieu tien','2026-03-01',v))

    def test_channel_store_is_counter_and_customer_tier_is_group(self):
        v=staff_fixture()
        P=Periods('2026-03-01')
        i=parse_intent_rules('doanh thu cac don ban tai quay thang 1/2026','2026-03-01',v)
        self.assertEqual(run(i,v,P,RULES)['answer'],10)
        i=parse_intent_rules('thang 1/2026 dthu tu khach nhom than thiet dc bao nhieu','2026-03-01',v)
        self.assertEqual(run(i,v,P,RULES)['answer'],50)

    def test_month_range_expands_and_yes_no_trend(self):
        i=parse_intent_rules('Từ tháng 9/2025 đến tháng 11/2025, doanh thu mỗi tháng là bao nhiêu?','2026-03-01')
        self.assertEqual([p['start'] for p in i.periods],['2025-09-01','2025-10-01','2025-11-01'])
        i=parse_intent_rules('Xu hướng doanh thu 3 tháng 9/2025 → 10/2025 → 11/2025: có phải tháng 10/2025 cao hơn tháng 9/2025 và tháng 11/2025 cao hơn tháng 10/2025?','2026-03-01')
        self.assertEqual((i.operation,i.output_type,len(i.periods)),('trend','boolean',3))
        self.assertIsNone(parse_intent_rules('có phải doanh thu tháng 10/2025 giảm so với tháng 9/2025 không','2026-03-01'))

    def test_tet_last_year_and_negated_prescription(self):
        calendar=pd.DataFrame({'date':['2025-01-22','2025-02-07','2026-02-10','2026-02-26'],
                               'lunar_year':[2024,2025,2025,2026],'lunar_month':[12,1,12,1],'lunar_day':[23,10,23,10]})
        i=parse_intent_rules('check giumf dthu tết năm nay so vs tết năm trc thay đổi mấy phần trăm','2026-08-05',None,calendar)
        self.assertEqual((i.operation,i.unit),('growth',None))
        self.assertEqual(i.compare_to,{'start':'2025-01-22','end':'2025-02-07'})
        for text in ('dthu hàng hok kê đơn tháng 5/2026','dthu hang k ke don thang 5/2026','doanh thu hàng không kê đơn tháng 5/2026'):
            self.assertEqual(parse_intent_rules(text,'2026-08-05').filters.get('prescription'),'no',text)

    def test_out_of_scope_topics_fall_back_to_code(self):
        for text in ('Đến hết ngày 09/07/2026, số tiền khách còn thiếu là bao nhiêu?',
                     'Tồn cuối hôm nay của Bánh croissant là mấy hộp?',
                     'tháng 4/2026 nhaapj hàng hết bnhiu tieenf',
                     'Tháng 1/2025 cửa hàng nhập nhiều tiền hàng nhất từ nhà cung cấp nào?',
                     'Xem giúp tháng 4/2026 khách ở đường Nguyễn Văn Linh mua tổng cộng bao nhiêu tiền?'):
            self.assertIsNone(parse_intent_rules(text,'2026-08-05'),text)


if __name__=='__main__':
    unittest.main()

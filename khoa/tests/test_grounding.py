"""Runtime grounding and schema perturbations using invented inputs, no dataset labels."""
from dataclasses import replace
from pathlib import Path
import random
import sys
import unittest
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.grounding import ground_intent
from datamate.metrics import Intent,run
from datamate.semantic import Views,build_views
from datamate.helpers import Periods
from datamate.sop import parse_time_expr
from datamate.rule_variants import KNOWN

PERIOD={'start':'2039-01-01','end':'2039-01-31'}
RULES='\n'.join('| '+k+' | '+v+' |' for k,v in KNOWN['train'].items())


def views():
    v=Views()
    v.orders=pd.DataFrame({'staff':['E_71','E_82'],'customer_code':['C_9','C_8'],'customer_name':['Alpha','Beta']})
    v.staff_names={'E_71':'Nguyen Ha Linh','E_82':'Tran Mai Minh','E_99':'Unused Person'}
    v.products=pd.DataFrame({'code':['P_31'],'name':['Arbitrary Item'],'aliases':[['Item Alias']]})
    v.customers=pd.DataFrame({'code':['C_9','C_8'],'name':['Alpha','Beta']})
    return v


class GroundingTests(unittest.TestCase):
    def ground(self,i,v=None,q='Doanh thu',calendar=None,asof='2039-06-11'):
        return ground_intent(i,v or views(),q,asof,calendar)

    def test_unique_staff_name_and_code_resolve_identically_without_mutation(self):
        v=views();i=Intent('revenue',PERIOD,filters={'staff':'nguyen ha linh'})
        a=self.ground(i,v);b=self.ground(replace(i,filters={'staff':'E_71'}),v)
        self.assertEqual(a.filters,b.filters)
        self.assertEqual(a.filters,{'staff':'E_71'})
        self.assertEqual(i.filters,{'staff':'nguyen ha linh'})
        cache=v._grounding_indices
        self.ground(i,v)
        self.assertIs(v._grounding_indices,cache)

    def test_shift_api_values_are_canonical_and_unknown_shifts_are_rejected(self):
        from datamate.contracts import FILTER_SCHEMA
        self.assertEqual(FILTER_SCHEMA['properties']['shift']['enum'],['morning','afternoon'])
        for value,expected in [('ca_sang','morning'),('sang','morning'),('ca chieu','afternoon'),('afternoon','afternoon')]:
            result=self.ground(Intent('revenue',PERIOD,filters={'shift':value}))
            self.assertEqual(result.filters['shift'],expected)
        with self.assertRaises(ValueError):
            self.ground(Intent('revenue',PERIOD,filters={'shift':'unmapped shift'}))

    def test_unknown_and_ambiguous_entities_are_rejected_not_silently_zero(self):
        for field in ['staff','product','customer']:
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.ground(Intent('revenue',PERIOD,filters={field:'Not In This Business'}))
        v=views();v.staff_names['E_82']='Nguyen Ha Linh'
        with self.assertRaises(ValueError):
            self.ground(Intent('revenue',PERIOD,filters={'staff':'Nguyen Ha Linh'}),v)

    def test_unused_known_staff_is_not_confused_with_unknown_name(self):
        result=self.ground(Intent('revenue',PERIOD,filters={'staff':'Unused Person'}))
        self.assertEqual(result.filters['staff'],'E_99')

    def test_product_alias_customer_and_split_use_runtime_codes(self):
        i=Intent('revenue',PERIOD,filters={'product':'Item Alias','customer':'Alpha'},splits=[{'staff':'Tran Mai Minh'}])
        result=self.ground(i)
        self.assertEqual(result.filters,{'product':'P_31','customer':'C_9'})
        self.assertEqual(result.splits,[{'staff':'E_82'}])

    def test_calendar_comparison_is_looked_up_each_year_not_shifted(self):
        for offset in (0,7):
            year=2039+offset
            calendar=pd.DataFrame({'date':[str((pd.Timestamp(x)+pd.DateOffset(years=offset)).date()) for x in ['2038-01-18','2038-02-04','2039-02-03','2039-02-20']],
                                   'lunar_year':[2037+offset,2038+offset,2038+offset,2039+offset],
                                   'lunar_month':[12,1,12,1],'lunar_day':[23,10,23,10]})
            current={'start':f'{year}-02-03','end':f'{year}-02-20'}
            previous={'start':f'{year-1}-01-18','end':f'{year-1}-02-04'}
            q='Doanh thu Tet nam nay so voi Tet nam trc'
            i=Intent('revenue',current,compare_to=previous,operation='growth',output_type='percent')
            self.assertEqual(self.ground(i,q=q,calendar=calendar,asof=f'{year}-06-11').compare_to,previous)
            with self.assertRaises(ValueError):
                self.ground(replace(i,compare_to={'start':f'{year-1}-02-03','end':f'{year-1}-02-20'}),q=q,calendar=calendar,asof=f'{year}-06-11')
            hints=parse_time_expr(q,f'{year}-06-11',calendar)['periods']
            self.assertEqual(hints[1]['start'],previous['start'])
            with self.assertRaises(ValueError):
                self.ground(i,q=q,asof=f'{year}-06-11')

    def test_reordering_and_runtime_identity_renaming_preserve_totals(self):
        for seed in range(8):
            rng=random.Random(seed);staff='EMP_'+str(rng.randrange(1000,9999));product='SKU_'+str(rng.randrange(1000,9999))
            sales=pd.DataFrame({'order_id':['D1','D1','D2'],'order date':pd.to_datetime(['2039-01-02']*3),
                 'status':['completed']*3,'staff':[staff]*3,'product code':[product]*3,
                 'product name':['Novel '+str(seed)]*3,'qty':[1,2,3],'line amount':[11,22,33]})
            cols=list(sales.columns);rng.shuffle(cols)
            v=build_views({'Different Export '+str(seed):sales[cols].sample(frac=1,random_state=seed)}, {})
            v.staff_names={staff:'New Person '+str(seed)}
            i=Intent('revenue',PERIOD,filters={'staff':'New Person '+str(seed),'product':'Novel '+str(seed)})
            grounded=self.ground(i,v)
            self.assertEqual(run(grounded,v,Periods('2039-01-31'),RULES)['answer'],66)
            count=self.ground(Intent('order_count',PERIOD,filters=i.filters),v)
            self.assertEqual(run(count,v,Periods('2039-01-31'),RULES)['answer'],2)

    def test_unrecognized_schema_has_no_audited_sales_path(self):
        v=build_views({'Unknown Layout':pd.DataFrame({'opaque_a':['k'],'opaque_b':[37]})},{})
        self.assertFalse(v.valid('orders') and v.valid('lines'))

"""Independent synthetic regressions for semantic scope, dates and reviewed repair.

No public questions/answers or business routing identifiers are used by these tests.
"""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import pandas as pd
import requests
import random

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.contracts import SCHEMAS, validate_review
from datamate.grounding import ground_intent
from datamate.helpers import Periods
from datamate.intent_guard import intent_errors
from datamate.intent_rules import parse_intent_rules, supported_question
from datamate.llm import LocalLLM
from datamate.metrics import Intent, NotApplicable, run
from datamate.profiler import Profiler
from datamate.rule_variants import KNOWN
from datamate.sandbox import _run_child
from datamate.semantic import build_views
from datamate.sop import parse_time_expr
from datamate.verified_tools import static_tool_errors
from datamate.code_normalization import normalize_date_literals

RULES='\n'.join('| '+k+' | '+v+' |' for k,v in KNOWN['train'].items())


class PeriodContractTests(unittest.TestCase):
    def test_shared_year_and_month_order_across_independent_variants(self):
        for year in (2024,2028,2032):
            for months in ((2,6,8),(12,3,1),(9,4,7)):
                a,b,c=months
                variants=[f'Doanh thu tháng {a}, tháng {b}, tháng {c} năm {year} lần lượt',
                          f'Doanh thu th{a}, th{b}, th{c}/{year} lần lượt',
                          f'Doanh thu tháng {a}/{year}, {b}/{year} và {c}/{year} từng tháng']
                expected=[{'start':str(Periods('2034-10-10').month(m,year).start.date()),
                           'end':str(Periods('2034-10-10').month(m,year).end.date())} for m in months]
                for question in variants:
                    with self.subTest(question=question):
                        hints=parse_time_expr(question,'2034-10-10')['periods']
                        self.assertEqual([{k:h[k] for k in ('start','end')} for h in hints],expected)
                        parsed=parse_intent_rules(question,'2034-10-10')
                        self.assertEqual(parsed.periods,expected)
                        self.assertEqual(intent_errors(parsed,question,'2034-10-10'),[])

    def test_period_priority_does_not_reorder_comparisons(self):
        question='Doanh thu tháng 9 so với tháng 4/2028 tăng bao nhiêu phần trăm?'
        hints=parse_time_expr(question,'2028-11-12')['periods']
        self.assertEqual([h['start'] for h in hints],['2028-09-01','2028-04-01'])
        iso=parse_time_expr('Doanh thu ngày 2028-02-10','2029-01-01')['periods']
        self.assertEqual([(h['start'],h['end']) for h in iso],[('2028-02-10','2028-02-10')])

    def test_ordered_output_cannot_lose_periods_or_change_year(self):
        question='Doanh thu tháng 2, tháng 6, tháng 8 năm 2024 lần lượt'
        good=parse_intent_rules(question,'2029-01-10')
        for mutate in ('order','year','length','scalar'):
            value=copy.deepcopy(good)
            if mutate=='order': value.periods.reverse()
            elif mutate=='year': value.periods[0]['start']='2025-02-01'
            elif mutate=='length': value.periods.pop()
            else: value.operation='total';value.output_type='number'
            self.assertTrue(intent_errors(value,question,'2029-01-10'),mutate)


class RepresentationTests(unittest.TestCase):
    def test_independent_sales_oracles_survive_schema_and_identity_changes(self):
        # Held-out synthetic values and permutations; expected results use Python
        # row arithmetic rather than the library's status/date/aggregation helpers.
        for seed in range(24):
            rng=random.Random(7000+seed)
            order_id=('order_id','Mã đơn','Mã hóa đơn')[seed%3]
            day=('order date','Ngày bán','Ngày đặt')[seed%3]
            amount=('line amount','Thành tiền','Amount')[seed%3]
            values=[rng.randrange(100,900)*2 for _ in range(8)]
            states=['completed','shipping','cancelled','returned']*2
            ids=[f'X{seed}_{i}' for i in range(8)]
            headers=pd.DataFrame({order_id:ids,day:pd.to_datetime(['2028-02-12']*8),'status':states})
            details=pd.DataFrame({order_id:[x for x in ids for _ in range(2)],
                                  'product name':['Synthetic A','Synthetic B']*8,
                                  'qty':[1,2]*8,amount:[v for value in values for v in (value//2,value//2)]})
            tables={f'head_{seed}':headers.sample(frac=1,random_state=seed).reset_index(drop=True),
                    f'entries_{seed}':details.sample(frac=1,random_state=seed+1).reset_index(drop=True)}
            views=build_views(tables,{})
            expected=sum(value for value,state in zip(values,states) if state in ('completed','shipping'))
            period={'start':'2028-02-01','end':'2028-02-29'}
            for metric,result in [('revenue',expected),('order_count',4),('avg_order',expected//4),
                                  ('cancel_count',2),('cancel_rate',25),('qty_sold',12)]:
                with self.subTest(seed=seed,metric=metric):
                    output=run(Intent(metric,period,output_type='percent' if metric=='cancel_rate' else 'number'),
                               views,Periods('2028-02-29'),RULES)
                    self.assertNotIsInstance(output,NotApplicable)
                    # Independent half-up rounding for the one potentially fractional mean.
                    target=int(expected/4+.5) if metric=='avg_order' else result
                    self.assertEqual(output['answer'],target,views.report)

    def test_unsupported_is_valid_decline_not_a_forced_financial_metric(self):
        value=Intent('unsupported',{'start':'2028-01-01','end':'2028-01-31'})
        self.assertEqual(Intent.from_dict(value.to_dict()).metric,'unsupported')
        self.assertTrue(intent_errors(value,'Tính chỉ số chưa được thư viện hỗ trợ','2028-01-31'))
        self.assertIn('unsupported',SCHEMAS['intent']['properties']['metric']['enum'])

    def test_distinct_business_measures_do_not_become_revenue(self):
        for measure in ('hoa hồng','lãi suất','tiền thu mua máy cũ','tiền giảm voucher',
                        'tiền khách phải trả','khách trung thành','khách sộp nhất','nợ thêm'):
            question=f'Tháng 8/2028 {measure} được tính thế nào?'
            self.assertFalse(supported_question(question),measure)

    def test_structural_filters_and_output_contracts_are_not_silently_ignored(self):
        base=Intent('revenue',{'start':'2028-02-01','end':'2028-02-29'}).to_dict()
        changes=[{'filters':{'status':'credit'}},{'filters':{'missing':'2028-02-10'}},
                 {'filters':{'prescription':'maybe'}},{'filters':{'weekday':'7'}},
                 {'operation':'share','output_type':'percent'},
                 {'operation':'list','output_type':'list','periods':[base['period']],
                  'splits':[{'group':'A'},{'group':'B'}]}]
        for change in changes:
            with self.subTest(change=change),self.assertRaises(ValueError):
                Intent.from_dict({**base,**change})

    def test_named_group_shift_and_size_cannot_disappear(self):
        value=Intent('revenue',{'start':'2028-02-01','end':'2028-02-29'})
        for condition in ('nhóm đồ uống','ca chiều','size L'):
            self.assertTrue(intent_errors(value,f'Doanh thu tháng 2/2028 {condition}','2028-03-10'))
        self.assertEqual(intent_errors(value,'Doanh thu tháng 2/2028','2028-03-10'),[])

    def test_a_mapping_failure_does_not_prove_source_absence(self):
        table=pd.DataFrame({'order_id':['A'],'order date':pd.to_datetime(['2028-02-02']),
                            'status':['completed'],'product name':['Cocoa'],'qty':[2],'line amount':[50]})
        views=build_views({'ledger':table},{})
        value=Intent('revenue',{'start':'2028-02-01','end':'2028-02-29'},filters={'channel':'counter'})
        self.assertIsInstance(run(value,views,Periods('2028-03-01'),RULES),NotApplicable)

    def test_composite_product_source_does_not_pass_item_audit(self):
        table=pd.DataFrame({'order_id':['A'],'order date':pd.to_datetime(['2028-02-02']),
                            'status':['completed'],'product name':['Cocoa + Pearls (5)'],
                            'qty':[2],'line amount':[50]})
        views=build_views({'ledger':table},{'readme':'Components/topping are recorded in the same product cell.'})
        period={'start':'2028-02-01','end':'2028-02-29'}
        self.assertFalse(views.valid('product_components'))
        self.assertEqual(run(Intent('revenue',period),views,Periods('2028-03-01'),RULES)['answer'],50)
        self.assertIsInstance(run(Intent('qty_sold',period),views,Periods('2028-03-01'),RULES),NotApplicable)


class ReviewContractTests(unittest.TestCase):
    def review(self,choice='rules'):
        return {'choice':choice,'issues':[],'rules_issues':[],'llm_issues':[]}

    def test_selected_candidate_cannot_have_unresolved_issues(self):
        for choice in ('rules','llm'):
            data=self.review(choice);data[choice+'_issues']=['Wrong year or missing entity filter']
            with self.assertRaisesRegex(ValueError,'unresolved'): validate_review('intent_verify',data)

    def test_rejected_candidate_issues_are_allowed(self):
        data=self.review('llm');data['rules_issues']=['Wrong metric']
        self.assertEqual(validate_review('intent_verify',data)['choice'],'llm')

    def test_ok_cannot_simultaneously_report_a_material_error(self):
        with self.assertRaisesRegex(ValueError,'unresolved'):
            validate_review('verify',{'verdict':'ok','issues':['Wrong denominator'],'confidence':1})

    def test_wire_schemas_do_not_reintroduce_unsupported_unique_items(self):
        import jsonschema
        for stage,schema in SCHEMAS.items():
            with self.subTest(stage=stage):
                jsonschema.Draft202012Validator.check_schema(schema)
                self.assertNotIn('uniqueItems',json.dumps(schema))


class ReviewedRepairTests(unittest.TestCase):
    def make(self,first_timeout=False,reject_repair=False):
        llm=LocalLLM();session=Mock();counts={'code':0,'verify':0}
        def post(url,json,timeout):
            role=json['model']; stage=json.get('response_format',{}).get('json_schema',{}).get('name','code')
            counts[stage]+=1
            if stage=='code' and counts[stage]==1 and first_timeout: raise requests.ReadTimeout('synthetic first timeout')
            if stage=='code': content="answer('number',7)"
            else:
                verdict='fix' if reject_repair or (counts[stage]==1 and not first_timeout) else 'ok'
                content=__import__('json').dumps({'verdict':verdict,'issues':['Wrong filter'] if verdict=='fix' else [],'confidence':.9})
            response=Mock(status_code=200)
            response.json.return_value={'choices':[{'message':{'content':content,'reasoning':'audit'},'finish_reason':'stop'}],
                                        'usage':{'prompt_tokens':100,'completion_tokens':100}}
            return response
        session.post.side_effect=post
        box=Mock();box.run.return_value={'answer':{'type':'number','answer':7},'error':None,'stdout':'matched rows=2'}
        agent=Agent(llm,Profiler({}, {'readme':''}),box,RULES,pd.DataFrame())
        with patch.object(llm,'session',return_value=session):
            answer,log=agent.solve({'question':'Tính đại lượng tùy chỉnh','as_of_date':'2028-02-10'})
        return answer,log,session

    def test_first_code_is_fast_repair_reasons_and_final_repair_is_reviewed(self):
        answer,log,session=self.make()
        self.assertEqual(answer,{'type':'number','answer':7},log)
        payloads=[c.kwargs['json'] for c in session.post.call_args_list]
        self.assertEqual([e['stage'] for e in log['events']],['plan','code','execute','verify','code','execute','verify'])
        self.assertFalse(payloads[1]['chat_template_kwargs']['enable_thinking'])
        self.assertTrue(payloads[3]['chat_template_kwargs']['enable_thinking'])
        self.assertEqual(payloads[3]['thinking_token_budget'],4096)
        self.assertEqual(payloads[2]['thinking_token_budget'],512)
        self.assertEqual(log['code_candidates'][0]['review']['verdict'],'ok')

    def test_rejected_repair_is_not_released(self):
        answer,log,_=self.make(reject_repair=True)
        self.assertEqual(answer['type'],'abstain')
        self.assertEqual(log['code_attempts'],2)
        self.assertEqual(log['code_candidates'],[])

    def test_first_generation_timeout_keeps_the_repair_opportunity(self):
        answer,log,_=self.make(first_timeout=True)
        self.assertEqual(answer,{'type':'number','answer':7},log)
        self.assertEqual(log['code_attempts'],2)
        self.assertIn('timed out',next(e for e in log['events'] if e['stage']=='execute')['error'])


class RuntimeNamespaceTests(unittest.TestCase):
    def test_date_literal_repair_preserves_numeric_and_business_comparisons(self):
        code="""days=tables['ledger']['day'].dt.date
mask=(days >= '2028-02-01') & ('2028-02-29' >= days)
answer('number',int(mask.sum()))
"""
        repaired,audit=normalize_date_literals(code)
        self.assertEqual(len(audit),2)
        tables={'ledger':pd.DataFrame({'day':pd.to_datetime(['2028-01-31','2028-02-10','2028-03-01'])})}
        result=_run_child(repaired,tables,{},pd.DataFrame(),'2028-02-10','rules',15)
        self.assertIsNone(result['error'],result)
        self.assertEqual(result['answer']['answer'],1)
        other="answer('number',int((tables['ledger']['amount'] >= '2028-02-01').sum()))"
        self.assertEqual(normalize_date_literals(other),(other,[]))

    def test_compatibility_imports_keep_question_date_and_exact_objects(self):
        code="""from helpers import P
from runtime import tables, pd, answer, AS_OF
assert P.to_date(AS_OF) == pd.Timestamp('2028-02-10')
period = P.period('2028-02-01','2028-02-29')
answer('number',int(period.mask(tables['ledger']['day']).sum()))
"""
        self.assertEqual(static_tool_errors(code,['ledger']),[])
        tables={'ledger':pd.DataFrame({'day':pd.to_datetime(['2028-02-29 23:59:59','2028-03-01 00:00:00'])})}
        result=_run_child(code,tables,{},pd.DataFrame(),'2028-02-10','rules',15)
        self.assertIsNone(result['error'],result)
        self.assertEqual(result['answer'],{'type':'number','answer':1})

    def test_nonexistent_date_api_is_caught_before_execution(self):
        self.assertIn('P.invented',str(static_tool_errors("answer('number',P.invented())")))


if __name__=='__main__': unittest.main()

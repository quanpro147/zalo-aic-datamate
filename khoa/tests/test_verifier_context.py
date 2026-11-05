"""Synthetic audit-context tests: independent evidence, no gold or model services."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.profiler import Profiler
from datamate.sandbox import _run_child
from datamate.verifier_context import (VERIFIER_SYSTEM, code_access, measure_evidence,
                                      rule_context, traced_helpers, verifier_packet)
from datamate import helpers


def tables():
    return {'shipments':pd.DataFrame({'order_id':['A','A','A','B','B','B'],
        'delivery_round':[1,1,2,1,1,1], 'day':pd.to_datetime(['2026-01-31 23:59']*5+['2026-02-01 00:00']),
        'status':['completed']*6,'qty':[1]*6})}


class EvidenceTests(unittest.TestCase):
    def test_aliases_loc_sql_and_dynamic_access_are_not_executed(self):
        t=tables()
        code="df=tables['shipments']; chosen=df.loc[df['qty']>0]; n=chosen['order_id'].nunique()"
        access=code_access(code,t)
        self.assertEqual(access['tables'],['shipments'])
        self.assertEqual(access['columns']['shipments'],['order_id','qty'])
        self.assertFalse(access['dynamic'])
        self.assertTrue(code_access('df=tables[name]',t)['dynamic'])
        self.assertEqual(code_access('sql(\'SELECT * FROM "shipments"\')',t)['tables'],['shipments'])

    def test_period_counts_include_full_last_day_and_composite_groups(self):
        t=tables();before=t['shipments'].copy(deep=True)
        report=measure_evidence("df=tables['shipments']; answer('number',len(df))",t,
             {'periods':[{'start':'2026-01-01','end':'2026-01-31'}]})
        keys=[f for f in report['facts'] if f['kind']=='key_measurement' and f['scope']=='requested_period']
        pair=next(f for f in keys if set(f['columns'])=={'order_id','delivery_round'})
        self.assertEqual(pair['rows'],5)
        self.assertEqual(pair['distinct_nonnull'],3)
        self.assertFalse(pair['unique_nonnull'])
        pd.testing.assert_frame_equal(before,t['shipments'])

    def test_bounded_output_and_huge_tables_are_not_sampled(self):
        t={f't{i}':tables()['shipments'] for i in range(8)}
        code='\n'.join(f"x=tables['{n}']" for n in t)
        report=measure_evidence(code,t,max_seconds=5)
        self.assertLessEqual(len(report['facts']),24)
        self.assertLessEqual(len(json.dumps(report['facts'],ensure_ascii=False)),6000)
        huge={'big':pd.DataFrame({'order_id':range(500001)})}
        report=measure_evidence("x=tables['big']",huge)
        self.assertEqual(len(report['facts']),1)
        self.assertIn('no sampling',report['skipped'][0]['reason'].lower())

    def test_helper_traces_report_actual_kept_statuses_and_do_not_change_results(self):
        frame=pd.DataFrame({'id':['a','b','c'],'state':['completed','cancelled','returned'],'q':[1,1,1]})
        namespace={name:getattr(helpers,name) for name in helpers.__all__};trace=[]
        traced_helpers(namespace,trace)
        result=namespace['valid_orders'](frame,'id',status_col='state',qty_col='q')
        pd.testing.assert_frame_equal(result,helpers.valid_orders(frame,'id',status_col='state',qty_col='q'))
        self.assertEqual(trace[0]['input_rows'],3);self.assertEqual(trace[0]['output_rows'],1)
        self.assertEqual(trace[0]['status_rows_after'],{'completed':1})
        self.assertFalse(trace[0]['return_ids_supplied'])

    def test_sandbox_evidence_is_measured_before_generated_mutation(self):
        t=tables()
        result=_run_child("df=tables['shipments']; df.drop(df.index[1:],inplace=True); answer('number',len(df))",
                          t,{},pd.DataFrame(),'2026-01-31','runtime',10,
                          {'periods':[{'start':'2026-01-01','end':'2026-01-31'}]})
        self.assertIsNone(result['error'],result)
        self.assertEqual(result['answer']['answer'],1)
        self.assertEqual(result['independent_evidence']['facts'][0]['rows'],6)
        self.assertTrue(any(f.get('scope')=='requested_period' for f in result['independent_evidence']['facts']))


class PacketTests(unittest.TestCase):
    def test_whole_code_and_common_rule_exceptions_survive_without_coder_instructions(self):
        rules='Preamble\n## 1. Time\nEnd date includes full day.\n## 2. Unknown custom policy\nKeep this exception.\n## 3. Công nợ\nDebt rule.\n'
        p=Profiler(tables(),{'readme':'One row is an item in a delivery round.'})
        code="df=tables['shipments']\nanswer('number',len(df))"
        packet=verifier_packet({'question':'Count deliveries','as_of_date':'2026-01-31'},
            {'category':'delivery','answer_type_hint':'number'}, {},p,rules,
            {'code':code,'execution':{'answer':{'type':'number','answer':6},'stdout':'claimed evidence','error':None}})
        self.assertIn('L2: '+code.splitlines()[1],packet['numbered_code'])
        self.assertIn('Keep this exception',str(packet['runtime_rules']))
        self.assertNotIn('Debt rule',str(packet['runtime_rules']))
        self.assertEqual(packet['execution']['independent_evidence']['status'],'unavailable')
        self.assertNotIn('Finish Python',VERIFIER_SYSTEM)
        self.assertNotIn('HELPER SIGNATURES',VERIFIER_SYSTEM)

    def test_unknown_rulebook_and_explicit_dependencies_are_preserved(self):
        text='All custom rules, including exceptions.'
        self.assertEqual(rule_context(text,{},'x=1')[0][0]['text'],text)
        text='## 1. General\nApply §2.\n## 2. Công nợ\nRequired exception.\n'
        selected,omitted=rule_context(text,{'category':'delivery'},'x=1')
        self.assertFalse(omitted);self.assertIn('Required exception',str(selected))

    def test_actual_agent_uses_dedicated_verify_context_and_same_policy_budget(self):
        class LLM:
            def __init__(self):self.calls=[]
            def complete(self,role,system,prompt,stage='',timeout=120):
                self.calls.append((stage,system,prompt))
                if stage=='probe':return '{"checks":[]}'
                if stage=='code':return "answer('number',6)"
                return '{"verdict":"ok","issues":[],"confidence":0.9}'
        llm=LLM();box=Mock();box.run.return_value={'answer':{'type':'number','answer':6},'error':None,
            'stdout':'','independent_evidence':{'facts':[{'id':'E1','rows':6}]}}
        agent=Agent(llm,Profiler(tables(),{'readme':'runtime metadata'}),box,'rules',pd.DataFrame())
        result,log=agent.solve({'question':'Đếm số đợt giao tháng 1/2026','as_of_date':'2026-01-31'})
        self.assertEqual(result['answer'],6,log)
        verify=next(c for c in llm.calls if c[0]=='verify')
        self.assertEqual(verify[1],VERIFIER_SYSTEM)
        packet=json.loads(verify[2].rsplit('\n',1)[-1])
        self.assertEqual(packet['execution']['independent_evidence']['facts'][0]['id'],'E1')
        self.assertNotIn('ILLUSTRATIVE VERIFIED CODE PATTERNS',verify[2])
        event=next(e for e in log['events'] if e['stage']=='verify')
        self.assertEqual(event['verifier_request']['prompt'],verify[2])
        self.assertEqual([c[0] for c in llm.calls],['probe','plan','code','verify'])


if __name__=='__main__':unittest.main()

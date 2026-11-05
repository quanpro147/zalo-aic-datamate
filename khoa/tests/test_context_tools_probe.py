"""Synthetic acceptance checks: no dataset answers, GPUs or remote services."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.data_context import key_stats, join_stats, structural_context
from datamate.profiler import Profiler
from datamate.probes import execute_probes, validate_plan
from datamate.verified_tools import VerifiedTools, ToolContractError
from datamate.sandbox import _run_child
from datamate.llm import stage_max_tokens, stage_thinks, ModelServerError
from datamate.prompts import system_prompt

RULE = 'Payments up to the cutoff day reduce invoice balances; keep credit balances.'
STOCK = 'Opening stock plus signed lot movements gives the closing stock in base units.'
EVENT = 'A delivery event has a separate shipment code and may contain several detail rows.'


def check(op='key', table='headers', columns=None, **kwargs):
    return dict(op=op, table=table, columns=columns or ['order_id'], right_table=None,
                right_columns=[], value=None, limit=3, **kwargs)


def fixtures():
    return {'headers': pd.DataFrame({'order_id': ['A','B'], 'date': ['2026-01-01','2026-01-02'], 'total': [100,20]}),
            'payments': pd.DataFrame({'payment_id':['x','y','z'], 'order_id':['A','A','A'],
                'date':['2026-01-03 10:00','2026-01-03 23:59','2026-01-04 00:01'], 'amount':[30,20,50]})}


class StructuralTests(unittest.TestCase):
    def test_composite_grain_and_nulls(self):
        df = pd.DataFrame({'product_code':['a','a','b','b'], 'lot_code':['x','y','x','y']})
        info = structural_context({'unknown_table':df})['tables']['unknown_table']
        self.assertEqual(info['grain_hypothesis'], [['lot_code','product_code']])
        self.assertFalse(key_stats(pd.DataFrame({'key':[1,None]}), ['key'])['unique_nonnull'])
        self.assertEqual(key_stats(pd.DataFrame({'key':[1,1]}), ['key'])['duplicate_nonnull_rows'],1)

    def test_join_multiplicity_coverage_and_null_exclusion(self):
        left=pd.DataFrame({'x':['a','a','b',None]})
        right=pd.DataFrame({'y':['a','a','c',None]})
        stats=join_stats(left,right,['x'],['y'])
        self.assertEqual(stats['cardinality'],'many:many')
        self.assertEqual(stats['inner_rows'],4)
        self.assertEqual(stats['matched_left_rows'],2)
        self.assertEqual(stats['unmatched_left_nonnull_rows'],1)
        self.assertEqual(stats['left_null_rows'],1)

    def test_renamed_keys_probe_and_row_order_invariance(self):
        tables=fixtures()
        a=join_stats(tables['payments'],tables['headers'],['order_id'],['order_id'])
        b=join_stats(tables['payments'].sample(frac=1,random_state=2).rename(columns={'order_id':'reference'}),
                     tables['headers'].iloc[::-1].rename(columns={'order_id':'opaque'}),['reference'],['opaque'])
        self.assertEqual(a['inner_rows'],b['inner_rows'])
        self.assertEqual(a['cardinality'],'many:1')

    def test_bounded_context_retains_full_catalog_and_cache(self):
        tables={f'table_{i}':pd.DataFrame({'order_id':['a','b'],'long_text':['x'*800]*2}) for i in range(25)}
        profiler=Profiler(tables,{'readme':''})
        supplement=profiler.structure_for('unknown')
        self.assertLess(len(json.dumps(supplement,ensure_ascii=False)),10100)
        self.assertGreater(supplement['omitted_measured_joins']+supplement['omitted_join_candidates'],0)
        self.assertEqual(len(profiler.context('unknown',False)['profile']['tables']),25)
        first=profiler.structure(); first['tables'].clear()
        self.assertEqual(len(profiler.structure()['tables']),25)


class CheckedToolsTests(unittest.TestCase):
    def debt(self, tables=None, **kwargs):
        tables=tables or fixtures()
        tool=VerifiedTools(RULE)
        result=tool.debt(tables['headers'],tables['payments'],order_key='order_id',order_date='date',total='total',
            payment_order='order_id',payment_key=['payment_id'],payment_date='date',amount='amount',
            cutoff='2026-01-03',negative_balance='keep',rule=RULE,**kwargs)
        return result,tool

    def test_dated_payments_aggregate_before_join_and_include_last_day(self):
        result,tool=self.debt()
        self.assertEqual(result['_balance'].tolist(),[50,20])
        self.assertEqual(tool.audit[-1]['eligible_payment_rows'],2)
        self.assertEqual(tool.audit[-1]['total_raw_balance'],70)

    def test_duplicate_headers_or_payment_ids_rejected(self):
        for role in ('headers','payments'):
            tables=fixtures(); tables[role]=pd.concat([tables[role],tables[role].iloc[:1]])
            with self.assertRaises(ToolContractError): self.debt(tables)

    def test_invalid_amount_or_date_is_not_zero(self):
        for col in ('amount','date'):
            tables=fixtures(); tables['payments'][col]=tables['payments'][col].astype(object)
            tables['payments'].loc[0,col]='invalid'
            with self.assertRaises(ToolContractError): self.debt(tables)

    def test_credit_policy_explicit_not_implicitly_clipped(self):
        tables=fixtures(); tables['headers'].loc[0,'total']=10
        result,_=self.debt(tables)
        self.assertEqual(result['_balance'].iloc[0],-40)

    def test_rule_provenance_required(self):
        tool=VerifiedTools(RULE)
        with self.assertRaises(ToolContractError):
            tool.count_events(pd.DataFrame({'event':['x'],'day':['2026-01-01']}),event_key=['event'],
                              date_col='day',start='2026-01-01',end='2026-01-02',rule='invented rule here')

    def test_merge_rejects_multiplication_and_partial_coverage(self):
        tool=VerifiedTools()
        a=pd.DataFrame({'a':['x','y']}); b=pd.DataFrame({'b':['x','x']})
        with self.assertRaises(ToolContractError): tool.merge(a,b,left_on=['a'],right_on=['b'],validate='m:1',require_left_coverage=False)
        with self.assertRaises(ToolContractError): tool.merge(a,b.iloc[:1],left_on=['a'],right_on=['b'],validate='m:1')

    def test_missing_column_is_audited_and_unsigned_debt_keeps_credit(self):
        tool=VerifiedTools(RULE)
        with self.assertRaises(ToolContractError):
            tool.count_events(pd.DataFrame({'id':['x']}),event_key=['id'],date_col='missing',
                              start='2026-01-01',end='2026-01-03',rule=RULE)
        self.assertEqual(tool.audit[-1]['status'],'failed')
        tables=fixtures()
        tables['headers']['total']=pd.Series([10,20],dtype='uint64')
        result,_=self.debt(tables)
        self.assertEqual(result['_balance'].iloc[0],-40)

    def stock(self):
        opening=pd.DataFrame({'item':['p','p'],'lot':['x','y'],'qty':[10,0]})
        moves=pd.DataFrame({'item':['p','p','p'],'lot':['x','y','x'],'event':['a','b','c'],
                            'day':['2026-01-02','2026-01-02','2026-01-04'],'delta':[-10,4,99]})
        return opening,moves

    def balance(self, opening, moves, missing_opening='reject'):
        tool=VerifiedTools(STOCK)
        result=tool.lot_balance(opening,moves,grain=['item','lot'],opening_qty='qty',movement_qty='delta',
            movement_date='day',movement_key=['event'],opening_as_of='2026-01-01',cutoff='2026-01-03',rule=STOCK,
            missing_opening=missing_opening)
        return result,tool

    def test_lot_balance_not_product_stock_proxy_and_reconciles(self):
        result,tool=self.balance(*self.stock())
        self.assertEqual(dict(zip(result.lot,result._balance)),{'x':0,'y':4})
        self.assertEqual(int(result['_balance'].gt(0).sum()),1)
        self.assertEqual(tool.audit[-1]['balance_total'],4)

    def test_new_lot_and_duplicate_event_validation(self):
        opening,moves=self.stock(); moves.loc[1,'lot']='z'
        with self.assertRaises(ToolContractError): self.balance(opening,moves)
        result,tool=self.balance(opening,moves,missing_opening='zero')
        self.assertEqual(tool.audit[-1]['new_grains_without_opening'],1)
        self.assertEqual(result['_balance'].sum(),4)
        moves.loc[1,'event']='a'
        with self.assertRaises(ToolContractError): self.balance(opening,moves)

    def test_count_events_distinct_composite_and_ambiguous_grain_rejected(self):
        rows=pd.DataFrame({'order':['a','a','a'],'shipment':['x','x','y'],
                           'day':['2026-01-02 11:00','2026-01-02 12:00','2026-01-03 23:59']})
        tool=VerifiedTools(EVENT)
        args=dict(date_col='day',start='2026-01-01',end='2026-01-03',rule=EVENT)
        self.assertEqual(tool.count_events(rows,event_key=['order','shipment'],**args),2)
        with self.assertRaises(ToolContractError): tool.count_events(rows,event_key=['order'],**args)

    def test_empty_data_does_not_invent_rows(self):
        tables={k:v.iloc[:0] for k,v in fixtures().items()}
        result,tool=self.debt(tables)
        self.assertTrue(result.empty)
        self.assertEqual(tool.audit[-1]['total_balance'],0)

    def test_renamed_columns_permuted_rows_same_ledger(self):
        tables=fixtures(); tool=VerifiedTools(RULE)
        result=tool.debt(tables['headers'].iloc[::-1].rename(columns={'order_id':'invoice','total':'gross'}),
            tables['payments'].iloc[::-1].rename(columns={'order_id':'reference','amount':'paid'}),
            order_key='invoice',order_date='date',total='gross',payment_order='reference',payment_key=['payment_id'],
            payment_date='date',amount='paid',cutoff='2026-01-03',negative_balance='keep',rule=RULE)
        self.assertEqual(dict(zip(result.invoice,result._balance)),{'A':50,'B':20})


class ProbeTests(unittest.TestCase):
    def test_find_values_is_literal_and_bounded(self):
        tables={'t':pd.DataFrame({'v':['a.*','a.*','abc','b']})}
        plan={'checks':[dict(check('find_values','t',['v']),value='.*',limit=1)]}
        report=execute_probes(tables,plan)
        self.assertEqual(report['observations'][0]['evidence']['matching_rows'],2)
        self.assertEqual(report['observations'][0]['evidence']['values'][0]['value'],'a.*')

    def test_join_and_date_bounds_use_real_rows(self):
        tables=fixtures()
        plan={'checks':[dict(check('join','payments'),right_table='headers',right_columns=['order_id']),
                        check('date_bounds','payments',['date'])]}
        report=execute_probes(tables,plan)
        self.assertEqual(report['observations'][0]['evidence']['inner_rows'],3)
        self.assertEqual(report['observations'][1]['evidence']['valid_rows'],3)

    def test_rejects_unknown_actions_names_extra_fields_limits_and_sql(self):
        good=check()
        invalid=[dict(good,op='sql'),dict(good,table='unknown'),dict(good,columns=['missing']),
                 dict(good,limit=100),dict(good,limit=True),dict(good,code='import os'),
                 dict(good,op='join'),dict(good,value='SELECT * FROM secret')]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                validate_plan({'checks':[item]}, fixtures())
        with self.assertRaises(ValueError): validate_plan({'checks':[good]*4},fixtures())

    def test_schema_and_validator_share_per_op_contract(self):
        import jsonschema
        from datamate.probes import PROBE_SCHEMA
        from datamate.prompts import TASKS
        jsonschema.Draft202012Validator.check_schema(PROBE_SCHEMA)
        schema=jsonschema.Draft202012Validator(PROBE_SCHEMA)
        # Long Vietnamese names, composite keys and differently named keys on the two sides.
        tables={'Đơn hàng bán lẻ':pd.DataFrame({'Mã đơn hàng':['A','B'],'Mã chi nhánh':['x','x'],'Ngày lập phiếu':['2026-01-01','x'],'Ghi chú':['Trả góp',None]}),
                'Phiếu thu':pd.DataFrame({'Số chứng từ gốc':['A','A'],'Chi nhánh thu':['x','x']})}
        left,right='Đơn hàng bán lẻ','Phiếu thu'
        valid=[check('describe',left,['Mã đơn hàng','Ghi chú','Ngày lập phiếu']),
               check('key',left,['Mã đơn hàng','Mã chi nhánh']),
               dict(check('join',left,['Mã đơn hàng','Mã chi nhánh']),right_table=right,right_columns=['Số chứng từ gốc','Chi nhánh thu']),
               check('date_bounds',left,['Ngày lập phiếu']),
               dict(check('find_values',left,['Ghi chú']),value='góp'),check('find_values',left,['Ghi chú'])]
        for item in valid:
            with self.subTest(op=item['op']):
                schema.validate({'checks':[item]})
                validate_plan({'checks':[item]},tables)
        self.assertIn('observations',execute_probes(tables,{'checks':valid[:3]}))
        invalid=[check('date_bounds',left,['Ngày lập phiếu','Mã đơn hàng']),
                 check('find_values',left,['Ghi chú','Mã đơn hàng']),
                 dict(check('join',left,['Mã đơn hàng','Mã chi nhánh']),right_table=right,right_columns=['Số chứng từ gốc']),
                 dict(check('key',left,['Mã đơn hàng']),value='A'),
                 dict(check('describe',left,['Mã đơn hàng']),right_table=right),
                 dict(check('describe',left),columns=[]),check('key',left,['a','b','c','d'])]
        for item in invalid:
            with self.subTest(item=item):
                self.assertFalse(schema.is_valid({'checks':[item]}))
                with self.assertRaises(ValueError): validate_plan({'checks':[item]},tables)
        # Distinctness and real table/column names stay local checks the grammar cannot express.
        for item in [check('key',left,['Mã đơn hàng','Mã đơn hàng']),check('describe',right,['Mã đơn hàng'])]:
            self.assertTrue(schema.is_valid({'checks':[item]}))
            with self.assertRaises(ValueError): validate_plan({'checks':[item]},tables)
        self.assertIn('date_bounds: exactly 1 column',TASKS['probe'])

    def test_no_mutation_and_output_bound(self):
        tables={'t':pd.DataFrame({'v':['x'*300+str(i) for i in range(30)]})}
        before=tables['t'].copy(deep=True)
        report=execute_probes(tables,{'checks':[check('find_values','t',['v'])]*3})
        self.assertLessEqual(len(json.dumps(report,ensure_ascii=False)),6000)
        pd.testing.assert_frame_equal(before,tables['t'])

    def test_probe_budget_non_thinking(self):
        self.assertEqual(stage_max_tokens('probe','coder',True),512)
        self.assertFalse(stage_thinks('probe',True))
        prompt=system_prompt(RULE)
        self.assertIn('tools.lot_balance(opening, movements',prompt)
        self.assertNotIn('tools.debt(self',prompt)


class ProbeRoutingTests(unittest.TestCase):
    def make_agent(self, plan=None, reject=False):
        tables=fixtures(); plans=plan if plan is not None else {'checks':[check()]}
        class LLM:
            def __init__(self): self.calls=[]
            def complete(self,role,system,prompt,stage='',timeout=120):
                payload=json.loads(prompt.rsplit('\n',1)[-1]); self.calls.append((stage,payload,prompt,timeout))
                if stage=='probe': return json.dumps(plans)
                if stage=='code': return "answer('number',12)"
                first_review=sum(c[0]=='verify' for c in self.calls)==1
                return json.dumps({'verdict':'fix' if reject and first_review else 'ok','issues':[], 'confidence':0.9})
        llm=LLM(); box=Mock()
        def run(code,as_of,timeout):
            if 'inspect_data(' in code:
                return {'answer':{'type':'string','answer':json.dumps(execute_probes(tables,plans))},'error':None}
            return {'answer':{'type':'number','answer':12},'error':None,'tool_audit':[{'status':'passed'}]}
        box.run.side_effect=run
        return Agent(llm,Profiler(tables,{'readme':''}),box,RULE,pd.DataFrame()),llm,box

    def solve(self,agent): return agent.solve({'question':'inspect ledger','as_of_date':'2026-01-03'})

    def test_probe_once_then_two_code_attempts_each_reviewed(self):
        agent,llm,box=self.make_agent(reject=True)
        result,log=self.solve(agent)
        self.assertEqual([c[0] for c in llm.calls],['probe','plan','code','verify','code','verify'])
        self.assertEqual(log['code_attempts'],2)
        self.assertEqual(log['probe']['status'],'completed')
        self.assertEqual(box.run.call_args_list[0].kwargs['timeout'],5)
        self.assertIn('observations',llm.calls[1][1]['probe_observations'])
        self.assertIn('MEASURED DATA STRUCTURE',llm.calls[1][2])
        self.assertEqual(result['answer'],12)

    def test_invalid_probe_falls_back_without_spending_code_attempt(self):
        agent,llm,box=self.make_agent({'checks':[dict(check(),op='sql')]})
        result,log=self.solve(agent)
        self.assertEqual(log['probe']['status'],'unavailable')
        self.assertEqual(log['code_attempts'],1)
        self.assertEqual(box.run.call_count,1)

    def test_no_checks_no_execution(self):
        agent,llm,box=self.make_agent({'checks':[]})
        _,log=self.solve(agent)
        self.assertEqual(log['probe']['status'],'skipped')
        self.assertEqual(box.run.call_count,1)

    def test_probe_execution_timeout_falls_back(self):
        agent,llm,box=self.make_agent()
        box.run.side_effect=[{'error':'Execution timeout','answer':None},
                             {'error':None,'answer':{'type':'number','answer':12}}]
        result,log=self.solve(agent)
        self.assertIn('Execution timeout',log['probe']['error'])
        self.assertEqual(log['code_attempts'],1)
        self.assertEqual(result['answer'],12)

    def test_infrastructure_failure_not_suppressed(self):
        agent,_,_=self.make_agent()
        agent.llm.complete=Mock(side_effect=ModelServerError('service dead'))
        _,log=self.solve(agent)
        self.assertTrue(log['infrastructure_error'])
        self.assertNotIn('code_attempts',log)

    def test_whole_question_deadline_still_applies(self):
        agent,llm,box=self.make_agent()
        agent.time_budget=0
        _,log=self.solve(agent)
        self.assertIn('budget exhausted',log['error'])
        self.assertFalse(llm.calls)
        self.assertFalse(box.run.called)


class ToolCallContractTests(unittest.TestCase):
    # Shape of a real misbound call: invented filter args, missing key, bool policy, quoted rule.
    BAD = ("ledger = tools.debt(headers=h, payments=p, order_key='Số phiếu', order_date='Ngày', total='Phải thu',\n"
           "    status_col='Tình trạng', pay_col='Mã GD', payment_order='Mã GD', payment_date='Lúc', amount='Tiền',\n"
           "    cutoff=AS_OF, negative_balance=False, rule='x')\n")

    def test_static_check_reports_every_problem_with_signature(self):
        from datamate.verified_tools import static_tool_errors
        [error] = static_tool_errors(self.BAD,['h','p'])
        for part in ('status_col', 'pay_col', 'missing required arguments payment_key', 'negative_balance must be one of',
                     'filter statuses', 'Exact signature: tools.debt(headers, payments, *, order_key'):
            self.assertIn(part, error)
        self.assertIn('does not exist', static_tool_errors('tools.balance(x)',['x'])[0])
        good = ("r=RULEBOOK[:20]\n"
                "tools.debt(h, p, order_key='a', order_date='b', total='c', payment_order='a', payment_key=['k','n'],\n"
                "    payment_date='d', amount='e', cutoff=AS_OF, negative_balance='keep', rule=r)\n"
                "tools.merge(a, b, left_on='k', right_on='k', validate='m:1')\nkw={}\ntools.count_events(x, **kw)")
        self.assertEqual(static_tool_errors(good,['h','p','a','b','x']), [])
        self.assertIn('invalid Python syntax',static_tool_errors('x = (')[0])

    def test_runtime_bad_kwargs_are_contract_failures_listing_all_problems(self):
        tool=VerifiedTools(RULE)
        h,p=fixtures()['headers'],fixtures()['payments']
        with self.assertRaises(ToolContractError) as raised:
            tool.debt(h,p,order_key='order_id',order_date='date',total='total',status_col='s',payment_order='order_id',
                      payment_date='date',amount='amount',cutoff='2026-01-03',negative_balance=False,rule=RULE)
        self.assertIn('status_col',str(raised.exception)); self.assertIn('payment_key',str(raised.exception))
        self.assertEqual(tool.audit[-1]['status'],'failed')

    def test_string_keys_and_quoted_rule_are_accepted_without_splitting_names(self):
        tables=fixtures(); tool=VerifiedTools(RULE)
        result=tool.debt(tables['headers'],tables['payments'],order_key=['order_id'],order_date='date',total='total',
                         payment_order='order_id',payment_key='payment_id',payment_date='date',amount='amount',
                         cutoff='2026-01-03',negative_balance='keep',rule='"'+RULE.replace(' ','  ',1)+'"')
        self.assertEqual(dict(zip(result.order_id,result._balance)),{'A':50,'B':20})
        merged=tool.merge(tables['payments'],tables['headers'],left_on='order_id',right_on='order_id',validate='m:1')
        self.assertEqual(len(merged),3)
        events=pd.DataFrame({'Mã chuyến':['x','x','y'],'Ngày':['2026-01-01']*3})
        self.assertEqual(VerifiedTools(EVENT).count_events(events,event_key='Mã chuyến',date_col='Ngày',
                         start='2026-01-01',end='2026-01-01',rule=EVENT[:30]),2)
        with self.assertRaises(ToolContractError): tool.merge(tables['payments'],tables['headers'],left_on=5,right_on='order_id',validate='m:1')

    def test_agent_does_not_execute_misbound_tool_call_and_feeds_back_signature(self):
        class LLM:
            def __init__(self): self.calls=[]
            def complete(self,role,system,prompt,stage='',timeout=120):
                self.calls.append((stage,json.loads(prompt.rsplit('\n',1)[-1])))
                if stage=='probe': return '{"checks":[]}'
                if stage=='code': return ToolCallContractTests.BAD if self.calls.count(('code',{}))==0 and len([c for c in self.calls if c[0]=='code'])==1 else "answer('number',12)"
                return json.dumps({'verdict':'ok','issues':[],'confidence':0.9})
        llm=LLM(); box=Mock(); box.run.return_value={'answer':{'type':'number','answer':12},'error':None}
        agent=Agent(llm,Profiler(fixtures(),{'readme':''}),box,RULE,pd.DataFrame())
        result,log=agent.solve({'question':'công nợ','as_of_date':'2026-01-03'})
        first=[e for e in log['events'] if e['stage']=='execute'][0]
        self.assertEqual(first['static_tool_check'],'failed')
        self.assertEqual(box.run.call_count,1)  # only the repaired attempt ran
        repair=[c for c in llm.calls if c[0]=='code'][1][1]['feedback']
        self.assertIn('Exact signature: tools.debt',repair['execution']['error'])
        self.assertEqual(result['answer'],12)


class SandboxToolTests(unittest.TestCase):
    def test_agent_probe_then_checked_debt_in_real_cpu_processes(self):
        tables=fixtures()
        class Box:
            def run(self,code,as_of,timeout=20):
                return _run_child(code,tables,{},pd.DataFrame(),as_of,RULE,timeout)
        class LLM:
            def complete(self,role,system,prompt,stage='',timeout=120):
                if stage=='probe': return json.dumps({'checks':[check()]})
                if stage=='verify': return '{"verdict":"ok","issues":[],"confidence":0.9}'
                return "d=tools.debt(tables['headers'],tables['payments'],order_key='order_id',order_date='date',total='total',payment_order='order_id',payment_key=['payment_id'],payment_date='date',amount='amount',cutoff=AS_OF,negative_balance='keep',rule="+repr(RULE)+")\nanswer('number',d['_balance'].sum())"
        agent=Agent(LLM(),Profiler(tables,{'readme':''}),Box(),RULE,pd.DataFrame())
        result,log=agent.solve({'question':'inspect ledger','as_of_date':'2026-01-03'})
        self.assertEqual(result,{'type':'number','answer':70},log)
        self.assertEqual(log['probe']['status'],'completed')
        self.assertEqual([e['stage'] for e in log['events']],['probe','probe_execute','plan','code','execute','verify'])
        self.assertEqual(log['events'][4]['tool_audit'][0]['tool'],'debt')

    def test_tool_audit_survives_stdout_tail_and_caught_failure_blocks_answer(self):
        tables={'t':pd.DataFrame({'event':['a','a'],'day':['2026-01-01']*2})}
        code="n=tools.count_events(tables['t'],event_key=['event'],date_col='day',start='2026-01-01',end='2026-01-01',rule="+repr(EVENT)+")\nprint('x'*10000)\nanswer('number',n)"
        result=_run_child(code,tables,{},pd.DataFrame(),'2026-01-01',EVENT,10)
        self.assertEqual(result['answer']['answer'],1,result)
        self.assertEqual(result['tool_audit'][-1]['events'],1)
        broken="try:\n tools.merge(tables['t'],tables['t'],left_on=['event'],right_on=['event'],validate='m:1')\nexcept Exception: pass\nanswer('number',999)"
        result=_run_child(broken,tables,{},pd.DataFrame(),'2026-01-01',EVENT,10)
        self.assertIsNone(result['answer'])
        self.assertIn('Tool contract failed',result['error'])


if __name__=='__main__': unittest.main()

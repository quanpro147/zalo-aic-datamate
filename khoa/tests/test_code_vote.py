"""v10 independent program voting: release policy, logging and feature isolation."""
from pathlib import Path
import re
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datamate.agent import Agent, apply_logged_vote_policy, cluster_vote_answers, decide_code_vote
from datamate.profiler import Profiler
from datamate.metrics import Intent, equivalent


def program(value):
    if value == 'FAIL':
        return "print('attempt')\nraise RuntimeError('boom')"
    return f"print('evidence')\nanswer('number',{value})"


class VoteLLM:
    def __init__(self, values, repairs=None):
        self.values=list(values); self.repairs=list(repairs or [])
        self.stages=[]; self.offset=0

    def complete_n(self, role, system, prompt, n, stage='', timeout=120, **options):
        self.stages.append((stage,n,options))
        chunk=self.values[self.offset:self.offset+n]; self.offset+=n
        return [program(value) for value in chunk]

    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        self.stages.append((stage,1,options))
        value=self.repairs.pop(0) if self.repairs else 'FAIL'
        return program(value)


class VoteSandbox:
    def run(self, code, as_of, timeout=20, **kwargs):
        if 'raise RuntimeError' in code:
            return {'answer':None,'error':'RuntimeError: boom','stdout':'attempt'}
        match=re.search(r"answer\('number',\s*(-?[0-9.]+)\)",code)
        value=float(match.group(1))
        if value.is_integer(): value=int(value)
        return {'answer':{'type':'number','answer':value},'error':None,'stdout':'evidence'}


class RouteLLM:
    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        if '"vote_strategy": "sql_query_plan"' in prompt:
            return 'df=sql("SELECT 12 AS x")\nprint(df)\nanswer(\'number\',12)'
        return "print('independent evidence')\nanswer('number',12)"


QUESTION={'question':'tồn kho cuối ngày là bao nhiêu','as_of_date':'2026-01-31'}


def solve(values, **flags):
    llm=VoteLLM(values,flags.pop('repairs',None))
    # VoteLLM hands out values by call order, so these policy tests run slots sequentially.
    flags.setdefault('code_vote_parallel',False)
    agent=Agent(llm,Profiler({}, {'readme':''}),VoteSandbox(),'Rules',pd.DataFrame(),
                max_retries=flags.pop('max_retries',0),code_vote=True,**flags)
    result,log=agent.solve(QUESTION)
    return result,log,llm


class DecisionTests(unittest.TestCase):
    def test_code_only_bypasses_both_fast_releases(self):
        from unittest.mock import patch
        with patch('datamate.candidate_metrics.propose_all', side_effect=AssertionError('direct called')), \
             patch.object(Agent, '_fast_path', side_effect=AssertionError('intent called')):
            result, log, _ = solve([12,12,12], code_only=True, code_vote_k=3)
        self.assertEqual(result, {'type':'number','answer':12}, log)
        self.assertTrue(log['code_only'])
        self.assertEqual(log['path'], 'code')
        self.assertEqual(len(log['code_vote']['programs']), 3)

    def test_two_matching_and_two_errors_release(self):
        result,log,_=solve([12,'FAIL',12,'FAIL'])
        self.assertEqual(result,{'type':'number','answer':12},log)
        self.assertEqual(log['code_vote']['decision'],'release')
        self.assertEqual(log['code_vote']['clusters'][0]['votes'],2)
        self.assertNotIn('compute_plan',log)
        self.assertFalse(log['verified'])

    def test_two_vs_two_abstains(self):
        result,log,_=solve([12,12,13,13])
        self.assertEqual(result['type'],'abstain',log)
        self.assertEqual(log['code_vote']['reason'],'tied_top_clusters')

    def test_one_or_zero_executed_abstains(self):
        for values in ([12,'FAIL','FAIL','FAIL'],['FAIL']*4):
            result,log,_=solve(values)
            self.assertEqual(result['type'],'abstain',log)

    def test_zero_needs_three_votes(self):
        result,log,_=solve([0,0,4,'FAIL'])
        self.assertEqual(result['type'],'abstain',log)
        result,log,_=solve([0,0,0,4])
        self.assertEqual(result,{'type':'number','answer':0},log)

    def test_failed_slot_is_repaired_once_and_not_double_counted(self):
        result,log,_=solve(['FAIL',12,13,14],repairs=[12],max_retries=1)
        self.assertEqual(result,{'type':'number','answer':12},log)
        repaired=log['code_vote']['programs'][0]
        self.assertEqual(len(repaired['attempts']),2)
        self.assertEqual(repaired['attempt'],2)

    def test_failed_slot_gets_at_most_two_repairs_and_one_vote(self):
        result,log,_=solve(['FAIL',12,13,14],repairs=['FAIL',12],max_retries=2)
        repaired=log['code_vote']['programs'][0]
        self.assertEqual([x['attempt'] for x in repaired['attempts']],[1,2,3])
        self.assertEqual(result,{'type':'number','answer':12})
        self.assertEqual(log['code_vote']['clusters'][0]['votes'],2)

    def test_one_model_http_failure_only_loses_that_slot(self):
        import requests
        class HttpRouteLLM:
            def complete(self,role,system,prompt,stage='',timeout=120,**kwargs):
                if stage=='probe': return '{"checks":[]}'
                if '"vote_strategy": "sql_query_plan"' in prompt:
                    raise requests.HTTPError('context overflow')
                return "answer('number',12)"
        agent=Agent(HttpRouteLLM(),Profiler({}, {'readme':''}),VoteSandbox(),'Rules',pd.DataFrame(),
                    max_retries=2,code_vote=True,code_vote_k=3,code_vote_min=2,
                    code_vote_zero_min=3,code_vote_strategy='routes',code_vote_min_families=2,
                    code_vote_parallel=False)
        result,log=agent.solve(QUESTION)
        self.assertEqual(result,{'type':'number','answer':12},log)
        failed=next(p for p in log['code_vote']['programs'] if p['route_family']=='sql_plan')
        self.assertEqual([x['attempt'] for x in failed['attempts']],[1,2,3])

    def test_log_replays_with_a_stricter_threshold(self):
        result,log,_=solve([12,12,13,'FAIL'])
        self.assertEqual(result['answer'],12)
        replay=decide_code_vote(log['code_vote']['clusters'],3,3)
        self.assertEqual(replay['decision'],'abstain')


class PurePolicyTests(unittest.TestCase):
    def test_chase_inline_plans_and_selector_is_shadow_only(self):
        import time
        agent=Agent(RouteLLM(),Profiler({}, {'readme':''}),VoteSandbox(),'Rules',pd.DataFrame(),
                    max_retries=0,code_vote=True,code_vote_k=3,code_vote_min=2,
                    code_vote_zero_min=3,code_vote_strategy='chase',code_vote_min_families=2,
                    code_vote_parallel=False)
        agent._probe=lambda *args: {}
        seen=[]
        def call(stage,payload,**kwargs):
            seen.append((stage,payload,kwargs))
            if stage=='chase_plan':
                return '{"steps":["inspect"],"checks":["grain"],"example":""}'
            if stage=='select': return '{"choice":"B","issues":[]}'
            if payload['route_family']=='sql_plan':
                return 'df=sql("SELECT 12 AS x")\nanswer(\'number\',12)'
            return "answer('number',%d)" % (13 if payload['strategy_instruction'].startswith('Decompose') else 12)
        log={'events':[]}
        result=agent._code_vote_path(QUESTION,{},call,log,time.monotonic())
        self.assertEqual(result,{'type':'number','answer':12})
        self.assertEqual(len([x for x in seen if x[0]=='chase_plan']),0)
        self.assertTrue(all(x[1].get('planning_mode')=='inline_comments_or_ctes' for x in seen if x[0]=='code'))
        self.assertEqual(log['code_vote']['selector_shadow']['choice'],'B')
        self.assertEqual(log['code_vote']['decision'],'release')

    def test_logged_policy_keeps_trusted_fast_and_strict_policy_does_not(self):
        fast={'type':'number','answer':60}; code={'type':'number','answer':999}
        log={'path':'fast+code','fast_answer':fast,'fast_independent_intents_agree':True,
             'selected_intent':{'operation':'sum'},'code_vote_fast_strict':False}
        self.assertEqual(apply_logged_vote_policy(log,code),fast)
        log['code_vote_fast_strict']=True
        self.assertEqual(apply_logged_vote_policy(log,code),code)

    def test_external_vote_can_corroborate_one_program(self):
        answer={'type':'number','answer':5}
        clusters=cluster_vote_answers([{'member':'fast','answer':answer},{'member':'code_0','answer':answer}])
        self.assertEqual(decide_code_vote(clusters,2,3)['decision'],'release')

    def test_two_votes_must_come_from_distinct_route_families_when_required(self):
        answer={'type':'number','answer':5}
        same=cluster_vote_answers([
            {'member':'a','route_family':'pandas','answer':answer},
            {'member':'b','route_family':'pandas','answer':answer}])
        self.assertEqual(decide_code_vote(same,2,3,2)['reason'],'insufficient_route_families')
        cross=cluster_vote_answers([
            {'member':'a','route_family':'pandas','answer':answer},
            {'member':'b','route_family':'sql','answer':answer}])
        self.assertEqual(decide_code_vote(cross,2,3,2)['decision'],'release')

    def test_routes_mode_runs_pandas_sql_and_decomposition(self):
        agent=Agent(RouteLLM(),Profiler({}, {'readme':''}),VoteSandbox(),'Rules',pd.DataFrame(),
                    max_retries=0,code_vote=True,code_vote_k=3,code_vote_min=2,
                    code_vote_zero_min=3,code_vote_strategy='routes',code_vote_min_families=2)
        result,log=agent.solve(QUESTION)
        self.assertEqual(result,{'type':'number','answer':12},log)
        self.assertEqual({p['route_family'] for p in log['code_vote']['programs']},
                         {'pandas_schema','sql_plan','decomposition'})
        self.assertEqual(set(log['code_vote']['clusters'][0]['route_families']),
                         {'pandas_schema','sql_plan','decomposition'})

    def test_single_choice_routes_keep_sampling_configuration(self):
        result,log,llm=solve([12,12,12],code_vote_k=3,code_vote_min=2,
                             code_vote_zero_min=3,code_vote_strategy='routes',
                             code_vote_min_families=2)
        code_calls=[x for x in llm.stages if x[0] in ('code','sql')]
        self.assertEqual(len(code_calls),3,log)
        self.assertTrue(all(x[1]==1 and x[2].get('temperature')==.7 for x in code_calls),code_calls)

    def test_no_verifier_requires_code_vote(self):
        with self.assertRaisesRegex(ValueError,'requires code_vote'):
            Agent(VoteLLM([]),Profiler({}, {'readme':''}),VoteSandbox(),'R',pd.DataFrame(),no_verifier=True)

    def test_intent_units_ignore_diacritics(self):
        period={'start':'2026-01-01','end':'2026-01-31'}
        self.assertTrue(equivalent(Intent('qty_sold',period,unit='cay'),Intent('qty_sold',period,unit='cây')))


class SlowRouteLLM:
    """Thread-safe: the answer depends only on the route in the prompt; every call sleeps."""
    def __init__(self, delay, fail_routes=(), repair_value=12):
        import threading
        self.delay, self.fail_routes, self.repair_value = delay, set(fail_routes), repair_value
        self.lock=threading.Lock(); self.active=0; self.peak=0; self.timeouts=[]
        self.repairing_active=0; self.repair_peak=0

    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        import time
        repair_call='"feedback": {}' not in prompt
        with self.lock:
            self.active+=1; self.peak=max(self.peak,self.active)
            if repair_call:
                self.repairing_active+=1; self.repair_peak=max(self.repair_peak,self.repairing_active)
                self.timeouts.append(timeout)
        try:
            time.sleep(self.delay)
        finally:
            with self.lock:
                self.active-=1
                if repair_call: self.repairing_active-=1
        if stage=='probe': return '{"checks":[]}'
        repairing='"feedback": {}' not in prompt
        route=re.search(r'"vote_strategy": "([a-z_]+)"',prompt).group(1)
        if route in self.fail_routes and not repairing:
            return "print('attempt')\nraise RuntimeError('boom')"
        value=self.repair_value if repairing else 12
        prefix='df=sql("SELECT 1 AS x")\n' if route=='sql_query_plan' else ''
        return prefix+f"print('evidence')\nanswer('number',{value})"


def route_agent(llm, **flags):
    return Agent(llm,Profiler({}, {'readme':''}),VoteSandbox(),'Rules',pd.DataFrame(),
                 code_vote=True,code_vote_k=3,code_vote_min=2,code_vote_zero_min=3,
                 code_vote_strategy='routes',code_vote_min_families=2,**flags)


class ConcurrencyTests(unittest.TestCase):
    def test_routes_are_generated_concurrently(self):
        import time
        llm=SlowRouteLLM(.3)
        began=time.monotonic()
        result,log=route_agent(llm,max_retries=0).solve(QUESTION)
        self.assertEqual(result,{'type':'number','answer':12},log)
        self.assertEqual(llm.peak,3)
        self.assertLess(time.monotonic()-began,.9)  # probe + one concurrent round, not 3 serial calls

    def test_sequential_flag_keeps_serial_generation(self):
        llm=SlowRouteLLM(.05)
        result,log=route_agent(llm,max_retries=0,code_vote_parallel=False).solve(QUESTION)
        self.assertEqual(result['answer'],12,log)
        self.assertEqual(llm.peak,1)

    def test_failed_routes_are_repaired_concurrently_with_capped_timeout(self):
        llm=SlowRouteLLM(.2,fail_routes={'schema_data_first','decomposition'})
        result,log=route_agent(llm,max_retries=1,code_vote_repair_cap=40).solve(QUESTION)
        self.assertEqual(result,{'type':'number','answer':12},log)
        repaired=[p for p in log['code_vote']['programs'] if len(p['attempts'])==2]
        self.assertEqual({p['route_family'] for p in repaired},{'pandas_schema','decomposition'})
        self.assertTrue(llm.timeouts and max(llm.timeouts)<=40,llm.timeouts)
        self.assertEqual(llm.repair_peak,2)  # the two repairs overlap

    def test_repair_cap_is_validated(self):
        with self.assertRaisesRegex(ValueError,'repair_cap'):
            route_agent(SlowRouteLLM(0),code_vote_repair_cap=5)


class FastPathPolicyTests(unittest.TestCase):
    """Under --code_vote the hard fast path keeps the legacy rule unless fast_strict is set."""
    def setUp(self):
        sys.path.insert(0,str(Path(__file__).resolve().parent))

    def run_hard_fast(self, code_value, **flags):
        from unittest.mock import Mock
        from test_fast_path import FixedLLM, RULES, TABLES
        from datamate.semantic import build_views
        intent=Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'})
        llm=FixedLLM(intent,code_answer=code_value)
        box=Mock()
        box.run.return_value=({'answer':None,'error':'RuntimeError: boom','stdout':''} if code_value is None else
                              {'answer':{'type':'number','answer':code_value},'error':None,'stdout':''})
        agent=Agent(llm,Profiler(TABLES,{'readme':''}),box,RULES,pd.DataFrame(),views=build_views(TABLES,{}),
                    code_vote=True,code_vote_k=2,code_vote_min=2,code_vote_zero_min=2,code_vote_strategy='sampling',
                    code_vote_parallel=False,max_retries=0,**flags)
        agent_solve=agent.solve
        import datamate.agent as agent_module
        original=agent_module.classify
        agent_module.classify=lambda q:{**original(q),'difficulty':'hard'}
        try:
            return agent_solve({'question':'doanh thu tháng 1/2026','as_of_date':'2026-01-31'})
        finally:
            agent_module.classify=original

    def test_legacy_rule_releases_trusted_fast_answer_without_code_votes(self):
        result,log=self.run_hard_fast(None)
        self.assertEqual(log['path'],'fast+code')
        self.assertEqual(result,log['fast_answer'],log)

    def test_strict_rule_abstains_without_code_votes(self):
        result,log=self.run_hard_fast(None,code_vote_fast_strict=True)
        self.assertEqual(result['type'],'abstain',log)


if __name__=='__main__':
    unittest.main()

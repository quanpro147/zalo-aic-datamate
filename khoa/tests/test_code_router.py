"""Regression tests for the code-only router and malformed reviewer isolation."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.profiler import Profiler
from datamate.contracts import validate_review


class RoutingBudgetTests(unittest.TestCase):
    def solve(self, reviews, retries=1, errors=0):
        class LLM:
            def __init__(self):
                self.calls = []
                self.iterator = iter(reviews)
            def complete(self, role, system, prompt, stage='', timeout=120):
                payload = json.loads(prompt.rsplit('\n', 1)[-1])
                self.calls.append((stage, payload))
                if stage in ('code', 'candidate_b'):
                    return "answer('number',12)"
                if stage == 'verify':
                    return next(self.iterator, '{"verdict":"ok","issues":[],"confidence":0.9}')
                if stage == 'select':
                    return '{"choice":"A","issues":[]}'
                raise AssertionError(stage)
        llm = LLM()
        sandbox = Mock()
        def run(code, *a, **k):
            if sum(stage=='code' for stage,_ in llm.calls) <= errors:
                return {'answer': None, 'stdout': '', 'error': 'KeyError: column'}
            return {'answer': {'type':'number','answer': 12}, 'stdout':'evidence', 'error':None}
        sandbox.run.side_effect = run
        agent = Agent(llm, Profiler({}, {'readme':''}), sandbox, 'rules', pd.DataFrame(), max_retries=retries)
        result, log = agent.solve({'question':'doanh thu tháng này','as_of_date':'2026-01-30'})
        return result, log, llm.calls

    def stages(self, calls):
        return [stage for stage, _ in calls]

    def test_ok_on_first_answer_uses_one_code_and_one_verify(self):
        result, log, calls = self.solve([])
        self.assertEqual(result, {'type':'number','answer':12})
        self.assertEqual(self.stages(calls), ['code','verify'])

    def test_fix_allows_one_repair_accepted_without_second_verify(self):
        fix = '{"verdict":"fix","issues":["Wrong filter"],"confidence":0.2}'
        result, log, calls = self.solve([fix, fix])
        self.assertEqual(self.stages(calls), ['code','verify','code'])
        self.assertEqual(result, {'type':'number','answer':12})
        self.assertEqual(log['code_candidates'][0]['review']['verdict'], 'repaired')
        self.assertEqual(calls[2][1]['feedback']['review']['issues'], ['Wrong filter'])
        for stage, payload in calls:
            self.assertNotIn(stage, ('plan','plan_verify','candidate_b','select'))
            self.assertNotIn('plan', payload)

    def test_no_answer_after_second_attempt_is_no_result(self):
        result, log, calls = self.solve([], errors=2)
        self.assertEqual(result['type'], 'abstain')
        self.assertEqual(self.stages(calls), ['code','code'])
        self.assertEqual(log['code_fallback'], 'No result after code attempts')

    def test_runtime_error_then_rejected_answer_is_no_result(self):
        fix = '{"verdict":"fix","issues":["Wrong filter"],"confidence":0.2}'
        result, log, calls = self.solve([fix], errors=1)
        self.assertEqual(self.stages(calls), ['code','code','verify'])
        self.assertEqual(result['type'], 'abstain')

    def test_unusable_verifier_output_is_not_retried_and_gives_no_result(self):
        cut = '{"verdict":"fix","issues":["unfinished'
        result, log, calls = self.solve([cut, cut])
        self.assertEqual(self.stages(calls), ['code','verify'])
        self.assertEqual(result['type'], 'abstain')
        self.assertEqual(log['code_fallback'], 'Verifier output unusable')

    def test_valid_json_with_length_finish_reason_is_unreviewed(self):
        agent = Agent(Mock(), Profiler({}, {'readme':''}), Mock(), '', pd.DataFrame())
        log = {'events':[]}
        def call(*args):
            log['events'].append({'llm_info':{'finish_reason':'length'}})
            return '{"verdict":"fix","issues":[],"confidence":0}'
        review = agent._review('verify', {}, call, log)
        self.assertEqual(review['verdict'], 'unreviewed')
        self.assertEqual(len(log['events']), 3)

    def test_issue_limits_are_enforced_locally(self):
        for issues in [['x'*201], ['a','b','c']]:
            with self.assertRaises(ValueError):
                validate_review('verify', {'verdict':'ok','issues':issues,'confidence':1})


if __name__ == '__main__':
    unittest.main()

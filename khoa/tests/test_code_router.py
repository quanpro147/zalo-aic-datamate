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
    def solve(self, reviews, b_value=12, retries=5):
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
        sandbox.run.side_effect = lambda code, *a, **k: {'answer': {'type':'number','answer': b_value if len([c for c in llm.calls if c[0]=='candidate_b']) else 12}, 'stdout':'evidence', 'error':None}
        agent = Agent(llm, Profiler({}, {'readme':''}), sandbox, 'rules', pd.DataFrame(), max_retries=retries)
        result, log = agent.solve({'question':'doanh thu tháng này','as_of_date':'2026-01-30'})
        return result, log, llm.calls

    def test_two_verifier_repairs_maximum_and_no_plan_payload(self):
        fix = '{"verdict":"fix","issues":["Wrong filter"],"confidence":0.2}'
        result, log, calls = self.solve([fix]*6)
        self.assertEqual(log['verifier_repairs'], 2)
        self.assertEqual(sum(stage=='code' for stage, _ in calls), 3)
        self.assertLessEqual(log['code_attempts'], 6)
        for stage, payload in calls:
            self.assertNotIn(stage, ('plan','plan_verify'))
            self.assertNotIn('plan', payload)

    def test_unreviewed_needs_independent_agreement(self):
        cut = '{"verdict":"fix","issues":["unfinished'
        result, log, calls = self.solve([cut, cut])
        self.assertEqual(log['verifier_repairs'], 0)
        self.assertEqual(result, {'type':'number','answer':12})
        self.assertEqual(log['corroboration'], 'independent_code')
        self.assertEqual(sum(stage=='code' for stage,_ in calls), 1)
        result, log, _ = self.solve([cut, cut], b_value=13)
        self.assertEqual(result['type'], 'abstain')
        result, log, _ = self.solve([cut, cut], retries=0)
        self.assertEqual(result['type'], 'abstain')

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

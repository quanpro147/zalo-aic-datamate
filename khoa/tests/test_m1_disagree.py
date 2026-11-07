"""M1: code arbitrates fast-path intent disagreement; zero_guard on pure code-path answers."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datamate.agent import Agent, zero_like
from datamate.profiler import Profiler
from datamate.semantic import build_views
from test_fast_path import FixedLLM, RULES, TABLES
from datamate.metrics import Intent


def make_agent(llm, answer=60, error=None, **flags):
    box = Mock()
    box.run.return_value = {'answer': None if error else {'type': 'number', 'answer': answer}, 'error': error,
                            'stdout': 'sum=' + str(answer)}
    return Agent(llm, Profiler(TABLES, {'readme': ''}), box, RULES, pd.DataFrame(),
                 views=build_views(TABLES, {}), **flags)


QUESTION = {'question': 'doanh thu tháng 1/2026', 'as_of_date': '2026-01-31'}
ORDER_COUNT = Intent('order_count', {'start': '2026-01-01', 'end': '2026-01-31'})  # LLM disagrees: 2 orders vs revenue 60


class DisagreementTests(unittest.TestCase):
    def solve(self, code_answer, error=None, **flags):
        llm = FixedLLM(ORDER_COUNT, choice='rules', code_answer=code_answer)
        flags = {'fast_disagree': 'code', 'repair_policy': 'fallback', **flags}
        return make_agent(llm, answer=code_answer, error=error, **flags).solve(QUESTION)

    def test_release_policy_keeps_selected_intent_without_code(self):
        result, log = self.solve(999, fast_disagree='release')
        self.assertEqual(result['answer'], 60, log)
        self.assertNotIn('fast_disagree', log)

    def test_code_corroborating_rules_intent_releases_it(self):
        result, log = self.solve(60)
        self.assertEqual(result['answer'], 60, log)
        self.assertEqual(log['fast_disagree']['resolution'], 'corroborated_rules')
        self.assertEqual(log['path'], 'fast+code')

    def test_code_corroborating_llm_intent_overrides_selector(self):
        result, log = self.solve(2)
        self.assertEqual(result['answer'], 2, log)
        self.assertEqual(log['fast_disagree']['resolution'], 'corroborated_llm')

    def test_code_matching_neither_abstains_and_logs_candidates(self):
        result, log = self.solve(999)
        self.assertEqual(result['type'], 'abstain', log)
        record = log['fast_disagree']
        self.assertEqual(record['resolution'], 'code_conflict')
        self.assertEqual(record['selected']['answer'], 60)
        self.assertEqual(record['code']['answer'], 999)
        self.assertEqual(set(record['candidates']), {'rules', 'llm'})

    def test_no_code_answer_abstains(self):
        result, log = self.solve(None, error='KeyError: x')
        self.assertEqual(result['type'], 'abstain', log)
        self.assertEqual(log['fast_disagree']['resolution'], 'no_code')

    def test_no_verifier_turns_both_intents_into_vote_inputs(self):
        llm=FixedLLM(ORDER_COUNT,choice='rules',code_answer=60)
        result,log=make_agent(llm,answer=60,code_vote=True,no_verifier=True,
                              code_vote_k=4,code_vote_min=2,code_vote_zero_min=3).solve(QUESTION)
        self.assertEqual(result['answer'],60,log)
        self.assertNotIn('intent_verify',llm.stages)
        self.assertEqual({x['member'] for x in log['code_vote']['external_votes']},
                         {'intent_rules','intent_llm'})
        self.assertEqual(log['fast_disagree']['resolution'],'corroborated_rules')


class ZeroGuardTests(unittest.TestCase):
    QUESTION = {'question': 'tồn kho cuối ngày 31/01/2026 là bao nhiêu', 'as_of_date': '2026-01-31'}  # pure code path

    def test_zero_without_ok_abstains(self):
        llm = FixedLLM(ORDER_COUNT, code_answer=0, broken=True)  # unusable review: fallback would release
        result, log = make_agent(llm, answer=0, repair_policy='fallback', zero_guard=True).solve(self.QUESTION)
        self.assertEqual(log['path'], 'code')
        self.assertEqual(result['type'], 'abstain', log)
        self.assertEqual(log['code_fallback'], 'Zero/empty answer without verifier ok')

    def test_zero_with_ok_is_released_and_guard_off_releases(self):
        result, log = make_agent(FixedLLM(ORDER_COUNT, code_answer=0), answer=0, repair_policy='fallback',
                                 zero_guard=True).solve(self.QUESTION)
        self.assertEqual(result['answer'], 0, log)
        result, log = make_agent(FixedLLM(ORDER_COUNT, code_answer=0, broken=True), answer=0,
                                 repair_policy='fallback').solve(self.QUESTION)
        self.assertEqual(result['answer'], 0, log)

    def test_zero_like(self):
        self.assertTrue(zero_like({'type': 'number', 'answer': 0}))
        self.assertTrue(zero_like({'type': 'list', 'answer': [0, 0]}))
        self.assertTrue(zero_like({'type': 'table', 'answer': {'columns': ['a'], 'rows': []}}))
        self.assertFalse(zero_like({'type': 'list', 'answer': ['A']}))
        self.assertFalse(zero_like({'type': 'number', 'answer': 3}))


if __name__ == '__main__':
    unittest.main()

"""M0 ablation flags: repair acceptance policy and thinking on the first code attempt."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd

from datamate.agent import Agent
from datamate.llm import LocalLLM
from datamate.profiler import Profiler


class AlwaysFixLLM:
    """Every review asks for a fix; code always runs and answers 12."""
    def __init__(self):
        self.stages = []
    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        self.stages.append(stage)
        if stage == 'code': return "print('evidence')\nanswer('number',12)"
        if stage == 'verify': return '{"verdict":"fix","issues":["wrong filter"],"confidence":0.2}'
        return '{"choice":"A","issues":["ok"]}'


class RecordingLocalLLM(LocalLLM):
    """LocalLLM type (so Agent sends thinking options) without any network call."""
    def __init__(self):
        super().__init__('http://127.0.0.1:9/v1', 'http://127.0.0.1:9/v1')
        self.code_options = []
    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        if stage == 'code':
            self.code_options.append(options)
            return "print('evidence')\nanswer('number',12)"
        if stage == 'verify': return '{"verdict":"ok","issues":[],"confidence":0.9}'
        return '{"choice":"A","issues":["ok"]}'
    def last_call_info(self):
        return None


class FakeSandbox:
    def run(self, code, as_of, timeout=20, **kwargs):
        return {'answer': {'type': 'number', 'answer': 12}, 'error': None, 'stdout': 'rows=2'}


class RepairBreaksSandbox:
    """First program answers 12 with heavy evidence; every later program crashes."""
    def __init__(self): self.calls = 0
    def run(self, code, as_of, timeout=20, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {'answer': {'type': 'number', 'answer': 12}, 'error': None, 'stdout': 'rows=2',
                    'independent_evidence': {'facts': ['x' * 5000]}, 'helper_trace': [{'helper': 't'}]}
        return {'answer': None, 'error': 'KeyError: col', 'stdout': ''}


class UnusableReviewLLM(AlwaysFixLLM):
    def complete(self, role, system, prompt, stage='', timeout=120, **options):
        self.stages.append(stage)
        if stage == 'verify': return 'not json'
        return super().complete(role, system, prompt, stage, timeout, **options)


def solve(llm, sandbox=None, **flags):
    agent = Agent(llm, Profiler({}, {'readme': ''}), sandbox or FakeSandbox(), 'Rules', pd.DataFrame(), max_retries=1, **flags)
    return agent.solve({'question': 'tổng công nợ đến hôm nay', 'as_of_date': '2026-01-30'})


class RepairPolicyTests(unittest.TestCase):
    def test_cli_default_policy_is_fallback(self):
        # Agent keeps the v7 library default for its unit tests; run.py/workflow ship v8.
        root = Path(__file__).resolve().parents[1]
        self.assertIn("choices=['verify','accept','fallback'],default='fallback'", (root / 'run.py').read_text(encoding='utf-8'))
        self.assertIn("default='fallback')", (root / 'colab_public_workflow.py').read_text(encoding='utf-8'))

    def test_v7_verify_requires_ok_on_repair(self):
        llm = AlwaysFixLLM(); result, log = solve(llm, repair_policy='verify')
        self.assertEqual(result['type'], 'abstain', log)
        self.assertEqual(llm.stages.count('verify'), 2)

    def test_accept_policy_takes_executed_repair_after_one_verify(self):
        llm = AlwaysFixLLM(); result, log = solve(llm, repair_policy='accept')
        self.assertEqual(result['answer'], 12, log)
        self.assertEqual(llm.stages.count('verify'), 1)
        self.assertEqual(llm.stages.count('code'), 2)
        self.assertEqual(log['code_candidates'][0]['review']['verdict'], 'repaired')

    def test_unknown_policy_rejected(self):
        with self.assertRaises(ValueError):
            Agent(AlwaysFixLLM(), Profiler({}, {'readme': ''}), FakeSandbox(), 'R', pd.DataFrame(), repair_policy='x')


class FallbackPolicyTests(unittest.TestCase):
    def test_fallback_accepts_executed_repair_without_second_verify(self):
        llm = AlwaysFixLLM(); result, log = solve(llm, repair_policy='fallback')
        self.assertEqual(result['answer'], 12, log)
        self.assertEqual(llm.stages.count('verify'), 1)
        self.assertEqual(log['code_candidates'][0]['attempt'], 2)

    def test_fallback_keeps_reviewed_answer_when_repair_crashes(self):
        llm = AlwaysFixLLM(); result, log = solve(llm, RepairBreaksSandbox(), repair_policy='fallback')
        self.assertEqual(result['answer'], 12, log)
        kept = log['code_candidates'][0]
        self.assertEqual((kept['attempt'], kept['review']['verdict']), (1, 'fix'))
        self.assertIn('kept_after', kept['review'])

    def test_accept_and_verify_still_abstain_when_repair_crashes(self):
        for policy in ('accept', 'verify'):
            result, log = solve(AlwaysFixLLM(), RepairBreaksSandbox(), repair_policy=policy)
            self.assertEqual(result['type'], 'abstain', (policy, log))

    def test_fallback_unusable_review_does_not_block(self):
        result, log = solve(UnusableReviewLLM(), repair_policy='fallback')
        self.assertEqual(result['answer'], 12, log)
        result, log = solve(UnusableReviewLLM(), repair_policy='verify')
        self.assertEqual(result['type'], 'abstain', log)

    def test_repair_payload_omits_verifier_only_evidence(self):
        result, log = solve(AlwaysFixLLM(), RepairBreaksSandbox(), repair_policy='fallback')
        repair = [e for e in log['events'] if e.get('stage') == 'code'][1]
        feedback = repair['payload']['feedback']
        self.assertEqual(feedback['review']['verdict'], 'fix')
        self.assertNotIn('independent_evidence', feedback['execution'])
        self.assertNotIn('helper_trace', feedback['execution'])
        self.assertEqual(feedback['execution']['answer']['answer'], 12)


class FirstCodeThinkingTests(unittest.TestCase):
    def test_default_first_attempt_is_non_thinking(self):
        llm = RecordingLocalLLM(); solve(llm)
        self.assertFalse(llm.code_options[0]['thinking'])

    def test_flag_enables_thinking_on_first_attempt(self):
        llm = RecordingLocalLLM(); result, log = solve(llm, first_code_thinking=True)
        self.assertTrue(llm.code_options[0]['thinking'], log)
        self.assertEqual(result['answer'], 12, log)


if __name__ == '__main__':
    unittest.main()

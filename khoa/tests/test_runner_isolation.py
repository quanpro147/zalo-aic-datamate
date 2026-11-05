"""P0: every question yields a valid prediction and keeps its own traceback; no batch cascade."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
from datamate.agent import Agent
from datamate.profiler import Profiler
from datamate.llm import ModelServerError
from evaluate import validate_prediction


class ScriptedLLM:
    """Answers every stage; `fail` maps a stage to the exception raised there."""
    def __init__(self, fail=None):
        self.fail = fail or {}
    def complete(self, role, system, prompt, stage='', timeout=300):
        if stage in self.fail: raise self.fail[stage]
        if stage == 'probe': return '{"checks":[]}'
        if stage == 'code': return "answer('number',12)"
        return '{"verdict":"ok","issues":[],"confidence":0.9}'


def agent(llm, run_result=None, run_error=None, profiler=None):
    box = mock.Mock()
    if run_error: box.run.side_effect = run_error
    else: box.run.return_value = run_result or {'answer': {'type': 'number', 'answer': 12}, 'error': None}
    tables = {'t': pd.DataFrame({'order_id': ['A', 'B'], 'amount': [1, 2]})}
    return Agent(llm, profiler or Profiler(tables, {'readme': ''}), box, 'Use provided data.', pd.DataFrame())


class AgentNeverReturnsNone(unittest.TestCase):
    question = {'id': 'q1', 'question': 'tồn kho lô hàng', 'as_of_date': '2026-01-03'}

    def check_failed(self, result, log, stage=None):
        self.assertIsInstance(result, dict)
        self.assertTrue(validate_prediction(result), result)
        self.assertEqual(result['type'], 'abstain')
        self.assertIn('Traceback', log['traceback'])
        self.assertNotIn('infrastructure_error', log)
        if stage: self.assertEqual(log['error_stage'], stage)

    def test_code_call_timeout_after_fast_declines(self):
        result, log = agent(ScriptedLLM({'code': TimeoutError('synthetic code timeout')})).solve(self.question)
        self.assertEqual(result['type'],'abstain')
        self.assertEqual(log['code_attempts'],2)
        self.assertEqual(len(log['generation_errors']),2)
        for failure in log['generation_errors']:
            self.assertEqual(failure['stage'],'code')
            self.assertIn('Traceback',failure['traceback'])
            self.assertIn('synthetic code timeout',failure['error'])

    def test_context_execution_review_failures(self):
        profiler = mock.Mock(tables={'t': pd.DataFrame()})
        profiler.context.side_effect = KeyError('broken catalog')
        cases = [(agent(ScriptedLLM(), profiler=profiler), None, 'context'),
                 (agent(ScriptedLLM(), run_error=OSError('worker died')), 'code', 'code'),
                 (agent(ScriptedLLM({'verify': RuntimeError('bad review')})), 'verify', 'code')]
        for instance, stage, phase in cases:
            with self.subTest(phase=phase, stage=stage):
                result, log = instance.solve(self.question)
                self.check_failed(result, log, stage)
                self.assertEqual(log['error_phase'], phase)

    def test_invalid_executed_answer_becomes_logged_abstain(self):
        bad = {'answer': {'type': 'number', 'answer': 'twelve'}, 'error': None}
        result, log = agent(ScriptedLLM(), run_result=bad).solve(self.question)
        self.assertEqual(result['type'], 'abstain')
        self.assertIn('twelve', log['invalid_prediction'])

    def test_model_failure_stays_infrastructure_error(self):
        result, log = agent(ScriptedLLM({'probe': ModelServerError('service dead')})).solve(self.question)
        self.assertTrue(log['infrastructure_error'])
        self.assertTrue(validate_prediction(result))


class RunnerIsolation(unittest.TestCase):
    def split(self, root, questions):
        for business in {q['business_id'] for q in questions}:
            path = root/'data'/business; path.mkdir(parents=True)
            (path/'sales.csv').write_text('order_id,amount\nA,10\nB,20\n', encoding='utf-8')
        (root/'questions.jsonl').write_text(''.join(json.dumps(q)+'\n' for q in questions), encoding='utf-8')
        (root/'rulebook.md').write_text('Use provided data.', encoding='utf-8')
        (root/'calendar.csv').write_text('date\n2026-01-01\n', encoding='utf-8')

    def run_main(self, root, solve, load=None):
        class FakeAgent:
            def __init__(self, *args, **kwargs): self.time_budget = 300
            def solve(self, q): return solve(q)
        out = root/'out/submission.jsonl'
        patches = [mock.patch.object(run, 'Agent', FakeAgent), mock.patch.object(run, 'Sandbox', mock.Mock())]
        if load: patches.append(mock.patch.object(run, 'load_business', side_effect=load))
        argv = ['run.py', '--split_dir', str(root), '--out', str(out), '--backend', 'mock', '--concurrency', '2']
        with mock.patch.object(sys, 'argv', argv):
            for p in patches: p.start()
            try: run.main()
            finally:
                for p in reversed(patches): p.stop()
        rows = [json.loads(line) for line in out.read_text(encoding='utf-8').splitlines()]
        logs = {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (out.parent/'logs').glob('*.json')}
        return rows, logs

    def test_middle_failure_keeps_neighbours_and_other_business(self):
        questions = [{'id': f'a{i}', 'business_id': 'shop_a', 'question': 'x', 'as_of_date': '2026-01-02'} for i in range(3)]
        questions += [{'id': 'b0', 'business_id': 'shop_b', 'question': 'x', 'as_of_date': '2026-01-02'}]
        def solve(q):
            if q['id'] == 'a1': raise RuntimeError('unexpected bug')
            if q['id'] == 'b0': return None, {'question': q}
            return {'type': 'number', 'answer': 7}, {'question': q}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.split(root, questions)
            rows, logs = self.run_main(root, solve)
        self.assertEqual(sorted(r['id'] for r in rows), ['a0', 'a1', 'a2', 'b0'])
        by_id = {r['id']: r for r in rows}
        self.assertEqual(by_id['a0']['answer'], 7)
        self.assertEqual(by_id['a2']['answer'], 7)
        self.assertEqual(by_id['a1']['type'], 'abstain')
        self.assertEqual(logs['a1']['error_stage'], 'question')
        self.assertIn('unexpected bug', logs['a1']['traceback'])
        self.assertNotIn('error', logs['a2'])
        self.assertEqual((by_id['b0']['type'], logs['b0']['format_error']), ('abstain', True))

    def test_business_init_failure_is_labelled_and_isolated(self):
        questions = [{'id': 'a0', 'business_id': 'shop_a', 'question': 'x', 'as_of_date': '2026-01-02'},
                     {'id': 'b0', 'business_id': 'shop_b', 'question': 'x', 'as_of_date': '2026-01-02'},
                     {'id': 'b1', 'business_id': 'shop_b', 'question': 'x', 'as_of_date': '2026-01-02'}]
        from datamate.loader import load_business
        def load(path):
            if path.name == 'shop_b': raise ValueError('corrupt workbook')
            return load_business(path)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.split(root, questions)
            rows, logs = self.run_main(root, lambda q: ({'type': 'number', 'answer': 7}, {'question': q}), load)
        self.assertEqual(len(rows), 3)
        self.assertEqual({r['id']: r['type'] for r in rows}, {'a0': 'number', 'b0': 'abstain', 'b1': 'abstain'})
        for qid in ('b0', 'b1'):
            self.assertEqual(logs[qid]['error_stage'], 'business_init')
            self.assertIn('corrupt workbook', logs[qid]['traceback'])
        self.assertEqual(logs['b1']['question']['id'], 'b1')


if __name__ == '__main__':
    unittest.main()

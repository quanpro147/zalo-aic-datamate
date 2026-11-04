import json
from pathlib import Path
import tempfile
import unittest

from prepare_submission import prepare


class PrepareSubmissionTests(unittest.TestCase):
    def write_jsonl(self, path, rows):
        path.write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in rows), encoding='utf-8')

    def test_orders_canonicalizes_and_writes_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); questions = root / 'questions.jsonl'; raw = root / 'raw.jsonl'
            out = root / 'submission.jsonl'
            self.write_jsonl(questions, [{'id': 'q2'}, {'id': 'q1'}])
            self.write_jsonl(raw, [
                {'id': 'q1', 'type': 'abstain', 'answer': 123, 'debug': 'drop'},
                {'id': 'q2', 'type': 'number', 'answer': 7, 'debug': 'drop'},
            ])
            receipt = prepare(questions, raw, out, expected_questions=2)
            rows = [json.loads(x) for x in out.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(rows, [{'id': 'q2', 'type': 'number', 'answer': 7},
                                    {'id': 'q1', 'type': 'abstain'}])
            self.assertEqual(receipt['questions'], 2)
            self.assertFalse(receipt['gold_read'])
            self.assertTrue((root / 'submission_manifest.json').exists())

    def test_rejects_missing_duplicate_extra_and_nan(self):
        cases = [
            ([{'id': 'q1', 'type': 'number', 'answer': 1}], 'missing'),
            ([{'id': 'q1', 'type': 'number', 'answer': 1},
              {'id': 'q1', 'type': 'number', 'answer': 1}], 'Duplicate'),
            ([{'id': 'q1', 'type': 'number', 'answer': 1},
              {'id': 'qx', 'type': 'number', 'answer': 1}], 'mismatch'),
            ([{'id': 'q1', 'type': 'number', 'answer': float('nan')},
              {'id': 'q2', 'type': 'abstain'}], 'invalid'),
        ]
        for rows, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); questions = root / 'questions.jsonl'; raw = root / 'raw.jsonl'
                self.write_jsonl(questions, [{'id': 'q1'}, {'id': 'q2'}]); self.write_jsonl(raw, rows)
                with self.assertRaisesRegex(ValueError, message):
                    prepare(questions, raw, root / 'submission.jsonl', expected_questions=2)

    def test_rejects_wrong_expected_question_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); questions = root / 'questions.jsonl'; raw = root / 'raw.jsonl'
            self.write_jsonl(questions, [{'id': 'q1'}]); self.write_jsonl(raw, [{'id': 'q1', 'type': 'abstain'}])
            with self.assertRaisesRegex(ValueError, 'Expected 1000'):
                prepare(questions, raw, root / 'submission.jsonl', expected_questions=1000)


if __name__ == '__main__':
    unittest.main()

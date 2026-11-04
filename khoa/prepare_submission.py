"""Validate and atomically create the exact JSONL file uploaded to the portal.

This is deliberately label-free: it reads questions and predictions only, never answers.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime
import hashlib
import json
import os
from pathlib import Path

from evaluate import read_jsonl, validate_prediction


ANSWER_TYPES = {'number', 'percent', 'string', 'date', 'boolean', 'list', 'table'}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_prediction(row: dict) -> dict:
    """Keep only fields allowed in a submission and validate the resulting record."""
    if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']:
        raise ValueError('Every prediction needs a non-empty string id')
    result = {'id': row['id'], 'type': row.get('type')}
    if result['type'] in ANSWER_TYPES:
        if 'answer' not in row:
            raise ValueError(f"{row['id']}: type {result['type']} requires answer")
        result['answer'] = row['answer']
    elif result['type'] == 'unanswerable':
        if isinstance(row.get('reason'), str) and row['reason']:
            result['reason'] = row['reason']
    elif result['type'] == 'abstain':
        pass
    else:
        raise ValueError(f"{row['id']}: unsupported type {result['type']!r}")
    if not validate_prediction(result):
        raise ValueError(f"{row['id']}: invalid prediction payload")
    return result


def prepare(questions_path: Path, predictions_path: Path, output_path: Path,
            expected_questions: int | None = None) -> dict:
    questions = read_jsonl(questions_path)
    question_ids = [row.get('id') for row in questions]
    if any(not isinstance(x, str) or not x for x in question_ids):
        raise ValueError('Every question needs a non-empty string id')
    if len(question_ids) != len(set(question_ids)):
        raise ValueError('Duplicate question IDs')
    if expected_questions is not None and len(question_ids) != expected_questions:
        raise ValueError(f'Expected {expected_questions} questions, found {len(question_ids)}')

    predictions = {}
    for raw in read_jsonl(predictions_path):
        row = canonical_prediction(raw)
        if row['id'] in predictions:
            raise ValueError('Duplicate prediction ID: ' + row['id'])
        predictions[row['id']] = row
    missing = [qid for qid in question_ids if qid not in predictions]
    extra = sorted(set(predictions) - set(question_ids))
    if missing or extra:
        raise ValueError(f'Prediction ID mismatch: missing={len(missing)}, extra={len(extra)}')

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = output_path.with_name(output_path.name + '.tmp')
    digest = hashlib.sha256()
    counts = Counter()
    with temp.open('wb') as handle:
        for qid in question_ids:
            row = predictions[qid]
            line = (json.dumps(row, ensure_ascii=False, allow_nan=False,
                               separators=(',', ':')) + '\n').encode('utf-8')
            handle.write(line)
            digest.update(line)
            counts[row['type']] += 1
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(output_path)

    receipt = {
        'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'questions': len(question_ids),
        'predictions': len(predictions),
        'missing': 0,
        'extra': 0,
        'types': dict(sorted(counts.items())),
        'questions_sha256': sha256(questions_path),
        'working_predictions_sha256': sha256(predictions_path),
        'submission_sha256': digest.hexdigest(),
        'submission_file': output_path.name,
        'encoding': 'UTF-8 without BOM',
        'one_json_object_per_line': True,
        'gold_read': False,
    }
    receipt_path = output_path.with_name('submission_manifest.json')
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--questions', required=True, type=Path)
    parser.add_argument('--predictions', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--expected_questions', type=int)
    args = parser.parse_args()
    receipt = prepare(args.questions, args.predictions, args.out, args.expected_questions)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

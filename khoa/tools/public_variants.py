"""Derive policy-variant submissions from ONE finished run, using only its logs (no gold).

Each variant changes a set of rows relative to `base`, so a portal score difference measures
exactly those rows: delta_PA * n = (wrong removed - correct removed) for answer->abstain rows,
or (correct added - wrong added) for abstain->answer rows.

Variants:
  base                   the run's submission unchanged
  zero_guard             code-path 0 / empty / all-zero answers NOT reviewed 'ok' -> abstain
  fast_agree             zero_guard + fast answers whose rule and LLM intents disagree -> abstain
  disagree_release_fast  M1 runs: abstains from unresolved intent disagreement -> selected fast answer
  disagree_release_code  M1 runs: abstains where code matched neither intent -> code answer

Usage: python khoa/tools/public_variants.py --run_dir RUN --out_dir DIR [--split_dir SPLIT_WITH_ANSWERS]
--split_dir (dev only) also scores every variant offline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import read_jsonl, validate_prediction  # noqa: E402
from datamate.agent import decide_code_vote  # noqa: E402


def zero_like(row: dict) -> bool:
    value = row.get('answer')
    if row.get('type') in ('number', 'percent'):
        return value == 0
    if row.get('type') == 'list':
        return value == [] or (isinstance(value, list) and all(v == 0 for v in value))
    if row.get('type') == 'table' and isinstance(value, dict):
        return not value.get('rows')
    return False


def accepted_verdict(log: dict):
    candidates = log.get('code_candidates') or []
    return ((candidates[0].get('review') or {}).get('verdict')) if candidates else None


def zero_guard(row: dict, log: dict) -> bool:
    return (row.get('type') != 'abstain' and log.get('path') == 'code' and zero_like(row)
            and accepted_verdict(log) != 'ok')


def fast_disagree(row: dict, log: dict) -> bool:
    return (row.get('type') != 'abstain' and str(log.get('path', '')).startswith('fast')
            and log.get('fast_independent_intents_agree') is False)


def to_abstain(*rules):
    def apply(row, log):
        hit = next((rule.__name__ for rule in rules if rule(row, log)), None)
        return (hit, {'id': row['id'], 'type': 'abstain'}) if hit else (None, row)
    return apply


def release(resolutions, key):
    def apply(row, log):
        record = log.get('fast_disagree') or {}
        answer = record.get(key)
        if row.get('type') == 'abstain' and record.get('resolution') in resolutions and answer and answer.get('type') != 'abstain':
            return 'release_' + key, {'id': row['id'], **{k: v for k, v in answer.items() if k != 'id'}}
        return None, row
    return apply


def tighten_vote(min_votes, zero_min_votes):
    """Reapply a stricter abstention-only threshold from a v10 log."""
    def apply(row, log):
        record=log.get('code_vote') or {}
        if row.get('type')=='abstain' or not record.get('clusters'):
            return None,row
        decision=decide_code_vote(record['clusters'],min_votes,zero_min_votes,
                                  record.get('min_route_families',1))
        if decision['decision']=='abstain':
            return f'vote_min{min_votes}_zero{zero_min_votes}',{'id':row['id'],'type':'abstain'}
        return None,row
    return apply


VARIANTS = {'base': to_abstain(), 'zero_guard': to_abstain(zero_guard), 'fast_agree': to_abstain(zero_guard, fast_disagree),
            'disagree_release_fast': release(('no_code', 'code_conflict'), 'selected'),
            'disagree_release_code': release(('code_conflict',), 'code'),
            'vote_min3': tighten_vote(3,3), 'vote_zero4': tighten_vote(2,4)}


def load_logs(run_dir: Path) -> dict:
    logs = {}
    for path in (run_dir / 'logs').glob('*.json'):
        log = json.loads(path.read_text(encoding='utf-8'))
        logs[log.get('id') or (log.get('question') or {}).get('id') or path.stem] = log
    return logs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run_dir', required=True, type=Path)
    parser.add_argument('--out_dir', required=True, type=Path)
    parser.add_argument('--split_dir', type=Path, help='Dev split with answers.jsonl, for offline scoring only')
    args = parser.parse_args()
    rows = read_jsonl(args.run_dir / 'submission.jsonl')
    logs = load_logs(args.run_dir)
    missing = [r['id'] for r in rows if r['id'] not in logs]
    if missing: raise SystemExit(f'{len(missing)} predictions without a log, e.g. {missing[:3]}')
    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary = {'run_dir': str(args.run_dir), 'questions': len(rows), 'variants': {}}
    scorer = None
    if args.split_dir:
        from evaluate import evaluate
        gold = read_jsonl(args.split_dir / 'answers.jsonl'); questions = read_jsonl(args.split_dir / 'questions.jsonl')
        scorer = lambda preds: evaluate(gold, preds, questions)['metrics']['all']
    for name, apply in VARIANTS.items():
        out, changed = [], {}
        for row in rows:
            hit, row = apply(row, logs[row['id']])
            if hit: changed.setdefault(hit, []).append(row['id'])
            assert validate_prediction(row), row
            out.append(row)
        text = ''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in out)
        path = args.out_dir / f'submission_{name}.jsonl'
        path.write_text(text, encoding='utf-8')
        info = {'file': path.name, 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                'abstain': sum(r['type'] == 'abstain' for r in out),
                'changed': {k: len(v) for k, v in changed.items()}, 'changed_ids': changed}
        if scorer: info['dev_metrics'] = scorer(out)
        summary['variants'][name] = info
    (args.out_dir / 'variants_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, info in summary['variants'].items():
        print(name, info['changed'], 'abstain', info['abstain'], info.get('dev_metrics', ''))


if __name__ == '__main__':
    main()

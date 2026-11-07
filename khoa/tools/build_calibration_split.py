"""Build a train-only calibration split for code-vote thresholds (PLAN_V10_VOTE.md section 4).

Selection uses only the system's own rule router (no model, no gold): questions the fast path
cannot take (`supported_question` false or category outside FAST_CATEGORIES) go to code.
IDs already used for development (samples100, samples100_v2) are excluded. Questions are drawn
round-robin across businesses with a fixed seed so every business is represented.

Gold answers are copied for offline evaluation only; inference never reads them.

Usage (repo root): python khoa/tools/build_calibration_split.py --size 300 --out khoa/calib300_code
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluate import read_jsonl  # noqa: E402
from datamate.agent import FAST_CATEGORIES  # noqa: E402
from datamate.intent_rules import supported_question  # noqa: E402
from datamate.sop import classify  # noqa: E402


def code_routed(question: str) -> bool:
    return (not supported_question(question)) or classify(question)['category'] not in FAST_CATEGORIES


def build(split: Path, out: Path, size: int, seed: int, exclude_dirs: list[Path]):
    if out.exists():
        raise SystemExit(f'{out} exists; refusing to overwrite')
    questions = read_jsonl(split / 'questions.jsonl')
    gold = {a['id']: a for a in read_jsonl(split / 'answers.jsonl')}
    excluded = set()
    for directory in exclude_dirs:
        excluded |= {q['id'] for q in read_jsonl(directory / 'questions.jsonl')}
    pool = [q for q in questions if q['id'] not in excluded and code_routed(q['question'])]
    by_business = defaultdict(list)
    for q in pool:
        by_business[q['business_id']].append(q)
    rng = random.Random(seed)
    for items in by_business.values():
        rng.shuffle(items)
    chosen, businesses = [], sorted(by_business)
    while len(chosen) < size and any(by_business.values()):
        for business in businesses:
            if by_business[business] and len(chosen) < size:
                chosen.append(by_business[business].pop())
    if len(chosen) < size:
        raise SystemExit(f'Only {len(chosen)} code-routed questions available')
    order = {q['id']: i for i, q in enumerate(questions)}
    chosen.sort(key=lambda q: order[q['id']])
    out.mkdir(parents=True)
    for name, rows in (('questions', chosen), ('answers', [gold[q['id']] for q in chosen])):
        (out / f'{name}.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    for name in ('rulebook.md', 'calendar.csv'):
        shutil.copyfile(split / name, out / name)
    manifest = {
        'purpose': 'Train-only calibration of code-vote K/min_votes/route families; not an unbiased public estimate.',
        'seed': seed, 'count': len(chosen), 'source': str(split),
        'selection': 'rule router sends to code path (no model, no gold); round-robin by business',
        'pool_size': len(pool), 'excluded_dirs': [str(d) for d in exclude_dirs], 'excluded_id_count': len(excluded),
        'overlap_with_excluded': len({q['id'] for q in chosen} & excluded),
        'questions_sha256': hashlib.sha256((out / 'questions.jsonl').read_bytes()).hexdigest(),
        'businesses': dict(sorted(Counter(q['business_id'] for q in chosen).items())),
        'gold_types': dict(sorted(Counter(gold[q['id']]['type'] for q in chosen).items())),
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'businesses'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--split_dir', type=Path, default=ROOT.parent / 'data_raw/train')
    p.add_argument('--out', type=Path, default=ROOT / 'calib300_code')
    p.add_argument('--size', type=int, default=300)
    p.add_argument('--seed', type=int, default=20261106)
    p.add_argument('--exclude', type=Path, nargs='*', default=[ROOT / 'samples100', ROOT / 'samples100_v2'])
    a = p.parse_args()
    build(a.split_dir, a.out, a.size, a.seed, a.exclude)

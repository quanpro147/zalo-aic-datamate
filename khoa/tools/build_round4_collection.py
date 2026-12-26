"""Freeze the round-4 collection: every provided-train question that has no SFT record yet.

Sources (all from the organisers' training data, never public/private test):
  * validation631            - 6 businesses never trained on (validation is consumed by this round)
  * train direct uncovered   - extended-fast questions of the train split that have no SFT record
  * test554 direct           - extended-fast questions of the old test split (no SFT record)
  * train residual uncovered - residual train questions where no 9B program ever matched gold

`--covered_ids` is a JSON list of source IDs already present in the trained SFT datasets
(produced by `--write_covered` from the unpacked lineage datasets). Gold is copied only to
postprocess_gold and never into inference chunks.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
SPLITS = REPO / 'training/splits_v1'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def balanced(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['business_id']].append(row)
    for group in groups.values():
        group.sort(key=lambda q: hashlib.sha256(('collect-round4:' + q['id']).encode()).hexdigest())
    output = []
    while len(output) < len(rows):
        for business in sorted(groups):
            if groups[business]:
                output.append(groups[business].pop(0))
    return output


def covered_from_sft(paths):
    covered = set()
    for path in paths:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            if line.strip():
                covered.add(json.loads(line)['source_id'])
    return covered


def select(covered):
    split = {name: read_jsonl(SPLITS / name / 'questions.jsonl') for name in ('train', 'validation', 'test')}
    residual_train = {q['id'] for q in read_jsonl(REPO / 'training/extended_fast_v1/train/residual/questions.jsonl')}
    residual_test = {q['id'] for q in read_jsonl(REPO / 'training/extended_fast_test_v1/test/residual/questions.jsonl')}
    groups = {
        'validation631': split['validation'],
        'train_direct_uncovered': [q for q in split['train'] if q['id'] not in residual_train and q['id'] not in covered],
        'test554_direct': [q for q in split['test'] if q['id'] not in residual_test and q['id'] not in covered],
        'train_residual_uncovered': [q for q in split['train'] if q['id'] in residual_train and q['id'] not in covered],
    }
    if any(q['id'] in covered for q in split['validation']):
        raise ValueError('Validation question already trained on')
    return groups


def build(out, covered_path, chunk_size=100):
    if out.exists():
        raise FileExistsError(out)
    covered = set(json.loads(Path(covered_path).read_text(encoding='utf-8')))
    groups = select(covered)
    questions = [q for rows in groups.values() for q in rows]
    ids = [q['id'] for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate question across groups')
    gold = {}
    for name in ('train', 'validation', 'test'):
        gold.update({r['id']: r for r in read_jsonl(SPLITS / name / 'answers.jsonl')})
    public = set()
    for path in REPO.glob('data_raw/public_test*/questions.jsonl'):
        public |= {q['id'] for q in read_jsonl(path)}
    if public & set(ids):
        raise ValueError('Public test question in collection')
    rulebook, calendar = SPLITS / 'train/rulebook.md', SPLITS / 'train/calendar.csv'
    for name in ('validation', 'test'):
        if sha(SPLITS / name / 'rulebook.md') != sha(rulebook) or sha(SPLITS / name / 'calendar.csv') != sha(calendar):
            raise ValueError('Split rulebook/calendar differ')
    out.mkdir(parents=True)
    manifest = {'version': 'collect-round4-v1', 'partition': 'provided_train_uncovered_plus_validation',
                'groups': {k: len(v) for k, v in groups.items()},
                'intent_questions': len(questions), 'old_code_questions': 0, 'new_code_questions': len(questions),
                'chunk_size': chunk_size, 'gold_used_for_selection': False,
                'covered_ids_sha256': sha(covered_path), 'chunks': []}
    ordered = balanced(questions)
    for mode in ('code', 'intent'):
        for start in range(0, len(ordered), chunk_size):
            batch = ordered[start:start + chunk_size]
            name = f'{mode}_{start // chunk_size + 1:03d}'
            folder = out / 'chunks' / name
            folder.mkdir(parents=True)
            write_jsonl(folder / 'questions.jsonl', batch)
            shutil.copy2(rulebook, folder / 'rulebook.md')
            shutil.copy2(calendar, folder / 'calendar.csv')
            manifest['chunks'].append({'name': name, 'mode': mode, 'questions': len(batch),
                                       'questions_sha256': sha(folder / 'questions.jsonl'),
                                       'rulebook_sha256': sha(folder / 'rulebook.md'),
                                       'calendar_sha256': sha(folder / 'calendar.csv')})
    gold_dir = out / 'postprocess_gold'
    gold_dir.mkdir()
    write_jsonl(gold_dir / 'questions.jsonl', questions)
    write_jsonl(gold_dir / 'answers.jsonl', [gold[q['id']] for q in questions])
    shutil.copy2(rulebook, gold_dir / 'rulebook.md')
    shutil.copy2(calendar, gold_dir / 'calendar.csv')
    manifest.update(gold_sha256=sha(gold_dir / 'answers.jsonl'), gold_questions_sha256=sha(gold_dir / 'questions.jsonl'),
                    gold_rulebook_sha256=sha(gold_dir / 'rulebook.md'), gold_calendar_sha256=sha(gold_dir / 'calendar.csv'))
    (out / 'allowed_ids.json').write_text(json.dumps(sorted(ids)), encoding='utf-8')
    (out / 'groups.json').write_text(json.dumps({k: sorted(q['id'] for q in v) for k, v in groups.items()}, indent=1),
                                     encoding='utf-8')
    manifest['allowed_ids_file'] = 'allowed_ids.json'
    manifest['allowed_ids_sha256'] = sha(out / 'allowed_ids.json')
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest['groups']), len(questions), 'questions,', len(manifest['chunks']), 'chunks', flush=True)
    return manifest


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=REPO / 'training/collect_round4_v1')
    p.add_argument('--covered_ids', type=Path, required=True)
    p.add_argument('--write_covered', type=Path, nargs='*', help='unpacked SFT jsonl files: write --covered_ids and exit')
    p.add_argument('--chunk_size', type=int, default=100)
    a = p.parse_args()
    if a.write_covered:
        ids = sorted(covered_from_sft(a.write_covered))
        a.covered_ids.write_text(json.dumps(ids), encoding='utf-8')
        print(len(ids), 'covered source IDs ->', a.covered_ids)
    else:
        build(a.out, a.covered_ids, a.chunk_size)

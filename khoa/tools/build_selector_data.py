"""Build 4B verifier data from executed 9B candidates (no public gold exists or is used).

train : questions from splits_v1 train + test (test554 is already a training source)
calib : questions from splits_v1 validation (threshold only; never trained on)
public: the abstained questions of a public run, candidates from its logs, no labels
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datamate.agent import same_answer, zero_like  # noqa: E402
from evaluate import matches, read_jsonl  # noqa: E402
from selector4b import messages, write_jsonl  # noqa: E402

SKIP = ('mock', 'synthetic', 'public1000', 'smoke', 'check_', 'fix_', 'norm_', 't1_', 't3_', 'think_', 'h1_')


def representative(log, members, answer):
    executes = [e for e in log.get('events', []) if e.get('stage') in ('execute', 'execute_B')]
    for member in members:
        if not str(member).startswith('code_'):
            continue
        for event in reversed(executes):
            if event.get('member') == member and event.get('answer') is not None and same_answer(event['answer'], answer):
                return event.get('code') or '', event.get('stdout') or ''
        for event in reversed(executes):
            if event.get('member') == member and event.get('code'):
                return event.get('code') or '', event.get('stdout') or ''
    return '', ''


def item_from_log(log, qid):
    cv = log.get('code_vote') or {}
    clusters = cv.get('clusters') or []
    if not clusters:
        return None
    programs = cv.get('programs') or []
    intents = (log.get('fast_disagree') or {}).get('candidates') or {}
    candidates = []
    for cluster in clusters:
        members = cluster.get('members') or []
        code, stdout = representative(log, members, cluster['answer'])
        labels = sorted({m.split('_', 1)[1] for m in members if str(m).startswith('intent_')} |
                        {k for k, v in intents.items() if same_answer(v, cluster['answer'])})
        candidates.append({'answer': cluster['answer'], 'votes': cluster.get('votes', len(members)),
                           'families': sorted(set(cluster.get('route_families') or [])),
                           'intent_labels': labels, 'zero_like': bool(zero_like(cluster['answer'])),
                           'code': code, 'stdout': stdout})
    for label, answer in intents.items():   # intent answers absent from clusters become 0-vote candidates
        if not any(same_answer(answer, c['answer']) for c in candidates):
            candidates.append({'answer': answer, 'votes': 0, 'families': [], 'intent_labels': [label],
                               'zero_like': bool(zero_like(answer)), 'code': '', 'stdout': ''})
    q = log.get('question') or {}
    final = log.get('final') or {}
    return {'qid': qid, 'business_id': q.get('business_id'), 'question': q.get('question'),
            'as_of_date': q.get('as_of_date'), 'executed_slots': sum(1 for p in programs if p.get('answer')),
            'slots': len(programs), 'intent_answers': intents, 'candidates': candidates,
            'pipeline_abstained': final.get('type') == 'abstain', 'vote_reason': cv.get('reason'),
            'resolution': (log.get('fast_disagree') or {}).get('resolution')}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--public_run', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--max_per_question', type=int, default=3)
    p.add_argument('--easy_fraction', type=float, default=0.35, help='max share of single-candidate released items')
    p.add_argument('--seed', type=int, default=20261111)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    gold, split = {}, {}
    for s in ('train', 'validation', 'test'):
        for r in read_jsonl(ROOT.parent/f'training/splits_v1/{s}/answers.jsonl'):
            gold[r['id']] = r; split[r['id']] = s
    by_q = collections.defaultdict(list); sources = collections.Counter()
    for logs in sorted((ROOT/'results').glob('**/logs')):
        if any(k in str(logs.relative_to(ROOT/'results')) for k in SKIP):
            continue
        for f in sorted(logs.glob('*.json')):
            try:
                log = json.loads(f.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            qid = log.get('id') or f.stem
            if qid not in gold:
                continue
            item = item_from_log(log, qid)
            if item is None:
                continue
            for c in item['candidates']:
                c['label'] = bool(matches(c['answer'], gold[qid]))
            item['source_run'] = str(logs.relative_to(ROOT/'results').parent)
            by_q[qid].append(item); sources[item['source_run']] += 1
    rng = random.Random(a.seed)
    train_items, calib_items = [], []
    for qid, items in sorted(by_q.items()):
        # Prefer distinct candidate sets per question, at most max_per_question runs.
        seen, kept = set(), []
        for item in sorted(items, key=lambda x: (not x['pipeline_abstained'], -len(x['candidates']))):
            key = hashlib.sha256(json.dumps([c['answer'] for c in item['candidates']], sort_keys=True,
                                            ensure_ascii=False).encode()).hexdigest()
            if key in seen:
                continue
            seen.add(key); kept.append(item)
            if len(kept) >= a.max_per_question:
                break
        (calib_items if split[qid] == 'validation' else train_items).extend(kept)
    hard = [i for i in train_items if i['pipeline_abstained'] or len(i['candidates']) >= 2]
    easy = [i for i in train_items if not (i['pipeline_abstained'] or len(i['candidates']) >= 2)]
    rng.shuffle(easy)
    easy = easy[:int(len(hard)*a.easy_fraction/(1-a.easy_fraction))]
    records = []
    for item in hard+easy:
        for c in item['candidates']:
            records.append({'qid': item['qid'], 'business_id': item['business_id'], 'label': c['label'],
                            'weight': 1.0 if item in hard else 0.5, 'messages': messages(item, c)})
    rng.shuffle(records)
    write_jsonl(a.out/'selector_train.jsonl', records)
    write_jsonl(a.out/'calib_items.jsonl', calib_items)
    # Public abstains: candidates from the public run logs, no labels anywhere.
    sub = {r['id']: r for r in read_jsonl(a.public_run/'submission.jsonl')}
    public_items, blocked_no_intent = [], 0
    for qid, row in sub.items():
        if row.get('type') != 'abstain':
            continue
        log = json.loads((a.public_run/'logs'/f'{qid}.json').read_text(encoding='utf-8'))
        item = item_from_log(log, qid)
        if item is None:
            continue
        blocked_no_intent += item['resolution'] == 'winning_cluster_matches_no_intent' and not item['intent_answers']
        public_items.append(item)
    write_jsonl(a.out/'public_abstain_items.jsonl', public_items)
    stats = {
        'train_questions': len({i['qid'] for i in train_items}), 'train_items_hard': len(hard), 'train_items_easy': len(easy),
        'train_records': len(records), 'train_positive': sum(r['label'] for r in records),
        'train_negative': sum(not r['label'] for r in records),
        'train_businesses': len({r['business_id'] for r in records}),
        'calib_questions': len({i['qid'] for i in calib_items}), 'calib_items': len(calib_items),
        'calib_pipeline_abstained': sum(i['pipeline_abstained'] for i in calib_items),
        'calib_multi_candidate': sum(len(i['candidates']) >= 2 for i in calib_items),
        'calib_oracle_any_correct_hard': sum(any(c['label'] for c in i['candidates']) for i in calib_items
                                             if i['pipeline_abstained'] or len(i['candidates']) >= 2),
        'public_abstain_items': len(public_items),
        'public_candidates': sum(len(i['candidates']) for i in public_items),
        'public_vote_ok_blocked_without_any_intent': blocked_no_intent,
        'source_runs': dict(sources),
        'files': {n: hashlib.sha256((a.out/n).read_bytes()).hexdigest()
                  for n in ('selector_train.jsonl', 'calib_items.jsonl', 'public_abstain_items.jsonl')},
    }
    (a.out/'DATA_MANIFEST.json').write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in stats.items() if k not in ('files', 'source_runs')}, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

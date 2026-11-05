"""Select reproducible training-only coverage examples; never copy business data."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import shutil

from evaluate import read_jsonl
from datamate.sop import classify


def build(split, out, size=100, seed=2026, exclude_questions=None):
    questions, answers = read_jsonl(split/'questions.jsonl'), read_jsonl(split/'answers.jsonl')
    gold = {a['id']:a for a in answers}
    rng = random.Random(seed)
    excluded=set()
    if exclude_questions:
        excluded={q['id'] for q in read_jsonl(Path(exclude_questions))}
    pool = [q for q in questions if q['id'] not in excluded]; rng.shuffle(pool)
    if len(pool)<size: raise ValueError(f'Only {len(pool)} questions remain after excluding {len(excluded)} IDs')
    chosen, coverage = [], Counter()
    types = Counter(a['type'] for a in answers)
    quotas = {t:max(3, round(size*n/len(answers))) for t,n in types.items()}
    quotas['unanswerable'] = max(6, quotas.get('unanswerable',0))
    def features(q):
        c = classify(q['question'])
        return ['business:'+q['business_id'], 'type:'+gold[q['id']]['type']] + ['tag:'+t for t in c['tags']]
    while len(chosen)<min(size,len(questions)):
        def priority(q):
            typ=gold[q['id']]['type']; fs=features(q)
            return (5 if coverage['type:'+typ]<quotas[typ] else 0) + sum(
                (8 if f.startswith('business:') else 3) / (1+coverage[f]) for f in fs)
        q = max(pool, key=priority); pool.remove(q); chosen.append(q); coverage.update(features(q))
    out.mkdir(parents=True,exist_ok=True)
    for name, rows in [('questions', chosen), ('answers', [gold[q['id']] for q in chosen])]:
        (out/(name+'.jsonl')).write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in rows),encoding='utf-8')
    for name in ['rulebook.md','calendar.csv']: shutil.copyfile(split/name,out/name)
    chosen_ids={q['id'] for q in chosen}
    manifest = {'seed':seed,'count':len(chosen),'source':str(split), 'source_questions_sha256':hashlib.sha256((split/'questions.jsonl').read_bytes()).hexdigest(),
                'questions_sha256':hashlib.sha256((out/'questions.jsonl').read_bytes()).hexdigest(),
                'excluded_id_count':len(excluded),'overlap_with_excluded':len(chosen_ids&excluded),
                'excluded_questions_sha256':hashlib.sha256(Path(exclude_questions).read_bytes()).hexdigest() if exclude_questions else None,
                'coverage':dict(sorted(coverage.items())), 'note':'Training-only diagnostic subset disjoint from the supplied exclusion set; not an unbiased validation estimate. Gold is offline-only and inference never reads it. Data is referenced with --data_dir.'}
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--split_dir',type=Path,default=Path(__file__).resolve().parents[1]/'data_raw/train')
    p.add_argument('--out',type=Path,default=Path(__file__).resolve().parent/'samples100')
    p.add_argument('--size',type=int,default=100); p.add_argument('--seed',type=int,default=2026)
    p.add_argument('--exclude_questions',type=Path)
    a=p.parse_args(); build(a.split_dir,a.out,a.size,a.seed,a.exclude_questions)

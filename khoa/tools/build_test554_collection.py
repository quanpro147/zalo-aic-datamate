"""Freeze the 405 non-deterministic test questions for isolated collection.

Gold is copied only to postprocess_gold and is never present in inference chunks.
The original 554-question test becomes training-source data after this artifact is
used; it must not subsequently be reported as an unseen test set.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_jsonl(path,rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def balanced(rows):
    groups=defaultdict(list)
    for row in rows:groups[row['business_id']].append(row)
    for group in groups.values():group.sort(key=lambda q:hashlib.sha256(('collect-test554:'+q['id']).encode()).hexdigest())
    output=[]
    while len(output)<len(rows):
        for business in sorted(groups):
            if groups[business]:output.append(groups[business].pop(0))
    return output


def build(out,chunk_size=75):
    if out.exists():raise FileExistsError(out)
    if not 1<=chunk_size<=150:raise ValueError('chunk_size must be 1..150')
    source=REPO/'training/extended_fast_test_v1/test/residual'
    questions=read_jsonl(source/'questions.jsonl')
    answers=read_jsonl(source/'answers.jsonl')
    if len(questions)!=405 or len(answers)!=405:raise ValueError('Expected frozen 405-question residual test')
    gold={row['id']:row for row in answers}
    ids={row['id'] for row in questions}
    if ids!=set(gold):raise ValueError('Question/gold IDs differ')
    train_ids={row['id'] for row in read_jsonl(REPO/'training/splits_v1/train/questions.jsonl')}
    val_ids={row['id'] for row in read_jsonl(REPO/'training/splits_v1/validation/questions.jsonl')}
    if ids&(train_ids|val_ids):raise ValueError('Residual test overlaps train/validation IDs')
    out.mkdir(parents=True)
    manifest={'version':'collect-test554-residual-v1','partition':'formerly_test_now_training_source',
              'intent_questions':len(questions),'old_code_questions':0,'new_code_questions':len(questions),
              'chunk_size':chunk_size,'gold_used_for_selection':False,'chunks':[]}
    ordered=balanced(questions)
    for mode in ('code','intent'):
        for start in range(0,len(ordered),chunk_size):
            batch=ordered[start:start+chunk_size];name=f'{mode}_{start//chunk_size+1:03d}'
            folder=out/'chunks'/name;folder.mkdir(parents=True)
            write_jsonl(folder/'questions.jsonl',batch)
            for filename in ('rulebook.md','calendar.csv'):shutil.copy2(source/filename,folder/filename)
            manifest['chunks'].append({'name':name,'mode':mode,'questions':len(batch),
                'questions_sha256':sha(folder/'questions.jsonl'),'rulebook_sha256':sha(folder/'rulebook.md'),
                'calendar_sha256':sha(folder/'calendar.csv')})
            print(f'[{min(start+len(batch),len(ordered))}/{len(ordered)}] {mode} split {name}',flush=True)
    gold_dir=out/'postprocess_gold';gold_dir.mkdir()
    write_jsonl(gold_dir/'questions.jsonl',questions);write_jsonl(gold_dir/'answers.jsonl',[gold[q['id']] for q in questions])
    for filename in ('rulebook.md','calendar.csv'):shutil.copy2(source/filename,gold_dir/filename)
    manifest.update(gold_sha256=sha(gold_dir/'answers.jsonl'),gold_questions_sha256=sha(gold_dir/'questions.jsonl'),
                    gold_rulebook_sha256=sha(gold_dir/'rulebook.md'),gold_calendar_sha256=sha(gold_dir/'calendar.csv'))
    (out/'allowed_ids.json').write_text(json.dumps(sorted(ids)),encoding='utf-8')
    manifest['allowed_ids_file']='allowed_ids.json';manifest['allowed_ids_sha256']=sha(out/'allowed_ids.json')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    return manifest


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=REPO/'training/collect_test554_v1')
    p.add_argument('--chunk_size',type=int,default=75);a=p.parse_args();build(a.out,a.chunk_size)

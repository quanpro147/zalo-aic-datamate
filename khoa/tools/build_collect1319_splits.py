"""Freeze 1319 intent and 1019 new-code sources, without consulting gold."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent
sys.path.insert(0,str(ROOT))
from evaluate import read_jsonl


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path,rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')


def balanced(rows):
    groups=defaultdict(list)
    for row in rows:groups[row['business_id']].append(row)
    for group in groups.values():group.sort(key=lambda q:hashlib.sha256(('collect1319:'+q['id']).encode()).hexdigest())
    output=[]
    while len(output)<len(rows):
        for business in sorted(groups):
            if groups[business]:output.append(groups[business].pop(0))
    return output


def build(out,chunk_size=100):
    if out.exists():raise FileExistsError(out)
    if not 1<=chunk_size<=200:raise ValueError('chunk_size must be 1..200')
    residual=REPO/'training/extended_fast_v1/train/residual'
    pilot=REPO/'training/train_pilot_pool_v1'
    questions=read_jsonl(residual/'questions.jsonl')
    old=read_jsonl(pilot/'questions.jsonl')
    old_ids={q['id'] for q in old};ids={q['id'] for q in questions}
    if len(ids)!=1319 or len(old_ids)!=300 or not old_ids<=ids:raise ValueError('Frozen train ID counts differ')
    new=[q for q in questions if q['id'] not in old_ids]
    gold={r['id']:r for r in read_jsonl(residual/'answers.jsonl')}
    for split in ('validation','test'):
        held={r['id'] for r in read_jsonl(REPO/'training/splits_v1'/split/'questions.jsonl')}
        if ids&held:raise ValueError('Train overlaps held-out IDs')
    out.mkdir(parents=True)
    manifest={'version':'collect1319-split-v1','intent_questions':1319,'old_code_questions':300,
              'new_code_questions':1019,'chunk_size':chunk_size,'gold_used_for_selection':False,'chunks':[]}
    for mode,rows in (('intent',balanced(questions)),('code',balanced(new))):
        for start in range(0,len(rows),chunk_size):
            batch=rows[start:start+chunk_size];name=f'{mode}_{start//chunk_size+1:03d}'
            folder=out/'chunks'/name;folder.mkdir(parents=True)
            write(folder/'questions.jsonl',batch)
            for filename in ('rulebook.md','calendar.csv'):shutil.copy2(residual/filename,folder/filename)
            manifest['chunks'].append({'name':name,'mode':mode,'questions':len(batch),
                'questions_sha256':sha(folder/'questions.jsonl'),
                'rulebook_sha256':sha(folder/'rulebook.md'),'calendar_sha256':sha(folder/'calendar.csv')})
            print(f'[{min(start+len(batch),len(rows))}/{len(rows)}] {mode} split {name}',flush=True)
    # Gold is stored separately and never passed to run.py inference.
    gold_dir=out/'postprocess_gold';gold_dir.mkdir()
    write(gold_dir/'answers.jsonl',[gold[q['id']] for q in questions])
    write(gold_dir/'questions.jsonl',questions)
    for filename in ('rulebook.md','calendar.csv'):shutil.copy2(residual/filename,gold_dir/filename)
    manifest['gold_sha256']=sha(gold_dir/'answers.jsonl')
    manifest['gold_questions_sha256']=sha(gold_dir/'questions.jsonl')
    manifest['gold_rulebook_sha256']=sha(gold_dir/'rulebook.md')
    manifest['gold_calendar_sha256']=sha(gold_dir/'calendar.csv')
    manifest['old_question_sha256']=sha(pilot/'questions.jsonl')
    train_ids=sorted(r['id'] for r in read_jsonl(REPO/'training/splits_v1/train/questions.jsonl'))
    (out/'train_ids.json').write_text(json.dumps(train_ids),encoding='utf-8')
    manifest['train_ids_sha256']=sha(out/'train_ids.json')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    return manifest


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,default=REPO/'training/collect1319_v1')
    p.add_argument('--chunk_size',type=int,default=100)
    a=p.parse_args();build(a.out,a.chunk_size)

"""Combine newly gold-filtered records with a deterministic rehearsal subset."""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

from unpack_sft import unpack


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def write_jsonl(path,rows):
    path.write_text(''.join(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n' for row in rows),encoding='utf-8')


def rank(row):
    key='continuation-rehearsal-v1:'+row['task']+':'+row['business_id']+':'+row['record_id']
    return hashlib.sha256(key.encode()).hexdigest()


def choose_rehearsal(rows,limit):
    groups=defaultdict(list)
    for row in rows:groups[(row['task'],row['business_id'])].append(row)
    for values in groups.values():values.sort(key=rank)
    chosen=[]
    while len(chosen)<min(limit,len(rows)):
        moved=False
        for key in sorted(groups):
            if groups[key] and len(chosen)<limit:
                chosen.append(groups[key].pop(0));moved=True
        if not moved:break
    return chosen


def main():
    p=argparse.ArgumentParser();p.add_argument('--new_sft',required=True,type=Path)
    p.add_argument('--previous_packed',required=True,type=Path);p.add_argument('--out',required=True,type=Path)
    p.add_argument('--rehearsal_records',type=int,default=400);a=p.parse_args()
    if a.out.exists():raise FileExistsError(a.out)
    new=read_jsonl(a.new_sft)
    restored=a.out.parent/'previous_sft_unpacked.jsonl'
    previous=unpack(a.previous_packed,restored)
    rehearsal=choose_rehearsal(previous,a.rehearsal_records)
    ids=set();combined=[]
    for row in new+rehearsal:
        if row['record_id'] in ids:continue
        ids.add(row['record_id']);combined.append(row)
    per=Counter(row['source_id'] for row in combined)
    for row in combined:row['source_weight']=1/per[row['source_id']]
    write_jsonl(a.out,combined)
    manifest={'version':'continuation-sft-v1','new_records':len(new),'rehearsal_records':len(rehearsal),
              'records':len(combined),'sources':len(per),'tasks':dict(Counter(r['task'] for r in combined)),
              'new_sft_sha256':hashlib.sha256(a.new_sft.read_bytes()).hexdigest(),
              'previous_packed_sha256':hashlib.sha256(a.previous_packed.read_bytes()).hexdigest(),
              'output_sha256':hashlib.sha256(a.out.read_bytes()).hexdigest(),
              'warning':'Former test sources are training data; never report test554 as unseen evaluation.'}
    (a.out.parent/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[{len(combined)}/{len(combined)}] continuation SFT ready; new={len(new)} rehearsal={len(rehearsal)}',flush=True)


if __name__=='__main__':main()

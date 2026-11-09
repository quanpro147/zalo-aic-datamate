"""Prepare two follow-up submissions after base0.560/rescue0.539 feedback.

The first is strictly removal-only; the second preserves the previously defined
SQL+decomposition policy unchanged. No per-question correctness labels are used.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from evaluate import read_jsonl,validate_prediction
from datamate.agent import same_answer


def build(source,out):
    base=read_jsonl(source/'submission_base.jsonl')
    pure=read_jsonl(source/'submission_pure_code2.jsonl')
    pair=read_jsonl(source/'submission_pair_sql_decomposition.jsonl')
    ids=[row['id'] for row in base]
    if len(ids)!=1000 or len(set(ids))!=1000 or any([r['id'] for r in rows]!=ids for rows in (pure,pair)):
        raise ValueError('Expected 1000 matching ordered unique IDs')
    filtered=[]
    for index,(original,code) in enumerate(zip(base,pure),1):
        if original['type']=='abstain' or same_answer(original,code):filtered.append(original)
        else:filtered.append({'id':original['id'],'type':'abstain'})
        if index%100==0:print(f'[{index}/{len(base)}] Filtered base agreement',flush=True)
    out.mkdir(parents=True,exist_ok=True)
    report={'source_folder':str(source),'gold_read':False,'new_model_calls':0,
        'reported_scores':{'base':0.560,'rescue_code2':0.539},'variants':{}}
    variants={'base_guard_code2':filtered,'pair_sql_decomposition':pair}
    for index,(name,rows) in enumerate(variants.items(),1):
        changes=[]
        for before,after in zip(base,rows):
            if not validate_prediction(after):raise ValueError('Invalid output')
            if not same_answer(before,after):
                kind='added' if before['type']=='abstain' else 'removed' if after['type']=='abstain' else 'replaced'
                changes.append({'id':before['id'],'kind':kind,'before':before,'after':after})
        if name=='base_guard_code2':
            assert all(x['kind']=='removed' for x in changes)
            assert all(after['type']=='abstain' for before,after in zip(base,rows) if before['type']=='abstain')
        file=out/f'submission_{name}.jsonl'
        content=''.join(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n' for row in rows)
        if file.exists() and file.read_text(encoding='utf-8')!=content:
            raise FileExistsError('Refusing to overwrite a different existing submission: '+str(file))
        if not file.exists():file.write_text(content,encoding='utf-8')
        report['variants'][name]={'file':file.name,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),
            'answered':sum(row['type']!='abstain' for row in rows),'abstain':sum(row['type']=='abstain' for row in rows),
            'changes':{kind:sum(x['kind']==kind for x in changes) for kind in ('added','removed','replaced')},'changed_ids':changes}
        print(f'[{index}/2] {name}: '+json.dumps({k:v for k,v in report['variants'][name].items() if k not in ('changed_ids','sha256')},ensure_ascii=False),flush=True)
    report['baseline_sha256']=hashlib.sha256((source/'submission_base.jsonl').read_bytes()).hexdigest()
    (out/'followup_manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,default=ROOT.parent/'submit_public_9b_vote_ablation_v1')
    parser.add_argument('--out',type=Path,default=ROOT.parent/'submit_public_9b_vote_ablation_v1')
    build(**vars(parser.parse_args()))

"""Partition base outputs by route; probe unconditional SQL fallback on abstains.

No model calls or answer labels. Path split uses final online route, so fast+code
belongs wholly to the code group even if its final value came from a metric.
SQL fallback intentionally bypasses agreement and zero guards for diagnosis.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from evaluate import read_jsonl,validate_prediction
from prepare_submission import canonical_prediction


def path_variant(policy,row,log):
    path=log.get('path')
    if policy=='fast_direct_only':
        return row if path in ('fast','extended_fast') else {'id':row['id'],'type':'abstain'}
    if policy=='code_paths_only':
        return row if path in ('code','fast+code') else {'id':row['id'],'type':'abstain'}
    if policy!='abstain_sql_fallback':raise ValueError('Unknown policy '+policy)
    if row['type']!='abstain' or path not in ('code','fast+code'):return row
    record=log.get('code_vote') or {}
    for slot in record.get('programs',[]):
        if slot.get('route_family')!='sql_plan' or slot.get('error_kind'):continue
        answer=slot.get('answer')
        if answer and answer.get('type')!='abstain' and validate_prediction(answer):
            return canonical_prediction({'id':row['id'],**answer})
    return row


def build(run_dir,out_dir,questions_path):
    names=('fast_direct_only','code_paths_only','abstain_sql_fallback')
    targets=[out_dir/f'submission_{name}.jsonl' for name in names]+[out_dir/'path_variants_manifest.json']
    if any(path.exists() for path in targets):raise FileExistsError('Target variant already exists; refusing overwrite')
    rows=read_jsonl(run_dir/'submission.jsonl');questions=read_jsonl(questions_path)
    ids=[q['id'] for q in questions]
    if len(ids)!=1000 or len(set(ids))!=1000 or len(rows)!=1000:raise ValueError('Expected 1000 unique public questions/predictions')
    byid={row['id']:canonical_prediction(row) for row in rows}
    if len(byid)!=1000 or set(byid)!=set(ids):raise ValueError('Prediction ID mismatch')
    rows=[byid[qid] for qid in ids];outputs={name:[] for name in names};logs={}
    for index,row in enumerate(rows,1):
        qid=row['id'];log=json.loads((run_dir/'logs'/(qid+'.json')).read_text(encoding='utf-8'))
        if (log.get('question') or {}).get('id')!=qid or log.get('path') not in ('code','fast+code','fast','extended_fast'):
            raise ValueError('Unexpected question log/route '+qid)
        logs[qid]=log
        for policy in names:outputs[policy].append(path_variant(policy,row,log))
        if index%100==0:print(f'[{index}/{len(rows)}] Built route/fallback predictions',flush=True)
    # Every answered baseline row must be preserved by exactly one partition.
    for base,fast,code,fallback in zip(rows,outputs['fast_direct_only'],outputs['code_paths_only'],outputs['abstain_sql_fallback']):
        assert sum(row['type']!='abstain' for row in (fast,code))==int(base['type']!='abstain')
        if base['type']!='abstain':assert fallback==base
    report={'source_run':str(run_dir),'source_submission_sha256':hashlib.sha256((run_dir/'submission.jsonl').read_bytes()).hexdigest(),
        'baseline_score_reported':0.560,'gold_read':False,'new_model_calls':0,'variants':{}}
    out_dir.mkdir(parents=True,exist_ok=True)
    for index,(policy,output) in enumerate(outputs.items(),1):
        changes=[];counts=Counter();paths=Counter();reasons=Counter()
        for before,after in zip(rows,output):
            if not validate_prediction(after):raise ValueError('Invalid output')
            if before==after:continue
            kind='added' if before['type']=='abstain' else 'removed' if after['type']=='abstain' else 'replaced'
            log=logs[before['id']];record=log.get('code_vote') or {};counts[kind]+=1;paths[log['path']]+=1
            reasons[record.get('reason','no_vote')]+=1
            changes.append({'id':before['id'],'kind':kind,'path':log['path'],'before':before,'after':after})
        file=out_dir/f'submission_{policy}.jsonl'
        content=''.join(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n' for row in output)
        file.write_bytes(content.encode('utf-8'))
        info={'file':file.name,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'questions':1000,
            'answered':sum(row['type']!='abstain' for row in output),'abstain':sum(row['type']=='abstain' for row in output),
            'changes':dict(counts),'changed_by_path':dict(paths),'changed_by_original_vote_reason':dict(reasons),'changed_ids':changes}
        report['variants'][policy]=info
        print(f'[{index}/{len(names)}] {policy}: answered={info["answered"]}, abstain={info["abstain"]}, changes={dict(counts)}',flush=True)
    (out_dir/'path_variants_manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run_dir',type=Path,default=ROOT/'results/public1000_g4_9b_20261107_054444_731455')
    parser.add_argument('--out_dir',type=Path,default=ROOT.parent/'submit_public_9b_vote_ablation_v1')
    parser.add_argument('--questions_path',type=Path,default=ROOT.parent/'data_raw/public_test/questions.jsonl')
    build(**vars(parser.parse_args()))

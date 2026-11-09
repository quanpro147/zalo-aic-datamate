"""Label-free vote-policy experiments from archived slots; never regenerate code.

Fast/direct paths are held fixed. On code-bearing paths compare actual program
votes only, excluding intent votes. Zero/empty still needs three program votes.
Optional dev scoring is strictly post-generation and never changes predictions.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.agent import cluster_vote_answers,decide_code_vote,same_answer
from evaluate import read_jsonl,validate_prediction
from prepare_submission import canonical_prediction

POLICIES=('base','rescue_code2','pure_code2','pair_sql_decomposition','pair_sql_pandas','pair_python','unanimous3')
PAIRS={'pair_sql_decomposition':{'sql_plan','decomposition'},
       'pair_sql_pandas':{'sql_plan','pandas_schema'},'pair_python':{'decomposition','pandas_schema'}}


def program_votes(log):
    result=[];seen=set()
    for slot in (log.get('code_vote') or {}).get('programs',[]):
        family=slot.get('route_family');answer=slot.get('answer')
        if family not in {'sql_plan','decomposition','pandas_schema'} or family in seen:continue
        seen.add(family)
        if answer and answer.get('type')!='abstain' and not slot.get('error_kind') and validate_prediction(answer):
            result.append({'member':slot['member'],'route_family':family,'answer':answer})
    return result


def choose(policy,row,log):
    if policy=='base' or log.get('path') not in ('code','fast+code') or not log.get('code_vote'):
        return row
    if policy=='rescue_code2' and row['type']!='abstain':return row
    votes=program_votes(log)
    if policy in PAIRS:votes=[vote for vote in votes if vote['route_family'] in PAIRS[policy]]
    minimum=3 if policy=='unanimous3' else 2
    decision=decide_code_vote(cluster_vote_answers(votes),minimum,3,minimum)
    if decision['decision']=='release':return canonical_prediction({'id':row['id'],**decision['answer']})
    return row if policy=='rescue_code2' else {'id':row['id'],'type':'abstain'}


def analyze(rows,logs):
    path_counts=Counter();abstain_reasons=Counter();slot_errors=Counter();execution_errors=Counter();vote_shapes=Counter();disagreements=[]
    for row in rows:
        log=logs[row['id']];record=log.get('code_vote') or {}
        path_counts[f"{log.get('path','missing')}|{'abstain' if row['type']=='abstain' else 'answered'}"]+=1
        if row['type']=='abstain':
            reason=record.get('reason','no_vote_record')
            if record.get('decision')=='release':reason='winning_cluster_rejected_by_intent_gate'
            abstain_reasons[reason]+=1
            votes=program_votes(log);shape=sorted([cluster['votes'] for cluster in cluster_vote_answers(votes)],reverse=True)
            vote_shapes[str(shape)]+=1
            disagreements.append({'id':row['id'],'reason':reason,'program_vote_shape':shape,
                'code_candidates':votes,'external_votes':record.get('external_votes',[]),
                'resolution':(log.get('fast_disagree') or {}).get('resolution')})
            for slot in record.get('programs',[]):
                if slot.get('error_kind'):slot_errors[slot['error_kind']]+=1
        for event in log.get('events',[]):
            if event.get('stage')=='execute' and event.get('error'):
                execution_errors[str(event['error']).strip().splitlines()[-1][:300]]+=1
    return {'path_outcomes':dict(path_counts),'abstain_reasons':dict(abstain_reasons),
        'abstain_program_vote_shapes':dict(vote_shapes),'final_slot_errors_in_abstains':dict(slot_errors),
        'all_attempt_execution_errors':dict(execution_errors.most_common(35)),
        'abstain_details':disagreements}


def build(run_dir,questions_path,out_dir,answers_path=None):
    if out_dir.exists():raise FileExistsError(out_dir)
    questions=read_jsonl(questions_path);rows=read_jsonl(run_dir/'submission.jsonl')
    ids=[q['id'] for q in questions]
    if len(set(ids))!=len(ids):raise ValueError('Duplicate question IDs')
    byid={row['id']:canonical_prediction(row) for row in rows}
    if len(rows)!=len(byid) or set(byid)!=set(ids):raise ValueError('Prediction IDs mismatch')
    rows=[byid[qid] for qid in ids];logs={}
    for index,qid in enumerate(ids,1):
        log=json.loads((run_dir/'logs'/(qid+'.json')).read_text(encoding='utf-8'))
        if (log.get('question') or {}).get('id')!=qid:raise ValueError('Log identity mismatch')
        logs[qid]=log
        if index%100==0 or index==len(ids):print(f'[{index}/{len(ids)}] Read archived logs',flush=True)
    # Freeze every policy's predictions before optionally opening dev labels.
    predictions={policy:[choose(policy,row,logs[row['id']]) for row in rows] for policy in POLICIES}
    report={'source_run':str(run_dir),'source_submission_sha256':hashlib.sha256((run_dir/'submission.jsonl').read_bytes()).hexdigest(),
        'questions_sha256':hashlib.sha256(questions_path.read_bytes()).hexdigest(),'questions':len(ids),
        'inference_or_new_model_calls':0,'gold_used_for_selection':False,'diagnostics':analyze(rows,logs),'variants':{}}
    dev_gold=read_jsonl(answers_path) if answers_path else None
    out_dir.mkdir(parents=True)
    for index,(policy,output) in enumerate(predictions.items(),1):
        changes=[];transitions=Counter()
        for before,after in zip(rows,output):
            if not validate_prediction(after):raise ValueError('Invalid output')
            if not same_answer(before,after):
                kind='added' if before['type']=='abstain' else 'removed' if after['type']=='abstain' else 'replaced'
                transitions[kind]+=1;changes.append({'id':before['id'],'change':kind,'before':before,'after':after})
        path=out_dir/f'submission_{policy}.jsonl'
        content=''.join(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n' for row in output)
        path.write_text(content,encoding='utf-8')
        info={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'answered':sum(row['type']!='abstain' for row in output),'abstain':sum(row['type']=='abstain' for row in output),
            'changed':len(changes),'changes':dict(transitions),'change_details':changes}
        if dev_gold:
            from evaluate import evaluate
            info['dev_metrics']=evaluate(dev_gold,output,questions)['metrics']['all']
        report['variants'][policy]=info
        print(f'[{index}/{len(POLICIES)}] {policy}: answered={info["answered"]}, abstain={info["abstain"]}, changes={dict(transitions)}',flush=True)
    (out_dir/'variants_manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for key in ('run_dir','questions_path','out_dir'):parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--answers_path',type=Path,help='Optional train/dev audit, only opened after all policy predictions freeze')
    build(**vars(parser.parse_args()))

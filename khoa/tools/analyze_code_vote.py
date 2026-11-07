"""Replay v10 vote thresholds from logs and score them only after inference finishes."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.agent import (apply_logged_vote_policy, cluster_vote_answers,
                            decide_code_vote, same_answer)  # noqa: E402
from evaluate import evaluate, matches, read_jsonl  # noqa: E402


def logs_by_id(run_dir):
    result={}
    for path in (run_dir/'logs').glob('*.json'):
        log=json.loads(path.read_text(encoding='utf-8'))
        result[log.get('id') or (log.get('question') or {}).get('id') or path.stem]=log
    return result


def replay(log, k, minimum, zero_minimum, min_families=None):
    record=log.get('code_vote') or {}
    programs=(record.get('programs') or [])[:k]
    votes=[{'member':p['member'],'route_family':p.get('route_family'),'answer':p.get('answer')}
           for p in programs if p.get('answer')]
    votes += [{'member':v['member'],'route_family':v.get('route_family'),'answer':v.get('answer')}
              for v in record.get('external_votes') or [] if v.get('answer')]
    family_threshold=record.get('min_route_families',1) if min_families is None else min_families
    decision=decide_code_vote(cluster_vote_answers(votes),minimum,zero_minimum,family_threshold)
    voted=decision['answer'] if decision['decision']=='release' else {'type':'abstain'}
    return apply_logged_vote_policy(log,voted)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run_dir',required=True,type=Path)
    parser.add_argument('--split_dir',required=True,type=Path)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    base=read_jsonl(args.run_dir/'submission.jsonl'); logs=logs_by_id(args.run_dir)
    gold=read_jsonl(args.split_dir/'answers.jsonl'); questions=read_jsonl(args.split_dir/'questions.jsonl')
    max_k=max([len((log.get('code_vote') or {}).get('programs') or []) for log in logs.values()] or [0])
    report={'run_dir':str(args.run_dir),'questions':len(base),'code_vote_questions':sum('code_vote' in x for x in logs.values()),
            'base':evaluate(gold,base,questions)['metrics']['all'],'policies':[],'vote_count_outcomes':{}}
    base_by_id={row['id']:row for row in base}
    for k in range(2,max_k+1):
        for minimum in range(2,k+1):
            zero_minimum=max(3,minimum)
            family_values=sorted({1,max([int((log.get('code_vote') or {}).get('min_route_families',1)) for log in logs.values()] or [1])})
            for min_families in family_values:
                predictions=[]
                for qid,row in base_by_id.items():
                    prediction=replay(logs[qid],k,minimum,zero_minimum,min_families) if 'code_vote' in logs[qid] else {x:y for x,y in row.items() if x!='id'}
                    predictions.append({'id':qid,**prediction})
                metrics=evaluate(gold,predictions,questions)['metrics']['all']
                answered=metrics.get('correct',0)+metrics.get('wrong',0)
                report['policies'].append({'k':k,'min_votes':minimum,'zero_min_votes':zero_minimum,
                    'min_route_families':min_families,**metrics,
                    'precision':metrics.get('correct',0)/answered if answered else 0})
    gold_by_id={row['id']:row for row in gold}
    vote_outcomes={}
    for qid,log in logs.items():
        record=log.get('code_vote') or {}
        if not record.get('clusters'): continue
        decision=decide_code_vote(record['clusters'],record.get('min_votes',2),
                                  record.get('zero_min_votes',3),record.get('min_route_families',1))
        if decision['decision']!='release': continue
        key=str(len(decision.get('members') or []))
        outcome='correct' if same_answer(decision['answer'],gold_by_id[qid]) else 'wrong'
        vote_outcomes.setdefault(key,Counter())[outcome]+=1
    report['vote_count_outcomes']={key:{**counts,'precision':counts['correct']/sum(counts.values())}
                                   for key,counts in sorted(vote_outcomes.items(),key=lambda x:int(x[0]))}
    oracle=Counter(); selector=Counter(); families={}
    for qid,log in logs.items():
        record=log.get('code_vote') or {}
        if not record: continue
        gold_row=gold_by_id[qid]; oracle['questions']+=1
        candidates=[p for p in record.get('programs',[]) if p.get('answer')]
        if any(matches(p['answer'],gold_row) for p in candidates): oracle['at_least_one_correct']+=1
        else: oracle['none_correct']+=1
        for p in record.get('programs',[]):
            counts=families.setdefault(p.get('route_family','unknown'),Counter())
            counts['slots']+=1
            if p.get('answer'):
                counts['executed']+=1
                counts['correct' if matches(p['answer'],gold_row) else 'wrong']+=1
        review=record.get('selector_shadow'); options=record.get('selector_candidates') or []
        if review and len(options)==2:
            selector['reviewed']+=1
            choice=review.get('choice')
            if choice in ('A','B'):
                selected=options[0 if choice=='A' else 1]['answer']
                selector['correct' if matches(selected,gold_row) else 'wrong']+=1
            else: selector['none']+=1
    report['oracle_code_candidates']=dict(oracle)
    report['route_outcomes']={k:dict(v) for k,v in sorted(families.items())}
    report['selector_shadow_outcomes']=dict(selector)
    out=args.out or args.run_dir/'code_vote_analysis.json'
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'base':report['base'],'code_vote_questions':report['code_vote_questions'],
                      'policies':report['policies'],'vote_count_outcomes':report['vote_count_outcomes']},ensure_ascii=False,indent=2))


if __name__=='__main__': main()

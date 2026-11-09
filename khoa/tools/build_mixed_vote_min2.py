"""Equal-weight intent + program votes, minimum2, no intent-match post gate.

Use only archived valid candidates. No invented second intent for cases where
the original pipeline did not compute it. Ties remain abstain, including2vs2.
"""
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
from public_vote_ablation import program_votes


def mixed_choice(row,log):
    if log.get('path') not in ('code','fast+code') or not log.get('code_vote'):
        return row,{'mode':'unchanged_fast_direct'}
    record=log['code_vote'];votes=program_votes(log);members={v['member'] for v in votes}
    for vote in record.get('external_votes',[]):
        answer=vote.get('answer');member=vote.get('member')
        if member in members:raise ValueError('Duplicate external member')
        if answer and answer.get('type')!='abstain' and validate_prediction(answer):
            members.add(member);votes.append(vote)
    if len(votes)>5:raise ValueError('Expected at most3program+2metric votes')
    # Literal min=2 for all outputs, including zero/empty. Require2 distinct
    # labeled families; rules/LLM metric families count equally with programs.
    decision=decide_code_vote(cluster_vote_answers(votes),2,2,2)
    after=canonical_prediction({'id':row['id'],**decision['answer']}) if decision['decision']=='release' else {'id':row['id'],'type':'abstain'}
    return after,{'votes':len(votes),'program_votes':sum(v['member'].startswith('code_') for v in votes),
        'external_votes':len(votes)-sum(v['member'].startswith('code_') for v in votes),
        'decision':decision,'clusters':cluster_vote_answers(votes)}


def build(run_dir,out_dir):
    output=out_dir/'submission_mixed_intent_code_min2.jsonl'
    manifest_path=out_dir/'mixed_intent_code_min2_manifest.json'
    if output.exists() or manifest_path.exists():raise FileExistsError(output)
    rows=read_jsonl(run_dir/'submission.jsonl')
    if len(rows)!=1000 or len({row['id'] for row in rows})!=1000:raise ValueError('Expected1000unique public IDs')
    result=[];changes=[];sizes=Counter();votes_by_path=Counter();decisions=Counter()
    for index,original in enumerate(rows,1):
        original=canonical_prediction(original)
        log=json.loads((run_dir/'logs'/(original['id']+'.json')).read_text(encoding='utf-8'))
        if log['question']['id']!=original['id']:raise ValueError('Log ID mismatch')
        after,info=mixed_choice(original,log);result.append(after)
        if 'votes' in info:
            sizes[str(info['votes'])]+=1
            votes_by_path[f"{log['path']}|external={info['external_votes']}"]+=1
            decisions[info['decision']['reason']]+=1
        if not same_answer(original,after):
            kind='added' if original['type']=='abstain' else 'removed' if after['type']=='abstain' else 'replaced'
            changes.append({'id':original['id'],'kind':kind,'before':original,'after':after,'vote':info,
                'old_resolution':(log.get('fast_disagree') or {}).get('resolution')})
        if index%100==0:print(f'[{index}/{len(rows)}] Replayed intent+code vote',flush=True)
    out_dir.mkdir(parents=True,exist_ok=True)
    output.write_bytes(''.join(json.dumps(row,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n' for row in result).encode('utf-8'))
    report={'source_run':str(run_dir),'source_submission_sha256':hashlib.sha256((run_dir/'submission.jsonl').read_bytes()).hexdigest(),
        'file':output.name,'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'questions':1000,
        'policy':'Equal-weight archived code and metric votes; min2, zero_min2, min_families2, unique winner, no intent-match gate; fast/direct unchanged',
        'gold_read':False,'new_model_calls':0,'answered':sum(row['type']!='abstain' for row in result),
        'abstain':sum(row['type']=='abstain' for row in result),'changes':dict(Counter(x['kind'] for x in changes)),
        'valid_vote_counts':dict(sizes),'vote_sources':dict(votes_by_path),'decisions':dict(decisions),'change_details':changes}
    manifest_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='change_details'},ensure_ascii=False,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run_dir',type=Path,default=ROOT/'results/public1000_g4_9b_20261107_054444_731455')
    parser.add_argument('--out_dir',type=Path,default=ROOT.parent/'submit_public_9b_vote_ablation_v1')
    build(**vars(parser.parse_args()))

"""Score fixed verifier predictions offline. Does not contact a model service."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.contracts import validate_review


def score(records, predictions=None):
    prediction_map=None
    if predictions is not None:
        if len({p['id'] for p in predictions})!=len(predictions): raise ValueError('Duplicate prediction IDs')
        prediction_map={p['id']:p for p in predictions}
        if set(prediction_map)!={r['id'] for r in records}: raise ValueError('Prediction IDs must match the fixed candidate set')
    confusion=Counter(); policies=defaultdict(Counter); decisions=[]
    for record in records:
        review=record['old_review'] if prediction_map is None else prediction_map[record['id']]
        verdict=review.get('verdict','unreviewed')
        if verdict not in ('ok','fix','uncertain','unreviewed'): verdict='unreviewed'
        if verdict in ('ok','fix'):
            try: validate_review('verify',{k:v for k,v in review.items() if k not in ('id','finish_reason')})
            except ValueError: verdict='unreviewed'
        if review.get('finish_reason')=='length': verdict='unreviewed'
        correct=record['correct']; confusion[verdict+':'+('correct' if correct else 'wrong')]+=1
        def outcome(accepted,is_correct): return 'correct' if accepted and is_correct else 'wrong' if accepted else 'abstain'
        policies['accept_original'][outcome(True,correct)]+=1
        policies['ok_only'][outcome(verdict=='ok',correct)]+=1
        # Fixed historical repair comparisons are valid ONLY for the original decisions.
        if predictions is None:
            accepted=verdict=='ok' or (verdict=='fix' and record.get('repair_answer') is not None)
            final_correct=correct if verdict=='ok' else record.get('repair_correct',False)
            policies['historical_pipeline'][outcome(accepted,final_correct)]+=1
        decisions.append({'id':record['id'],'question_id':record['question_id'],'verdict':verdict,'correct':correct})
    for counts in policies.values():
        counts['net_points']=counts['correct']-counts['wrong']
        counts['n']=len(records)
    wrong=sum(not r['correct'] for r in records); correct=len(records)-wrong
    fix_wrong=confusion['fix:wrong']; fix_correct=confusion['fix:correct']
    return {'records':len(records),'distinct_questions':len({r['question_id'] for r in records}),
            'confusion':dict(confusion),'fix_precision':fix_wrong/(fix_wrong+fix_correct) if fix_wrong+fix_correct else None,
            'fix_recall':fix_wrong/wrong if wrong else None,
            'false_fix_rate':fix_correct/correct if correct else None,'policies':dict(policies),
            'note':'Fixed-candidate offline comparison. Historical repairs cannot simulate repairs under new verifier feedback. Correlated seen questions; not a holdout.',
            'decisions':decisions}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--dataset',type=Path,required=True)
    parser.add_argument('--predictions',type=Path);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists(): raise FileExistsError(args.out)
    read=lambda p:[json.loads(s) for s in p.read_text(encoding='utf-8').splitlines() if s.strip()]
    result=score(read(args.dataset),read(args.predictions) if args.predictions else None)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='decisions'},ensure_ascii=False,indent=2))


if __name__=='__main__': main()

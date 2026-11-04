"""Offline extraction/labeling of fixed verify candidates. Not part of inference."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from evaluate import matches, read_jsonl
from datamate.llm import json_response
from datamate.prompts import TASKS, system_prompt


def build(runs, answers, rulebook):
    references={row['id']:row for row in read_jsonl(answers)}
    records=[]
    for run in runs:
        for file in sorted((run/'logs').glob('*.json')):
            log=json.loads(file.read_text(encoding='utf-8'))
            for index,event in enumerate(log.get('events',[])):
                if event.get('stage')!='verify' or not event.get('role'): continue
                payload=event['payload']; execution=payload['execution']
                if execution.get('error') or not execution.get('answer'): continue
                gold=references[log['id']]
                request={'role':'verifier','stage':'verify','system':system_prompt(rulebook),
                    'prompt':log['context']+'\n'+TASKS['verify']+'\n'+json.dumps(payload,ensure_ascii=False)}
                digest=hashlib.sha256((run.name+'\0'+log['id']+'\0'+str(index)+'\0'+payload['code']).encode()).hexdigest()
                try: old=json_response(event.get('response',''))
                except ValueError: old={'verdict':'unreviewed'}
                if (event.get('llm_info') or {}).get('finish_reason')=='length': old={'verdict':'unreviewed'}
                repair=None
                for later in log.get('events',[])[index+1:]:
                    if later.get('stage')=='execute' and not later.get('error') and later.get('answer'):
                        repair=later['answer']; break
                records.append({'id':digest,'run':run.name,'question_id':log['id'],
                    'business_id':log['question'].get('business_id'), 'request':request,
                    'candidate_answer':execution['answer'],'correct':matches(execution['answer'],gold),
                    'repair_answer':repair,'repair_correct':matches(repair,gold) if repair else None,
                    'old_review':old})
    return records


def evaluation_request(record):
    """The only model-request projection: excludes labels, old verdicts and repair outcomes."""
    request=record['request']
    if set(request)!={'role','stage','system','prompt'} or request['stage']!='verify' or request['role']!='verifier':
        raise ValueError('Invalid replay request')
    return {k:request[k] for k in ('role','stage','system','prompt')}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',type=Path,action='append',required=True)
    parser.add_argument('--answers',type=Path,required=True)
    parser.add_argument('--rulebook',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists(): raise FileExistsError(args.out)
    records=build(args.run,args.answers,args.rulebook.read_text(encoding='utf-8-sig'))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in records),encoding='utf-8')
    metadata={'records':len(records),'distinct_questions':len({r['question_id'] for r in records}),
              'distinct_businesses':len({r['business_id'] for r in records}),
              'request_note':'Explicit current prompt snapshot reconstructed from original user context/payload; not an exact capture of historical system messages.',
              'evaluation_note':'Seen development data, correlated by question/business; not an independent holdout. Labels/old verdicts are offline only.',
              'dataset_sha256':hashlib.sha256(args.out.read_bytes()).hexdigest()}
    args.out.with_suffix('.metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    print(json.dumps(metadata,indent=2))


if __name__=='__main__': main()

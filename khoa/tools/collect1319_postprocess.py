"""Offline gold-label, replay and package collection; no model calls."""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys
import unicodedata

import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.contracts import contract_instruction
from datamate.helpers import Periods
from datamate.intent_guard import intent_errors
from datamate.loader import load_business
from datamate.metrics import Intent,NotApplicable,run as metric_run
from datamate.prompts import TASKS,INTENT_EXAMPLES
from datamate.semantic import build_views
from evaluate import matches,read_jsonl
from build_pilot_training_records import messages_for,structural_flags,sha,write_jsonl
from replay_pilot_training_records import replay
from unpack_sft import unpack
from colab_collect1319_workflow import data_hashes


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--run',required=True,type=Path)
    p.add_argument('--collection',required=True,type=Path)
    p.add_argument('--data_dir',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--previous_packed',type=Path,help='Optional v2 or v1 factored SFT on Drive')
    p.add_argument('--old_run',type=Path,help='Optional archived base9B pilot run, to reuse old negative attempts')
    p.add_argument('--workers',type=int,default=2)
    p.add_argument('--resume',action='store_true')
    p.add_argument('--allow_partial',action='store_true',
                   help='Process only logs already present in an interrupted collection run')
    a=p.parse_args()
    if a.out.exists() and not a.resume:raise FileExistsError('Use --resume or a fresh postprocess directory: '+str(a.out))
    status_path=a.run/'collection_status.json'
    status=json.loads(status_path.read_text(encoding='utf-8')) if status_path.exists() else {'status':'interrupted'}
    if status['status']!='completed' and not a.allow_partial:
        raise ValueError('Finish all collection chunks before postprocessing, or use --allow_partial')
    spec=json.loads((a.collection/'manifest.json').read_text(encoding='utf-8'))
    snapshot=json.loads((a.run/'collection_snapshot.json').read_text(encoding='utf-8'))
    if sha(a.collection/'manifest.json')!=snapshot['manifest_sha256']:raise ValueError('Collection manifest changed')
    for name,digest in snapshot['sources'].items():
        if sha(ROOT/name)!=digest:raise ValueError('Inference source changed: '+name)
    def normalized_hashes(rows):
        # Drive/Linux and a Windows checkout may store the same accented filename
        # in NFD vs NFC form.  The file content hash remains authoritative.
        return {unicodedata.normalize('NFC',k):v for k,v in rows.items()}
    if normalized_hashes(data_hashes(a.data_dir,snapshot['businesses']))!=normalized_hashes(snapshot['data_sha256']):
        raise ValueError('Postprocess business data differ from the inference input')
    pool=a.collection/'postprocess_gold'
    if sha(pool/'answers.jsonl')!=spec['gold_sha256']:raise ValueError('Gold changed')
    for filename,key in (('questions.jsonl','gold_questions_sha256'),('rulebook.md','gold_rulebook_sha256'),('calendar.csv','gold_calendar_sha256')):
        if sha(pool/filename)!=spec[key]:raise ValueError('Postprocess input changed: '+filename)
    allowed_name=spec.get('allowed_ids_file','train_ids.json')
    allowed_key='allowed_ids_sha256' if 'allowed_ids_sha256' in spec else 'train_ids_sha256'
    if sha(a.collection/allowed_name)!=spec[allowed_key]:raise ValueError('Allowed source IDs changed')
    train_ids=set(json.loads((a.collection/allowed_name).read_text(encoding='utf-8')))
    qs={q['id']:q for q in read_jsonl(pool/'questions.jsonl')}
    gold={r['id']:r for r in read_jsonl(pool/'answers.jsonl')}
    expected_questions=spec['intent_questions']
    expected_code=spec['new_code_questions']
    expected_old=spec.get('old_code_questions',0)
    if set(qs)!=set(gold) or len(qs)!=expected_questions:raise ValueError('Wrong gold/ID set')
    rules=(pool/'rulebook.md').read_text(encoding='utf-8-sig');calendar=pd.read_csv(pool/'calendar.csv')
    code_ids={q['id'] for c in spec['chunks'] if c['mode']=='code'
              for q in read_jsonl(a.collection/'chunks'/c['name']/'questions.jsonl')}
    old_ids=set(qs)-code_ids
    if len(code_ids)!=expected_code or len(old_ids)!=expected_old:raise ValueError('Old/new source split mismatch')
    old_log_digest=None
    if a.old_run:
        digests=[qid+':'+sha(a.old_run/'train/logs'/f'{qid}.json') for qid in sorted(old_ids)]
        old_log_digest=hashlib.sha256('\n'.join(digests).encode()).hexdigest()
    metadata={'collection_snapshot_sha256':sha(a.run/'collection_snapshot.json'),
              'gold_sha256':sha(pool/'answers.jsonl'),
              'previous_packed_sha256':sha(a.previous_packed) if a.previous_packed else None,
              'old_log_set_sha256':old_log_digest,
              'postprocessor_sha256':sha(__file__),
              'versions':{name:importlib.metadata.version(name) for name in ('duckdb','pandas','numpy')},
              'helper_sha256':{name:sha(Path(__file__).parent/name) for name in
                  ('replay_pilot_training_records.py','build_pilot_training_records.py','unpack_sft.py')}}
    a.out.mkdir(parents=True,exist_ok=a.resume)
    meta=a.out/'postprocess_identity.json'
    if a.resume and (not meta.exists() or json.loads(meta.read_text(encoding='utf-8'))!=metadata):
        raise ValueError('Postprocess inputs or code changed; use a new output directory')
    meta.write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    records=[];pending=[];negative=[];intent_logs=defaultdict(list);seen=set();count=0
    model_identity=snapshot['merge_receipt']['identity']
    chunks=[c for c in spec['chunks'] if c['mode']=='code']
    available_code=sum(1 for c in chunks for q in read_jsonl(a.collection/'chunks'/c['name']/'questions.jsonl')
                       if (a.run/'chunks'/c['name']/'logs'/f"{q['id']}.json").exists())
    for chunk in chunks:
        folder=a.run/'chunks'/chunk['name']
        split=a.collection/'chunks'/chunk['name']
        if sha(split/'questions.jsonl')!=chunk['questions_sha256']:raise ValueError('Chunk input changed')
        batch=read_jsonl(split/'questions.jsonl')
        if not folder.exists():
            if a.allow_partial:continue
            raise FileNotFoundError(folder)
        system=(folder/'system_prompt.txt').read_text(encoding='utf-8')
        for q in batch:
            qid=q['id'];path=folder/'logs'/f'{qid}.json'
            if not path.exists():
                if a.allow_partial:continue
                raise FileNotFoundError(path)
            count+=1;log=json.loads(path.read_text(encoding='utf-8'))
            if log.get('question')!=q or not log.get('code_only'):raise ValueError('Wrong code-only log: '+qid)
            executions={(e['member'],e['attempt']):e for e in log['events'] if e.get('stage')=='execute'}
            generations=defaultdict(list)
            for event in log['events']:
                if event.get('stage')=='code':
                    payload=event.get('payload') or {};attempt=(payload.get('feedback') or {}).get('attempt',0)+1
                    generations[(payload.get('route_family'),attempt)].append(event)
            for program in (log.get('code_vote') or {}).get('programs',[]):
                for info in program.get('attempts',[]):
                    attempt=info['attempt'];execution=executions.get((program['member'],attempt))
                    if not execution or not execution.get('code'):continue
                    code=execution['code'];digest=hashlib.sha256(code.encode()).hexdigest()
                    if digest!=info.get('code_hash'):raise ValueError('Code hash mismatch: '+qid)
                    provenance={'source_id':qid,'business_id':q['business_id'],'family':program['route_family'],
                                'member':program['member'],'attempt':attempt,'log_sha256':sha(path),
                                'code_sha256':digest,'model':'adapter_v1','model_identity':model_identity}
                    prediction=execution.get('answer')
                    if execution.get('error') or not prediction or not matches(prediction,gold[qid]):
                        negative.append({**provenance,'code':code,'prediction':prediction,
                            'execution_error':execution.get('error'),'status':'negative_or_error_pending_review'})
                        continue
                    events=generations[(program['route_family'],attempt)]
                    key=(qid,program['route_family'],digest,'repair' if attempt>1 else 'generation')
                    if key in seen:continue
                    seen.add(key);flags=structural_flags(code,prediction,qid,q['business_id'])
                    if len(events)!=1:flags.append('ambiguous_generation_event')
                    row={'record_id':hashlib.sha256(repr(key).encode()).hexdigest()[:24],
                         'task':key[-1],'provenance':provenance,'gold_type':gold[qid]['type'],
                         'code':code,'quality':{'gold_match':True,'semantic_verified':False,'flags':flags}}
                    try:
                        if len(events)!=1:raise ValueError('Ambiguous generation event')
                        row['messages']=messages_for(log,events[0],system,rules)
                    except (ValueError,KeyError) as exc:
                        row['quality']['flags'].append('prompt_reconstruction: '+str(exc))
                    (pending if row['quality']['flags'] else records).append(row)
            if count%25==0 or count==available_code:
                print(f'[{count}/{available_code}] code labeled; provisional={len(records)} pending={len(pending)}',flush=True)
    old_negative_count=0
    if a.old_run:
        for index,qid in enumerate(sorted(old_ids),1):
            path=a.old_run/'train/logs'/f'{qid}.json'
            log=json.loads(path.read_text(encoding='utf-8'))
            if log.get('question')!=qs[qid] or not log.get('code_only'):
                raise ValueError('Archived pilot log does not match frozen old300: '+qid)
            executions={(e['member'],e['attempt']):e for e in log['events'] if e.get('stage')=='execute'}
            for program in (log.get('code_vote') or {}).get('programs',[]):
                for info in program.get('attempts',[]):
                    execution=executions.get((program['member'],info['attempt']))
                    if not execution or not execution.get('code'):continue
                    code=execution['code'];digest=hashlib.sha256(code.encode()).hexdigest()
                    if digest!=info.get('code_hash'):raise ValueError('Archived code hash mismatch: '+qid)
                    prediction=execution.get('answer')
                    if execution.get('error') or not prediction or not matches(prediction,gold[qid]):
                        negative.append({'source_id':qid,'business_id':qs[qid]['business_id'],
                            'family':program['route_family'],'member':program['member'],'attempt':info['attempt'],
                            'log_sha256':sha(path),'code_sha256':digest,'model':'base_9b_old_pilot',
                            'code':code,'prediction':prediction,'execution_error':execution.get('error'),
                            'status':'negative_or_error_pending_review'})
                        old_negative_count+=1
            if index%25==0 or index==len(old_ids):
                print(f'[{index}/{len(old_ids)}] archived code audited; negatives={old_negative_count}',flush=True)
    write_jsonl(a.out/'records_provisional.jsonl',records)
    write_jsonl(a.out/'records_pending_review.jsonl',pending)
    write_jsonl(a.out/'negative_attempts.jsonl',negative)
    intent_chunks=[c for c in spec['chunks'] if c['mode']=='intent']
    available_intent=sum(1 for c in intent_chunks for q in read_jsonl(a.collection/'chunks'/c['name']/'questions.jsonl')
                         if (a.run/'chunks'/c['name']/'logs'/f"{q['id']}.json").exists())
    for chunk in intent_chunks:
        folder=a.run/'chunks'/chunk['name']
        split=a.collection/'chunks'/chunk['name']
        if sha(split/'questions.jsonl')!=chunk['questions_sha256']:raise ValueError('Chunk input changed')
        for q in read_jsonl(split/'questions.jsonl'):
            path=folder/'logs'/f'{q["id"]}.json'
            if not path.exists():
                if a.allow_partial:continue
                raise FileNotFoundError(path)
            log=json.loads(path.read_text(encoding='utf-8'))
            if log.get('question')!=q:raise ValueError('Wrong intent log: '+q['id'])
            intent_logs[q['business_id']].append((q,log,path))
    intent_rows=[];intent_negative=[];counts=Counter();done=0
    task=TASKS['intent'].replace(json.dumps(INTENT_EXAMPLES,ensure_ascii=False),'[]')
    for business,rows in sorted(intent_logs.items()):
        tables,meta=load_business(a.data_dir/business);views=build_views(tables,meta)
        for q,log,path in rows:
            done+=1
            raw=log.get('intent_llm')
            events=[e for e in log.get('events',[]) if e.get('stage')=='intent' and e.get('response')]
            if raw is None or not events:
                counts['not_observed_or_invalid']+=1
                intent_negative.append({'source_id':q['id'],'business_id':business,
                    'raw_response':events[-1].get('response') if events else None,
                    'reason':log.get('intent_error') or log.get('fast_fallback') or 'intent not observed',
                    'status':'pending_review'})
            else:
                try:
                    intent=Intent.from_dict(raw)
                    issues=intent_errors(intent,q['question'],q['as_of_date'],calendar)
                    result=metric_run(intent,views,Periods(q['as_of_date'],calendar),rules)
                    if issues or isinstance(result,NotApplicable) or not matches(result,gold[q['id']]):
                        raise ValueError('Intent or metric did not pass guard/gold')
                    event=events[-1];payload=event['payload']
                    system='RUNTIME RULEBOOK:\n'+rules+'\nInterpret intent only; no final answer.\n'+contract_instruction('intent')
                    prompt=task+'\n'+log['fast_context']+'\n'+json.dumps(payload,ensure_ascii=False)
                    intent_rows.append({'record_id':hashlib.sha256(('collected-intent-v1:'+q['id']).encode()).hexdigest()[:24],
                        'source_id':q['id'],'business_id':business,'task':'intent',
                        'messages':[{'role':'system','content':system},{'role':'user','content':prompt},
                                    {'role':'assistant','content':json.dumps(intent.to_dict(),ensure_ascii=False)}],
                        'evidence':{'gold_match':True,'semantic_verified':False,'log_sha256':sha(path)}})
                    counts['matched_provisional']+=1
                except Exception as exc:
                    counts['rejected_or_pending']+=1
                    intent_negative.append({'source_id':q['id'],'business_id':business,'intent':raw,
                                            'reason':str(exc),'status':'pending_review'})
            if done%50==0 or done==available_intent:
                print(f'[{done}/{available_intent}] intent labeled; matched={len(intent_rows)}',flush=True)
    write_jsonl(a.out/'intent_provisional.jsonl',intent_rows)
    write_jsonl(a.out/'intent_rejected_pending.jsonl',intent_negative)
    if records:
        complete=(a.out/'replay/results.jsonl').exists()
        replay(a.out,pool,a.data_dir,a.workers,finalize_only=complete,resume=a.resume)
        replayed=read_jsonl(a.out/'replay/sft_replayed.jsonl')
    else:
        replayed=[];print('[0/0] no provisional code to replay',flush=True)
    previous=[]
    if a.previous_packed:
        previous=unpack(a.previous_packed,a.out/'reused_previous_sft.jsonl')
    previous_sha=sha(a.previous_packed) if a.previous_packed else None
    for row in previous:
        row.setdefault('provenance',{'origin':'previous_packed_dataset','sha256':previous_sha,
                                     'model':'see previous dataset manifest; base and/or adapter_v1'})
    provenance={r['record_id']:r['provenance'] for r in records}
    for row in replayed:row['provenance']=provenance[row['record_id']]
    for row in intent_rows:
        row['provenance']={'origin':'intent_collection','model':'adapter_v1',
                           'log_sha256':row['evidence']['log_sha256'],
                           'adapter_sha256':model_identity['adapter_files']['adapter_model.safetensors']}
    allrows=previous+replayed+[{k:v for k,v in row.items() if k!='evidence'} for row in intent_rows]
    by_id={};deduped=0
    for row in allrows:
        if row['source_id'] not in train_ids:raise ValueError('SFT source is not in train partition')
        if row['task']=='intent' and json.dumps(INTENT_EXAMPLES,ensure_ascii=False) in row['messages'][1]['content']:
            raise ValueError('Prior intent SFT includes held-out prompt examples; use the clean dataset')
        key=row['record_id']
        if key in by_id:
            if row['messages']!=by_id[key]['messages']:raise ValueError('Duplicate record ID differs')
            deduped+=1;continue
        by_id[key]=row
    output=list(by_id.values());per=Counter(r['source_id'] for r in output)
    for row in output:row['source_weight']=1/per[row['source_id']]
    output=[{**{k:v for k,v in r.items() if k!='messages'},'messages':r['messages']} for r in output]
    write_jsonl(a.out/'sft_experimental.jsonl',output)
    manifest={'code_questions':count,'intent_questions':done,'partial_collection':status['status']!='completed',
              'available_code_logs':available_code,'available_intent_logs':available_intent,
              'provisional_code':len(records),'replayed_code':len(replayed),
              'code_pending':len(pending),'negative_attempts':len(negative),'archived_negative_attempts':old_negative_count,
              'archived_old_run_used':bool(a.old_run),'intent':dict(counts),
              'reused_previous_records':len(previous),'deduplicated':deduped,'sft_records':len(output),
              'sources':len(per),'semantic_review_complete':False,'model_identity':model_identity,
              'old_model_note':'Previous data may come from base9B and v1 adapter; retain each source artifact and run snapshot.',
              'limitations':['Matching gold on one database and replay do not prove semantic generalization.',
                             'Unanswerable/literal/ambiguous candidates remain pending evidence review.',
                             'Intent examples in old production prompts overlapped validation/test; validation is not pristine.',
                             'Negative attempts are not automatically preference pairs.'],
              'artifacts':{f.name:sha(f) for f in a.out.glob('*.jsonl')}}
    (a.out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[{len(output)}/{len(output)}] experimental SFT ready; sources={len(per)}; manifest={a.out/"manifest.json"}',flush=True)


if __name__=='__main__':main()

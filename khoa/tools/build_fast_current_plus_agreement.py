"""Merge score-audited public diagnostic outputs without reading gold or running models."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'khoa'))
from datamate.agent import same_answer
from evaluate import read_jsonl
from prepare_submission import prepare

CURRENT=ROOT/'submit_public_v9/diagnostic_fast_current_replay_v1/submission.jsonl'
FAST=ROOT/'submit_public_v9/diagnostic_fast_only/submission_fast_only.jsonl'
AGREEMENT=ROOT/'submit_public_v9/diagnostic_agreement_filter/submission_agreement_filter.jsonl'
QUESTIONS=ROOT/'data_raw/public_test/questions.jsonl'
OUT=ROOT/'submit_public_v9/diagnostic_fast_current_plus_agreement'
EXPECTED={CURRENT:'6f25a46e08e5bbc429f6fed3db1e1a57ea2d814ca239936ef592217a98f0859e',
          FAST:'064032ff18f88b8e206ffee46e4602fdc687fe354343aefa4dd46697acb24e5a',
          AGREEMENT:'05739c840cc4b10c672439b34ab84f7551072ed858c0969bbacaebd0779bb0e4',
          QUESTIONS:'b33ae585ed5d4acdacbd6a2873d442e3a5673a8238b6e932827f40c48c158832'}


def digest(path):
    raw=path.read_bytes()
    # Previous diagnostics were generated with a Linux LF digest, but Windows may
    # store their exact same JSONL text as CRLF. Never normalize the current receipt.
    if path in (FAST,AGREEMENT): raw=raw.replace(b'\r\n',b'\n')
    return hashlib.sha256(raw).hexdigest()


def main():
    if OUT.exists(): raise FileExistsError(OUT)
    for path,expected in EXPECTED.items():
        if digest(path)!=expected: raise ValueError('Checksum mismatch: '+str(path))
    questions=read_jsonl(QUESTIONS)
    current={r['id']:r for r in read_jsonl(CURRENT)}
    fast={r['id']:r for r in read_jsonl(FAST)}
    agreement={r['id']:r for r in read_jsonl(AGREEMENT)}
    ids={r['id'] for r in questions}
    if len(questions)!=1000 or any(set(x)!=ids or len(x)!=1000 for x in (current,fast,agreement)):
        raise ValueError('Input IDs or question count mismatch')
    if any(agreement[qid]['type']=='abstain' or not same_answer(fast[qid],agreement[qid])
           for qid in ids if fast[qid]['type']!='abstain'):
        raise ValueError('Agreement file does not retain every old fast answer')
    supplement=[qid for qid in ids if agreement[qid]['type']!='abstain' and fast[qid]['type']=='abstain']
    if len(supplement)!=85: raise ValueError('Expected 85 answers outside original fast-only')
    overlap=[qid for qid in supplement if current[qid]['type']!='abstain']
    if len(overlap)!=1 or not same_answer(current[overlap[0]],agreement[overlap[0]]):
        raise ValueError('Overlap no longer has the expected single matching answer')
    added=[qid for qid in supplement if current[qid]['type']=='abstain']
    if len(added)!=84: raise ValueError('Expected 84 added answers')
    added_set=set(added)
    rows=[agreement[q['id']] if q['id'] in added_set else current[q['id']] for q in questions]
    OUT.mkdir(parents=True)
    working=OUT/'working_submission.jsonl'
    working.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')
    receipt=prepare(QUESTIONS,working,OUT/'submission.jsonl',1000)
    paths={}
    for qid in added:
        log=json.loads((ROOT/'khoa/results/public1000_g4_20261105_103654_087587/logs'/f'{qid}.json').read_text(encoding='utf-8'))
        paths[qid]=log.get('path')
    details={'policy':'keep all current predictions; fill only current abstentions from the agreement-filtered non-fast group',
             'source_sha256':{str(path.relative_to(ROOT)):value for path,value in EXPECTED.items()},
             'source_hash_note':'Old fast/agree hashes use LF-normalized bytes; raw local bytes may use CRLF.',
             'reported_public_scores':{'current':0.374,'fast_only':0.286,'agreement_filter':0.337},
             'score_assumptions':'All 1000 questions equally scored as (correct-wrong)/1000, same gold and portal policy; scores exact.',
             'nonfast_group':85,'nonfast_group_net':51,'overlap_count':len(overlap),
             'overlap_id':overlap[0],'overlap_answers_match':True,'added':len(added),
             'added_source_paths':dict(Counter(paths.values())),'added_ids':sorted(added),
             'predicted_public_pa_values':[0.424,0.426],
             'reading':'85-row group net is 337-286=51. One matching overlap contributes either +1 or -1, so 84 additions contribute +50 or +52.',
             'output':receipt,'gold_read':False,'new_model_calls':False,
             'limitation':'This submission combines saved outputs from different runs; it is not an executable private-test pipeline.'}
    (OUT/'diagnostic_manifest.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in details.items() if k not in ('added_ids','source_sha256')},ensure_ascii=False,indent=2))


if __name__=='__main__': main()

"""Combine a sandbox-init-only retry with unchanged predictions from the old run.

No best-of-two selection: every retry ID replaces the old infrastructure abstain,
including a newly generated abstain. Labels are opened only after this decision.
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
from evaluate import evaluate,read_jsonl,validate_prediction


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def unique_rows(path):
    rows=read_jsonl(path)
    result={row['id']:row for row in rows}
    if len(rows)!=len(result):raise ValueError(f'Duplicate IDs: {path}')
    return result


def load_baseline_logs(folder):
    return json.loads((folder/'logs_compact.json').read_text(encoding='utf-8'))


def combine(full_split,retry_split,baseline,retry_run,out):
    if out.exists():raise FileExistsError(out)
    manifest=json.loads((retry_split/'manifest.json').read_text(encoding='utf-8'))
    if digest(baseline/'submission.jsonl')!=manifest['baseline_submission_sha256']:
        raise ValueError('Baseline submission hash mismatch')
    if digest(baseline/'logs_compact.json')!=manifest['baseline_logs_sha256']:
        raise ValueError('Baseline log hash mismatch')
    if digest(full_split/'questions.jsonl')!=manifest['full_questions_sha256']:
        raise ValueError('Full question split hash mismatch')
    if digest(retry_split/'questions.jsonl')!=manifest['questions_sha256']:
        raise ValueError('Retry question split hash mismatch')
    full=unique_rows(full_split/'questions.jsonl');retry_questions=unique_rows(retry_split/'questions.jsonl')
    old=unique_rows(baseline/'submission.jsonl');new=unique_rows(retry_run/'submission.jsonl')
    logs=load_baseline_logs(baseline)
    retry_ids=set(retry_questions)
    if set(old)!=set(full) or set(new)!=retry_ids or len(full)!=manifest['full_count'] or len(new)!=manifest['count']:
        raise ValueError('Missing/extra IDs or count mismatch')
    selected={qid for qid,log in logs.items() if log.get('error_stage')=='business_init'
              and old.get(qid,{}).get('type')=='abstain' and 'clean_sales_rows' in str(log.get('error',''))}
    if selected!=retry_ids:raise ValueError('Retry set differs from sandbox startup failures')
    merged=[];provenance=[];merged_logs={}
    for index,(qid,question) in enumerate(full.items(),1):
        if qid in retry_ids:
            if retry_questions[qid]!=question:raise ValueError('Changed retry question: '+qid)
            log=json.loads((retry_run/'logs'/(qid+'.json')).read_text(encoding='utf-8'))
            if log.get('path')!='code' or not log.get('code_only') or 'code_vote' not in log or log.get('error'):
                raise ValueError('Retry question did not complete code path: '+qid+'; inspect its log')
            if log.get('question')!=question:raise ValueError('Retry log question mismatch: '+qid)
            prediction=new[qid];source='retry'
        else:
            prediction=old[qid];log=logs[qid];source='baseline'
        if not validate_prediction(prediction):raise ValueError('Invalid prediction: '+qid)
        merged.append(prediction);merged_logs[qid]=log
        provenance.append({'id':qid,'source':source})
        print(f'[{index}/{len(full)}] {qid}: {source}',flush=True)

    # Prediction selection is complete before any answer labels are read.
    gold=read_jsonl(full_split/'answers.jsonl');questions=list(full.values())
    report=evaluate(gold,merged,questions)
    old_report=evaluate(gold,list(old.values()),questions)
    subset=lambda ids:evaluate([x for x in gold if x['id'] in ids],
        [x for x in merged if x['id'] in ids],[x for x in questions if x['id'] in ids])['metrics']['all']
    by_source={}
    selection=json.loads((full_split/'selection.json').read_text(encoding='utf-8'))
    for source in sorted({x['source'] for x in selection}):
        by_source[source]=subset({x['id'] for x in selection if x['source']==source})
    summary={'scope':'Mixed-version diagnostic: old completed questions kept; only sandbox-init failures retried',
        'kept':len(full)-len(new),'replaced':len(new),'predictions':len(merged),
        'baseline_run':manifest['baseline_run'],'retry_run':str(retry_run),
        'baseline':old_report['metrics']['all'],'combined':report['metrics']['all'],
        'retry_only':subset(retry_ids),'preserved_only':subset(set(full)-retry_ids),
        'by_source':by_source,'selection_uses_gold':False,
        'all_kept_predictions_unchanged':all(old[qid]==next(row for row in merged if row['id']==qid) for qid in set(full)-retry_ids)}
    out.mkdir(parents=True);(out/'logs').mkdir()
    (out/'submission.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in merged),encoding='utf-8')
    for name,value in [('evaluation.json',report),('evaluation_by_source.json',by_source),('combined_summary.json',summary),('provenance.json',provenance)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    for qid,log in merged_logs.items():
        (out/'logs'/(qid+'.json')).write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf-8')
    receipt={'predictions':len(merged),'preserved':summary['kept'],'replaced':summary['replaced'],
        'submission_sha256':digest(out/'submission.jsonl'),'baseline_sha256':digest(baseline/'submission.jsonl'),
        'retry_sha256':digest(retry_run/'submission.jsonl'),'gold_used_for_selection':False}
    (out/'submission_manifest.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('full_split','retry_split','baseline','retry_run','out'):
        parser.add_argument('--'+name,type=Path,required=True)
    combine(**vars(parser.parse_args()))

"""Label-free replay of old model responses through the new extraction/static/sandbox path."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import sys

import pandas as pd

KHOA=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(KHOA))
from datamate.llm import code_response
from datamate.loader import load_business
from datamate.sandbox import _run_child
from datamate.verified_tools import static_tool_errors


def error_kind(text):
    for kind in ('ModuleNotFoundError','ImportError','NameError','SyntaxError','KeyError','TypeError','ValueError'):
        if kind in (text or ''): return kind
    return 'other' if text else 'none'


def replay(run_dir: Path, data_dir: Path, split_dir: Path):
    records=[]; responses=[]; executions=[]
    for path in sorted((run_dir/'logs').glob('*.json')):
        log=json.loads(path.read_text(encoding='utf-8'))
        last_code_response=None
        for event in log.get('events',[]):
            if event.get('stage')=='code':
                last_code_response=event.get('response','')
                responses.append({'id':log['id'],'text':last_code_response})
            if event.get('stage')=='execute' and event.get('error') and event.get('generation_stage')=='code':
                records.append({'id':log['id'],'business':log['question']['business_id'],
                                'as_of':log['question']['as_of_date'],'code':event.get('code',''),
                                'response':last_code_response,'old_error':event['error']})
            if event.get('stage')=='execute' and event.get('generation_stage')=='code':
                executions.append({'id':log['id'],'business':log['question']['business_id'],
                                   'code':event.get('code',''),'old_error':event.get('error'),
                                   'old_has_answer':bool(event.get('answer'))})
    extraction=Counter()
    for item in responses:
        try:
            extracted=code_response(item['text']);ast.parse(extracted)
            extraction['parseable']+=1
        except (ValueError,SyntaxError): extraction['rejected_before_execution']+=1
    old_kinds=Counter(error_kind(x['old_error']) for x in records)
    syntax_extraction=Counter()
    for item in records:
        if error_kind(item['old_error'])!='SyntaxError': continue
        try: code_response(item.get('response') or ''); syntax_extraction['now_parseable']+=1
        except ValueError: syntax_extraction['now_rejected_before_execution']+=1
    namespace=[x for x in records if error_kind(x['old_error']) in ('ModuleNotFoundError','ImportError','NameError')]
    calendar=pd.read_csv(split_dir/'calendar.csv')
    rulebook=(split_dir/'rulebook.md').read_text(encoding='utf-8-sig')
    loaded={}; replay_rows=[]
    for item in namespace:
        if item['business'] not in loaded:
            loaded[item['business']]=load_business(data_dir/item['business'])
        tables,meta=loaded[item['business']]
        problems=static_tool_errors(item['code'],tables)
        if problems:
            replay_rows.append({'id':item['id'],'old_kind':error_kind(item['old_error']),
                                'new_path':'static_blocked','new_kind':'static','static_errors':problems})
            continue
        result=_run_child(item['code'],tables,meta,calendar,item['as_of'],rulebook,20)
        replay_rows.append({'id':item['id'],'old_kind':error_kind(item['old_error']),
                            'new_path':'executed','new_kind':error_kind(result.get('error')),
                            'has_answer':bool(result.get('answer'))})
    static_rows=[]
    for item in executions:
        if item['business'] not in loaded:
            loaded[item['business']]=load_business(data_dir/item['business'])
        tables,_=loaded[item['business']]
        problems=static_tool_errors(item['code'],tables)
        if problems:
            static_rows.append({'id':item['id'],'old_has_answer':item['old_has_answer'],
                                'old_kind':error_kind(item['old_error']),'errors':problems})
    return {
        'gold_read':False,
        'code_responses':len(responses),
        'new_extraction':dict(extraction),
        'old_code_execution_errors':len(records),
        'old_error_kinds':dict(old_kinds),
        'old_syntax_error_response_replay':dict(syntax_extraction),
        'namespace_error_replays':len(namespace),
        'namespace_new_paths':dict(Counter(x['new_path'] for x in replay_rows)),
        'namespace_residual_runtime_import_or_name':sum(x['new_path']=='executed' and x['new_kind'] in ('ModuleNotFoundError','ImportError','NameError') for x in replay_rows),
        'code_executions_static_replay':len(executions),
        'static_blocked_total':len(static_rows),
        'static_blocked_old_successful_answers':sum(x['old_has_answer'] and x['old_kind']=='none' for x in static_rows),
        'static_rows':static_rows,
        'namespace_replay_rows':replay_rows,
        'note':'No answers.jsonl or evaluator is read; IDs identify local diagnostic records only and never enter inference logic.'
    }


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run_dir',required=True,type=Path)
    parser.add_argument('--data_dir',required=True,type=Path)
    parser.add_argument('--split_dir',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args()
    result=replay(args.run_dir,args.data_dir,args.split_dir)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('namespace_replay_rows','static_rows')},ensure_ascii=False,indent=2))

"""Compare fixed regression/control IDs against the archived adapter-v1 run."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from evaluate import evaluate,read_jsonl
from analyze_lora_eval import paired_report
from analyze_pilot_run import score_phase


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--run_dir',required=True,type=Path)
    p.add_argument('--package',required=True,type=Path)
    a=p.parse_args()
    status=json.loads((a.run_dir/'eval_workflow_status.json').read_text(encoding='utf-8'))
    if status['status']!='completed':raise ValueError('Inference did not complete')
    split=a.package/'diagnostic'
    questions=read_jsonl(split/'questions.jsonl')
    gold=read_jsonl(split/'answers.jsonl')
    old=read_jsonl(split/'previous_predictions.jsonl')
    current=read_jsonl(a.run_dir/'diagnostic/submission.jsonl')
    ids={q['id'] for q in questions}
    if any(len(rows)!=len(ids) or {r['id'] for r in rows}!=ids for rows in (gold,old,current)):
        raise ValueError('Diagnostic IDs differ')
    g,b,c=({r['id']:r for r in rows} for rows in (gold,old,current))
    groups=json.loads((split/'groups.json').read_text(encoding='utf-8'))
    report={'scope':'Diagnostic subset selected for previous regressions; NOT an unbiased accuracy estimate',
            'groups':{},'phase':score_phase('diagnostic',a.run_dir/'diagnostic',split)}
    for index,(name,selected) in enumerate(groups.items(),1):
        subset=[q for q in questions if q['id'] in set(selected)]
        report['groups'][name]={'before':evaluate([g[q['id']] for q in subset],[b[q['id']] for q in subset],subset)['metrics']['all'],
                               'after':evaluate([g[q['id']] for q in subset],[c[q['id']] for q in subset],subset)['metrics']['all'],
                               'paired':paired_report(subset,g,b,c)}
        print(f'[{index}/{len(groups)}] paired analysis {name}: {report["groups"][name]["after"]}',flush=True)
    output=a.run_dir/'analysis';output.mkdir(exist_ok=True)
    (output/'diagnostic_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()

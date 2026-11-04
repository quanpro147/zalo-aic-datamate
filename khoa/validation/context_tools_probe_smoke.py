"""Reproducible CLI smoke on 100 entirely synthetic questions, no gold or model service."""
import json
from pathlib import Path
import subprocess
import sys


def main():
    khoa=Path(__file__).resolve().parents[1]
    # Optional run name keeps earlier measurements; the default reproduces the first receipt.
    run_name=sys.argv[1] if len(sys.argv)>1 else 'context_tools_probe_synthetic100'
    root=khoa/'results'/run_name
    split=root/'input'
    split.mkdir(parents=True,exist_ok=True)
    questions=[]
    for i in range(10):
        name=f'synthetic_{i}'
        business=split/'data'/name
        business.mkdir(parents=True,exist_ok=True)
        # Vary table/column names; IDs are solely runner bookkeeping, never answer rules.
        (business/f'ledger_{i}.csv').write_text(
            f'entry_code_{i},date,value\nA,2026-01-01,10\nB,2026-01-02,20\n',encoding='utf-8')
        for j in range(10):
            questions.append({'id':f'synthetic_{i}_{j}','business_id':name,
                              'question':'Describe recorded entries through today', 'as_of_date':'2026-01-03'})
    (split/'questions.jsonl').write_text(''.join(json.dumps(q)+'\n' for q in questions),encoding='utf-8')
    (split/'rulebook.md').write_text('Use recorded dates and actual table rows. Never invent missing data.',encoding='utf-8')
    (split/'calendar.csv').write_text('date\n2026-01-01\n',encoding='utf-8')
    submission=root/'output/submission.jsonl'
    if submission.exists():
        raise FileExistsError('Use a fresh result directory for a new measurement: '+str(submission))
    subprocess.run([sys.executable,str(khoa/'run.py'),'--split_dir',str(split),'--backend','mock',
                    '--out',str(submission)],check=True,cwd=khoa.parent)
    logs=[json.loads(p.read_text(encoding='utf-8')) for p in (submission.parent/'logs').glob('*.json')]
    status=json.loads((submission.parent/'run_status.json').read_text())
    receipt={'questions':len(submission.read_text(encoding='utf-8').splitlines()),'logs':len(logs),
             'errors':sum(bool(x.get('error')) for x in logs),
             'probe_events':sum(sum(e['stage']=='probe' for e in x['events']) for x in logs),
             'structure_contexts':sum('MEASURED DATA STRUCTURE' in x.get('context','') for x in logs),
             'wall_seconds':status['wall_seconds'],'backend':'mock',
             'note':'Synthetic input only. Mock requests no probe checks and forces abstain; no quality score.'}
    assert receipt['questions']==receipt['logs']==receipt['probe_events']==receipt['structure_contexts']==100,receipt
    assert receipt['errors']==0,receipt
    receipt_name='context_tools_probe_mock100.json' if len(sys.argv)<=1 else run_name+'_mock100.json'
    (khoa/'validation'/receipt_name).write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__': main()

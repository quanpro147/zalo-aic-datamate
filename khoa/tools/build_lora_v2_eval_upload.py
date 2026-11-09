"""Package updated inference code and fixed diagnostic/control set for A10040."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil

from build_lora_eval_upload import ROOT, REPO, build, notebook
from build_pilot760_g4_upload import read_jsonl


def write(path,rows):
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')


def build_v2(destination):
    build(destination,'a10040',allow_updated_sources=True)
    # The inherited notebook enforces unchanged baseline source hashes and is
    # inappropriate for this explicitly modified flow; only ship the two v2 notebooks.
    (destination/'colab_lora_eval_a10040.ipynb').unlink()
    (destination/'LORA_EVAL_A10040.md').unlink()
    bundle=destination/'lora_eval'
    archived=ROOT/'results/lora_eval_a10040_20261108_082420_433359'
    changes=json.loads((ROOT/'analysis/lora_changed_outcomes_20261108.json').read_text(encoding='utf-8'))
    regression={r['id'] for r in changes if (r['old']['outcome'],r['new']['outcome']) in (('C','A'),('A','W'))}
    if len(regression)!=13:raise ValueError('Expected 13 frozen regression IDs')
    report=json.loads((archived/'analysis/lora_eval_report.json').read_text(encoding='utf-8'))
    outcomes={r['id'] for r in report['groups']['full631']['paired']['changed']
              if r['baseline']!='correct' or r['adapter']!='correct'}
    # Other correct-to-correct predictions may differ; unchanged correctness is
    # the control criterion. Selection is balanced by business and fixed hash.
    full=read_jsonl(bundle/'validation_full/questions.jsonl')
    old={r['id']:r for r in read_jsonl(archived/'validation/submission.jsonl')}
    gold={r['id']:r for r in read_jsonl(bundle/'validation_full/answers.jsonl')}
    import sys
    sys.path.insert(0,str(ROOT))
    from evaluate import matches
    groups=defaultdict(list)
    for q in full:
        if q['id'] not in regression and q['id'] not in outcomes and old[q['id']]['type']!='abstain' and matches(old[q['id']],gold[q['id']]):
            log=json.loads((archived/'validation/logs'/(q['id']+'.json')).read_text(encoding='utf-8'))
            groups[(log.get('path'),q['business_id'])].append(q['id'])
    for values in groups.values():
        values.sort(key=lambda q:hashlib.sha256(('control-v2:'+q).encode()).hexdigest())
    control=[]
    for route,quota in (('code',6),('fast+code',8),('fast',8),('extended_fast',4)):
        picked=[]
        keys=sorted(k for k in groups if k[0]==route)
        while len(picked)<quota:
            available=False
            for key in keys:
                if groups[key] and len(picked)<quota:
                    picked.append(groups[key].pop(0));available=True
            if not available:raise ValueError('Insufficient controls for '+route)
        control.extend(picked)
    selected=regression|set(control)
    diagnostic=bundle/'diagnostic';diagnostic.mkdir()
    qs=[q for q in full if q['id'] in selected]
    write(diagnostic/'questions.jsonl',qs)
    write(diagnostic/'answers.jsonl',[gold[q['id']] for q in qs])
    write(diagnostic/'previous_predictions.jsonl',[old[q['id']] for q in qs])
    write(bundle/'v1_predictions.jsonl',[old[q['id']] for q in full])
    for n in ('rulebook.md','calendar.csv'):shutil.copy2(bundle/'validation_full'/n,diagnostic/n)
    (diagnostic/'groups.json').write_text(json.dumps({'regression13':sorted(regression),'control26':sorted(control)},indent=2),encoding='utf-8')
    base=json.loads((bundle/'baseline_snapshot.json').read_text(encoding='utf-8'))
    sources={name:hashlib.sha256((destination/name).read_bytes()).hexdigest()
             for name in base['source_hashes'] if name=='run.py' or name.startswith('datamate/')}
    updated={'source_hashes':sources,'changed_from_baseline':[n for n,h in sources.items() if h!=base['source_hashes'][n]]}
    (bundle/'updated_sources.json').write_text(json.dumps(updated,indent=2),encoding='utf-8')
    shutil.copy2(ROOT/'tools/analyze_lora_diagnostic.py',destination/'tools/analyze_lora_diagnostic.py')
    nb=notebook('a10040')
    for cell in nb['cells']:
        source=''.join(cell['source'])
        source=source.replace('lora_eval_a10040_', 'lora_diag39_a10040_')
        source=source.replace("'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','21600'",
            "'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','7200','--updated_sources',PACKAGE/'updated_sources.json','--diagnostic_only'")
        source=source.replace("'khoa/tools/analyze_lora_eval.py'", "'khoa/tools/analyze_lora_diagnostic.py'")
        source=source.replace("analysis/lora_eval_report.json", "analysis/diagnostic_report.json")
        source=source.replace('smoke20, full631 = residual460 + direct171', '13 câu hồi quy + 26 control (39 câu)')
        cell['source']=source.splitlines(keepends=True)
        if cell['cell_type']=='code':compile(source,'diagnostic-notebook','exec')
    (destination/'colab_lora_diagnostic_a10040.ipynb').write_text(json.dumps(nb,ensure_ascii=False,indent=1),encoding='utf-8')
    # Full631 uses the updated-flow manifest and an explicitly selected adapter;
    # it is a separate notebook so diagnostic does not consume a full-run budget.
    full_nb=notebook('a10040')
    for cell in full_nb['cells']:
        source=''.join(cell['source']).replace('lora_eval_a10040_', 'lora_v2_eval_a10040_')
        source=source.replace("TRAIN_RUN_NAME='lora_a100_20261108_023203_335385'",
                              "TRAIN_RUN_NAME='REPLACE_WITH_COMPLETED_V2_TRAIN_RUN'")
        source=source.replace("'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','21600'",
            "'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','21600','--updated_sources',PACKAGE/'updated_sources.json'")
        source=source.replace("'--package',PACKAGE,'--run_dir',RUN],'analyze'",
            "'--package',PACKAGE,'--run_dir',RUN,'--reference_predictions',PACKAGE/'v1_predictions.jsonl'],'analyze'")
        cell['source']=source.splitlines(keepends=True)
        if cell['cell_type']=='code':compile(source,'v2-full-eval','exec')
    (destination/'colab_lora_v2_full631_a10040.ipynb').write_text(json.dumps(full_nb,ensure_ascii=False,indent=1),encoding='utf-8')
    shutil.copy2(ROOT/'LORA_V2_A100_GUIDE.md',destination/'LORA_V2_A100_GUIDE.md')
    paths=sorted(p for p in destination.rglob('*') if p.is_file() and p.name!='LORA_EVAL_UPLOAD_MANIFEST.json')
    manifest={'version':'v2-diagnostic-and-full','profile':'a10040','counts':{'regression':13,'control':26},
              'files':{p.relative_to(destination).as_posix():{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths}}
    manifest['total_bytes']=sum(x['bytes'] for x in manifest['files'].values())
    (destination/'LORA_EVAL_UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(f'[39/39] diagnostic package ready: {destination}; {manifest["total_bytes"]/1048576:.2f} MiB',flush=True)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,default=ROOT/'drive_upload_lora_v2_eval_a10040_clean_v1/khoa')
    build_v2(p.parse_args().output)

"""Mix verified Round-4 records with deterministic lineage rehearsal and package A10080 training."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import tempfile

from build_lora_v2_train_upload import build, assert_no_holdout_sources
from unpack_sft import unpack

ROOT=Path(__file__).resolve().parents[1];REPO=ROOT.parent
LINEAGE=ROOT/'drive_upload_docker_v4/docker_bundle/training_code/data/sft'
PARENT_RUN='lora_v2_a100_20261112_144332_752036'
PARENT_SUBDIR='checkpoint-0021'


def read_jsonl(path):return [json.loads(x) for x in path.read_text(encoding='utf-8-sig').splitlines() if x.strip()]
def write_jsonl(path,rows):path.write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in rows),encoding='utf-8')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def refresh_upload_manifest(folder):
    receipt=folder/'UPLOAD_MANIFEST.json'
    old=json.loads(receipt.read_text(encoding='utf-8')) if receipt.exists() else {}
    files={}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path!=receipt:
            files[path.name]={'bytes':path.stat().st_size,'sha256':sha(path)}
    old.update(files=files,bytes=sum(v['bytes'] for v in files.values()),
               parent_run=PARENT_RUN,parent_subdir=PARENT_SUBDIR,
               notebook_patched_after_pack=True)
    receipt.write_text(json.dumps(old,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--new',type=Path,nargs='+',default=[REPO/'training/round4_codex_v1/sft_round4_codex.jsonl'])
    p.add_argument('--dataset_out',type=Path,default=REPO/'training/round4_final_v1')
    p.add_argument('--upload_out',type=Path,default=ROOT/'drive_upload_round4_train_a10080_v1')
    p.add_argument('--rehearsal_ratio',type=int,default=3)
    a=p.parse_args()
    if a.dataset_out.exists() or a.upload_out.exists():raise FileExistsError('Use fresh round4 output paths')
    new=[]
    for path in a.new:new.extend(read_jsonl(path))
    new_by_id={}
    for row in new:
        if row['record_id'] in new_by_id and new_by_id[row['record_id']]!=row:raise ValueError(f'Conflicting new record {row["record_id"]}')
        new_by_id[row['record_id']]=row
    new=list(new_by_id.values());new_sources={r['source_id'] for r in new}
    public={json.loads(x)['id'] for x in (REPO/'data_raw/public_test/questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if x.strip()}
    if new_sources&public:raise ValueError('Public source leaked into Round4 data')
    lineage=[];teacher=[]
    with tempfile.TemporaryDirectory(prefix='round4_unpack_') as tmp:
        tmp=Path(tmp)
        for index,package in enumerate(sorted(LINEAGE.glob('*/dataset_factored.json')),1):
            rows=unpack(package,tmp/f'{index}.jsonl');lineage.extend(rows)
            if package.parent.name.startswith('teacher_'):teacher.extend(rows)
    # Deduplicate newest-first, and never rehearse a source newly supervised in Round4.
    by_record={}
    for row in lineage:
        if row['source_id'] not in new_sources:by_record[row['record_id']]=row
    teacher_ids={r['record_id'] for r in teacher if r['record_id'] in by_record}
    forced=[by_record[x] for x in sorted(teacher_ids)]
    remaining=[r for key,r in sorted(by_record.items()) if key not in teacher_ids]
    random.Random(20261114).shuffle(remaining)
    target=max(len(forced),len(new)*a.rehearsal_ratio)
    rehearsal=forced+remaining[:max(0,target-len(forced))]
    rows=[];seen=set()
    for row in new+rehearsal:
        if row['record_id'] in seen:continue
        seen.add(row['record_id']);rows.append(row)
    per=Counter(r['source_id'] for r in rows)
    for row in rows:row['source_weight']=1/per[row['source_id']]
    assert_no_holdout_sources(rows,allow_validation_round4=True)
    if {r['source_id'] for r in rows}&public:raise ValueError('Public leak after rehearsal')
    a.dataset_out.mkdir(parents=True);data=a.dataset_out/'sft_round4_final.jsonl';write_jsonl(data,rows)
    manifest={'version':'round4-final-sft-v1','parent_run':PARENT_RUN,'parent_subdir':PARENT_SUBDIR,
              'new_records':len(new),'new_sources':len(new_sources),'rehearsal_records':len(rehearsal),
              'forced_teacher_rehearsal':len(forced),'records':len(rows),'sources':len(per),
              'tasks':dict(Counter(r['task'] for r in rows)),'learning_rate':2e-5,'epochs':1,
              'validation_round4_is_training':True,'public_overlap':0,'output_sha256':sha(data)}
    (a.dataset_out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    build(a.upload_out,data,allow_validation_round4=True)
    notebook=a.upload_out/'khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb'
    nb=json.loads(notebook.read_text(encoding='utf-8'));changes=0
    for cell in nb['cells']:
        source=''.join(cell.get('source',[]))
        revised=source.replace("PARENT_RUN_NAME='lora_a100_20261108_023203_335385'",f"PARENT_RUN_NAME='{PARENT_RUN}'")
        revised=revised.replace("PARENT=ROOT/'khoa/results'/PARENT_RUN_NAME/'adapter_final'",f"PARENT=ROOT/'khoa/results'/PARENT_RUN_NAME/'{PARENT_SUBDIR}'")
        if revised!=source:cell['source']=revised.splitlines(keepends=True);changes+=1
    if changes!=1:raise ValueError(f'Expected one parent cell, changed {changes}')
    notebook.write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    guide=a.upload_out/'khoa/lora_v2_train/ROUND4_RUN.md'
    guide.write_text(f'''# Round 4 — A100 80 GB

1. Copy folder `khoa/lora_v2_train` into `MyDrive/ZAIC/khoa/lora_v2_train`.
2. Keep `{PARENT_RUN}/{PARENT_SUBDIR}` on Drive.
3. Open `colab_train_lora_v2_a100.ipynb` on A100 80 GB and Run all.
4. This starts a fresh optimizer/scheduler, warm-starts the adapter, and trains one epoch at LR 2e-5.
5. After completion, use the separate public1000 package; set its `TRAIN_RUN_NAME` to the new run and `ADAPTER_SUBDIR='adapter_final'`.

Validation631 is intentionally labeled training in Round 4. Never report it as unseen evaluation. Public1000 remains excluded and is the adapter release gate: keep only a policy score above 0.636.
''',encoding='utf-8')
    refresh_upload_manifest(a.upload_out/'khoa/lora_v2_train')
    print(json.dumps(manifest,ensure_ascii=False,indent=2),flush=True)
    print('TRAIN UPLOAD:',a.upload_out/'khoa/lora_v2_train',flush=True)

if __name__=='__main__':main()

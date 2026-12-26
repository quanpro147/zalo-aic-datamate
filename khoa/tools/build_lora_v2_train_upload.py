"""Prepare compact warm-start SFT bundle; input is the finalized v2 dataset."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_lora_a100_upload import ROOT, cells, pack_rows

REPO=ROOT.parent


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def notebook():
    result=cells()
    for cell in result:
        s=''.join(cell['source'])
        s=s.replace('LoRA pilot — Qwen3.5-9B trên A10040/A10080', 'LoRA v2 warm-start — A10040/A10080')
        s=s.replace('462 record từ212 câu, dataset experimental đã replay.',
                    'Dữ liệu v2 thử nghiệm: v1 + intent + ví dụ unanswerable đã kiểm tra hẹp.')
        s=s.replace("PACKAGE=ROOT/'khoa/lora_a100'", "PACKAGE=ROOT/'khoa/lora_v2_train'\nPARENT_RUN_NAME='lora_a100_20261108_023203_335385'\nPARENT=ROOT/'khoa/results'/PARENT_RUN_NAME/'adapter_final'\nassert (PARENT/'adapter_config.json').exists(), 'Thiếu adapter gốc trên Drive'")
        s=s.replace("('lora_a100_'+datetime.now()", "('lora_v2_a100_'+datetime.now()")
        s=s.replace("'--rank','16','--learning_rate','0.00005','--save_steps','10','--require_fast_kernels'",
                    "'--rank','16','--learning_rate','0.00002','--save_steps','10','--require_fast_kernels',\n         '--init_adapter',str(PARENT)")
        s=s.replace("    print(traceback.format_exc(),flush=True)\nfinally:",
                    "    print(traceback.format_exc(),flush=True)\n    raise\nfinally:")
        cell['source']=s.splitlines(keepends=True)
        if cell['cell_type']=='code':compile(s,'v2-train-notebook','exec')
    return {'cells':result,'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},
            'accelerator':'GPU'},'nbformat':4,'nbformat_minor':5}


def holdout_ids():
    """Public test and validation631 IDs never enter training, labeled or not."""
    ids={}
    for name,path in (('public_test',REPO/'data_raw/public_test/questions.jsonl'),
                      ('validation',REPO/'training/splits_v1/validation/questions.jsonl')):
        if not path.exists():raise FileNotFoundError(f'Holdout list missing, refusing to build: {path}')
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.strip():ids[json.loads(line)['id']]=name
    return ids


def assert_no_holdout_sources(rows,allow_validation_round4=False):
    ids=holdout_ids()
    if allow_validation_round4:
        ids={qid:split for qid,split in ids.items() if split!='validation'}
    leaked={}
    for row in rows:
        for key in ('source_id','record_id'):
            if row.get(key) in ids:leaked.setdefault(ids[row[key]],set()).add(row[key])
    if leaked:
        raise ValueError('Training data contains holdout questions: '+
                         ', '.join(f'{k}={len(v)} (e.g. {sorted(v)[0]})' for k,v in leaked.items()))


def build(out,data,allow_validation_round4=False):
    destination=out/'khoa/lora_v2_train'
    if destination.exists():raise FileExistsError(destination)
    rows=[json.loads(line) for line in data.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    assert_no_holdout_sources(rows,allow_validation_round4=allow_validation_round4)
    destination.mkdir(parents=True)
    for name in ('train_lora_a100.py','requirements-train.txt','requirements-train-kernels.txt','train_kernels.py'):
        shutil.copy2(ROOT/name,destination/name)
    for name in ('install_train_kernels.py','unpack_sft.py'):
        shutil.copy2(ROOT/'tools'/name,destination/name)
    packed=pack_rows(rows);packed['original_jsonl_sha256']=digest(data)
    (destination/'dataset_factored.json').write_text(json.dumps(packed,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    (destination/'colab_train_lora_v2_a100.ipynb').write_text(json.dumps(notebook(),ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    shutil.copy2(data.parent/'manifest.json',destination/'DATA_MANIFEST.json')
    shutil.copy2(ROOT/'LORA_V2_A100_GUIDE.md',destination/'README.md')
    manifest={'records':len(rows),'sources':len({r['source_id'] for r in rows}),
              'original_sft_sha256':digest(data),'semantic_verified':False,
              'files':{p.name:{'bytes':p.stat().st_size,'sha256':digest(p)} for p in sorted(destination.iterdir())}}
    manifest['bytes']=sum(x['bytes'] for x in manifest['files'].values())
    (destination/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(f'[{len(rows)}/{len(rows)}] warm-start package: {destination}; {manifest["bytes"]/1048576:.2f} MiB',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,default=ROOT/'drive_upload_lora_v2_train_a100_clean_v1')
    p.add_argument('--data',type=Path,default=REPO/'training/pilot_v2_experimental_clean/sft_v2.jsonl')
    p.add_argument('--allow_validation_round4',action='store_true',
                   help='Round 4 only: validation631 becomes labeled training; public remains blocked')
    a=p.parse_args();build(a.out,a.data,a.allow_validation_round4)

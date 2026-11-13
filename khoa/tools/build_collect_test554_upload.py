"""Build a self-contained Colab package for collecting the 405 test residuals."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from build_collect1319_upload import build as build_base

ROOT=Path(__file__).resolve().parents[1]
REPO=ROOT.parent


def rewrite_notebook(path,replacements):
    nb=json.loads(path.read_text(encoding='utf-8'))
    for cell in nb.get('cells',[]):
        cell['source']=[replace_all(line,replacements) for line in cell.get('source',[])]
    path.write_text(json.dumps(nb,ensure_ascii=False,indent=1),encoding='utf-8')


def replace_all(text,replacements):
    for old,new in replacements:text=text.replace(old,new)
    return text


def build(out):
    build_base(out)
    dest=out/'khoa'
    shutil.rmtree(dest/'collect1319')
    shutil.copytree(REPO/'training/collect_test554_v1',dest/'collect_test554')
    shutil.copy2(ROOT/'requirements-train.txt',dest/'collect_test554/requirements-train.txt')
    shutil.copy2(ROOT/'tools/build_continuation_sft.py',dest/'tools/build_continuation_sft.py')
    collect=dest/'colab_collect1319.ipynb';collect_new=dest/'colab_collect_test554.ipynb'
    collect.rename(collect_new)
    rewrite_notebook(collect_new,[
        ("COLLECTION=ROOT/'khoa/collect1319'","COLLECTION=ROOT/'khoa/collect_test554'"),
        ("('collect1319_'+PROFILE+", "('collect_test554_'+PROFILE+"),
        ("datamate_data/collect1319","datamate_data/collect_test554"),
        ('Thu dữ liệu train 1.319 câu','Thu dữ liệu từ 405 câu test residual'),
        ('1.319 lượt intent và 1.019 câu mới sinh ba slot code; 300 log code cũ được giữ để ghép sau.',
         '405 lượt intent và 405 câu sinh ba slot code. Gold chỉ được đọc ở bước CPU sau khi inference hoàn tất.'),
    ])
    process=dest/'colab_process_collect1319.ipynb';process_new=dest/'colab_process_collect_test554.ipynb'
    process.rename(process_new)
    rewrite_notebook(process_new,[
        ("COLLECTION=ROOT/'khoa/collect1319'","COLLECTION=ROOT/'khoa/collect_test554'"),
        ("RUN_NAME='REPLACE_WITH_COMPLETED_COLLECTION_RUN'","RUN_NAME='REPLACE_WITH_COMPLETED_TEST_COLLECTION_RUN'"),
        ("TRAIN_BUNDLE_NAME='collect1319_training_bundle'","TRAIN_BUNDLE_NAME='test554_continuation_training_bundle'"),
        ("packed_candidates=[ROOT/'khoa/lora_v2_train/dataset_factored.json',ROOT/'khoa/lora_a100/dataset_factored.json']",
         "packed_candidates=[ROOT/'khoa/collect1319_training_bundle/khoa/lora_v2_train/dataset_factored.json',ROOT/'khoa/lora_v2_train/dataset_factored.json']"),
        ("'--out',OUT,'--previous_packed',previous,'--workers','2']",
         "'--out',OUT,'--workers','2']"),
        ("print('DATA:',OUT/'sft_experimental.jsonl')",
         "CONT=OUT/'continuation';CONT.mkdir(exist_ok=False)\nCONT_DATA=CONT/'sft_continuation.jsonl'\nlogged([PYTHON,'khoa/tools/build_continuation_sft.py','--new_sft',OUT/'sft_experimental.jsonl',\n        '--previous_packed',previous,'--out',CONT_DATA,'--rehearsal_records','400'])\nprint('DATA:',CONT_DATA)"),
        ("logged([PYTHON,'khoa/tools/build_lora_v2_train_upload.py','--out',TRAIN_OUT,'--data',OUT/'sft_experimental.jsonl'])",
         "logged([PYTHON,'khoa/tools/build_lora_v2_train_upload.py','--out',TRAIN_OUT,'--data',CONT_DATA])"),
        ("old_run=ROOT/'khoa/results/pilot760_g4_9b_20261107_165207_203906'",
         "old_run=ROOT/'khoa/results/__NO_ARCHIVED_OLD_TEST_RUN__'"),
        ("print('Không thấy log 300 câu cũ trên Drive: vẫn ghép SFT cũ, nhưng không gom lại negative cũ.',flush=True)",
         "print('Không dùng log train cũ cho partition test.',flush=True)"),
        ("replacement='PACKAGE=ROOT/'+repr('khoa/'+TRAIN_BUNDLE_NAME+'/khoa/lora_v2_train')",
         "replacement='PACKAGE=ROOT/'+repr('khoa/'+TRAIN_BUNDLE_NAME+'/khoa/lora_v2_train')"),
        ("nbpath.write_text(json.dumps(nb,ensure_ascii=False,indent=1),encoding='utf-8')",
         "\nfor cell in nb['cells']:\n    cell['source']=[line.replace(\"PARENT_RUN_NAME='lora_a100_20261108_023203_335385'\",\"PARENT_RUN_NAME='lora_v2_a100_20261109_111710_122053'\").replace(\"'--learning_rate','0.00002'\",\"'--learning_rate','0.00001'\") for line in cell['source']]\nnbpath.write_text(json.dumps(nb,ensure_ascii=False,indent=1),encoding='utf-8')"),
        ('Xử lý dữ liệu đã thu trên CPU','Xử lý 405 câu test residual trên CPU'),
    ])
    guide=dest/'COLLECT_TEST554_GUIDE.md'
    guide.write_text('''# Thu test residual để tiếp tục fine-tune\n\n'
1. Đây là 405/554 câu test không đi qua extended-fast. Sau khi dùng gold để tạo SFT, toàn bộ test 554 không còn là holdout.\n'
2. Trên GPU thứ hai mở `colab_collect_test554.ipynb`. Adapter collector mặc định là adapter v1; không ảnh hưởng run 250 step đang chạy. Điền `RESUME_RUN_NAME` nếu phiên bị ngắt.\n'
3. Chỉ khi `collection_status.json` là `completed`, chạy `colab_process_collect_test554.ipynb` bằng CPU và điền `RUN_NAME`. Bước này gold-match, replay, ghép toàn bộ record test mới với 400 record rehearsal cân bằng từ dataset 3.989 records cũ, rồi sinh training bundle mới.\n'
4. Đợi run `lora_v2_a100_20261109_111710_122053` hoàn tất và có `adapter_final`. Mở notebook train trong `test554_continuation_training_bundle`. Nó dùng `--init_adapter` từ adapter 250-step, LR `1e-5`, optimizer/scheduler mới. Không dùng `--resume` vì SHA dữ liệu đã đổi.\n'
5. Kiểm tra `manifest.json`, `records_pending_review.jsonl` và số records trước khi train. Validation 631 vẫn dùng để so sánh; test 554 không được dùng để báo chất lượng nữa.\n'''.replace("'\n",'\n'),encoding='utf-8')
    manifest_path=dest/'COLLECT1319_UPLOAD_MANIFEST.json'
    files=sorted(f for f in dest.rglob('*') if f.is_file() and f!=manifest_path)
    manifest={'version':'collect-test554-upload-v1','files':{f.relative_to(dest).as_posix():
        {'bytes':f.stat().st_size,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()} for f in files}}
    manifest['total_bytes']=sum(x['bytes'] for x in manifest['files'].values())
    manifest_path.rename(dest/'COLLECT_TEST554_UPLOAD_MANIFEST.json')
    (dest/'COLLECT_TEST554_UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(f'Package ready: {dest}; {manifest["total_bytes"]/1048576:.2f} MiB',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=ROOT/'drive_upload_collect_test554_v1')
    build(p.parse_args().out)

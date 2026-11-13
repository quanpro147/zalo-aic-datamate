"""Package training scripts and losslessly factored pilot messages; no ZIP/model."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT.parent/'training/pilot_records_v1/replay/sft_replayed.jsonl'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pack_rows(rows):
    systems, prefixes, grouped = {}, {}, defaultdict(list)
    for row in rows:
        grouped[row['source_id']].append(row)
    for qid, group in grouped.items():
        prefixes[qid] = os.path.commonprefix([r['messages'][1]['content'] for r in group])
    packed = []
    for row in rows:
        system = row['messages'][0]['content']
        sid = hashlib.sha256(system.encode()).hexdigest()
        systems[sid] = system
        packed.append({**{k: v for k, v in row.items() if k != 'messages'},
                       'messages_index': list(row).index('messages'),
                       'system_id': sid, 'user_suffix': row['messages'][1]['content'][len(prefixes[row['source_id']]):],
                       'assistant': row['messages'][2]['content']})
    return {'version': 'factored-sft-v1', 'systems': systems, 'user_prefixes': prefixes, 'records': packed}


def cells():
    def code(text):
        compile(text, 'lora-a100-notebook', 'exec')
        return {'cell_type': 'code', 'metadata': {}, 'execution_count': None, 'outputs': [], 'source': text.splitlines(keepends=True)}
    def md(text):
        return {'cell_type': 'markdown', 'metadata': {}, 'source': text.splitlines(keepends=True)}
    return [
        md('# LoRA pilot — Qwen3.5-9B trên A10040/A10080\n462 record từ212 câu, dataset experimental đã replay. Một epoch, assistant-only loss và cân bằng theo câu nguồn. Không dùng môi trường vLLM để train.\n'),
        code('''from google.colab import drive
drive.mount('/content/drive')
from pathlib import Path
from datetime import datetime
import subprocess,sys,os,json,traceback
ROOT=Path('/content/drive/MyDrive/ZAIC')
PACKAGE=ROOT/'khoa/lora_a100'
RESUME_RUN_NAME=''  # điền tên lora_a100_... cũ để tiếp tục checkpoint hoàn tất gần nhất
RUNS=ROOT/'khoa/results'
RUN=RUNS/RESUME_RUN_NAME if RESUME_RUN_NAME else RUNS/('lora_a100_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
if RESUME_RUN_NAME: assert RUN.is_dir(),RUN
else: RUN.mkdir(parents=True,exist_ok=False)
ENV=Path('/content/zaic_train_env');PYTHON=ENV/'bin/python'
os.environ.update(TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='1',PYTHONUNBUFFERED='1')
print('Run:',RUN)
print(subprocess.check_output(['nvidia-smi'],text=True))
'''),
        code('''def logged(command,name):
    with (RUN/(name+'.log')).open('a',encoding='utf-8') as log:
        with subprocess.Popen([str(x) for x in command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1) as process:
            for line in process.stdout:
                print(line,end='',flush=True);log.write(line);log.flush()
            status=process.wait()
    if status: raise RuntimeError(f'{name} failed: {status}; see {RUN/(name+".log")}')

# Colab may lack working ensurepip. Re-run without pip to repair even a partial
# venv; inherit the kernel's pip/torch, and install only through the venv Python.
logged([sys.executable,'-m','venv','--without-pip','--system-site-packages',ENV],'create_env')
logged([PYTHON,'-c','import sys,pip;from pathlib import Path;assert Path(sys.prefix).resolve()==Path(sys.argv[1]).resolve();assert sys.prefix!=sys.base_prefix;print("Venv ready:",sys.prefix,"pip:",pip.__version__)',ENV],'create_env')
logged([PYTHON,'-m','pip','install','-r',PACKAGE/'requirements-train.txt'],'install_train')
logged([PYTHON,PACKAGE/'install_train_kernels.py','--requirements',PACKAGE/'requirements-train-kernels.txt'],'install_kernels')
logged([PYTHON,'-m','pip','freeze'],'train_environment')
logged([PYTHON,PACKAGE/'unpack_sft.py','--package',PACKAGE/'dataset_factored.json','--out','/content/pilot_sft.jsonl'],'unpack_sft')
'''),
        md('## Train\nA10040 tự chọnQLoRA NF4; A10080 chọnBF16 LoRA. Đo đủ token, giữ nguyên context và báo record vượt32768; không truncate. Backward trên mẫu dài nhất phải pass trước khi cập nhật adapter. Hoàn tất thì lưu adapter, kiểm load lại, flush Drive và trảGPU.\n'),
        code('''from google.colab import runtime
checkpoints=sorted(p for p in RUN.glob('checkpoint-*') if (p/'checkpoint_state.json').exists())
assert not RESUME_RUN_NAME or checkpoints,'Run cũ chưa có checkpoint hoàn tất; để RESUME_RUN_NAME trống và tạo run mới'
command=[PYTHON,PACKAGE/'train_lora_a100.py','--data','/content/pilot_sft.jsonl','--output',RUN,
         '--mode','auto','--max_length','32768','--epochs','1','--grad_accum','16',
         '--rank','16','--learning_rate','0.00005','--save_steps','10','--require_fast_kernels']
if checkpoints: command += ['--resume',checkpoints[-1]]
# The notebook creates RUN for logs, while the trainer needs an explicitly allowed
# pre-existing empty run. --output_created_by_notebook permits logs only.
command += ['--output_created_by_notebook']
try:
    logged(command,'training')
    print('ADAPTER:',RUN/'adapter_final')
    print('STATUS:',(RUN/'train_status.json').read_text())
except BaseException:
    (RUN/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
    print(traceback.format_exc(),flush=True)
finally:
    print('Đã lưu:',RUN,flush=True)
    drive.flush_and_unmount()
    runtime.unassign()
'''),
    ]


def build(out):
    destination = out/'khoa/lora_a100'
    if destination.exists():
        raise FileExistsError(destination)
    destination.mkdir(parents=True)
    for name in ('train_lora_a100.py', 'requirements-train.txt', 'requirements-train-kernels.txt', 'train_kernels.py'):
        shutil.copy2(ROOT/name, destination/name)
    shutil.copy2(ROOT/'tools/install_train_kernels.py', destination/'install_train_kernels.py')
    shutil.copy2(ROOT/'tools/unpack_sft.py', destination/'unpack_sft.py')
    rows = [json.loads(line) for line in DATA.read_text(encoding='utf-8').splitlines() if line.strip()]
    packed = pack_rows(rows)
    packed['original_jsonl_sha256'] = digest(DATA)
    (destination/'dataset_factored.json').write_text(json.dumps(packed, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    notebook = {'cells': cells(), 'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}, 'accelerator': 'GPU'}, 'nbformat': 4, 'nbformat_minor': 5}
    (destination/'colab_train_lora_a100.ipynb').write_text(json.dumps(notebook, ensure_ascii=False, indent=1)+'\n', encoding='utf-8')
    shutil.copy2(ROOT/'TRAIN_LORA_A100.md', destination/'README.md')
    manifest = {'records': len(rows), 'sources': len({r['source_id'] for r in rows}),
                'original_sft_sha256': digest(DATA), 'semantic_verified': False,
                'files': {p.name: {'bytes': p.stat().st_size, 'sha256': digest(p)} for p in sorted(destination.iterdir())}}
    manifest['bytes'] = sum(x['bytes'] for x in manifest['files'].values())
    (destination/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    print(f'[{len(rows)}/{len(rows)}] packaged {destination}; {manifest["bytes"]/1048576:.2f} MiB', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT/'drive_upload_lora_a100_v1')
    build(parser.parse_args().out)

"""Local: build the Drive upload folder `docker_bundle` + Colab notebook that assembles the Docker image.

The bundle holds sources, Docker scripts and all training data/evidence that exist locally; model weights
and Colab training-run folders are taken from Drive by the notebook. Public-test material is never copied.
"""
from __future__ import annotations
import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]            # khoa/
REPO = ROOT.parent
NOTEBOOK = 'colab_build_docker.ipynb'
INFERENCE = ('run.py', 'start_servers.py', 'stop_servers.py', 'warmup_servers.py', 'monitor_vram.py',
             'runtime_profiles.py', 'colab_public_workflow.py', 'colab_lora_eval_workflow.py', 'colab_pilot_workflow.py',
             'setup_colab.py', 'precache.py', 'prepare_submission.py', 'evaluate.py', 'export_debug.py', 'selector4b.py')
INFERENCE_TOOLS = ('summarize_public_run.py', 'selector_public_items.py', 'build_selector_data.py')
SKIP_SRC = ('results', 'remote', 'drive_upload_*', '*_bundle', '__pycache__', 'docker_build*', '*.pyc',
            'public1000_split', 'samples*', 'analysis', '*.zip', 'server_logs', '.pytest_cache')
COLLECTIONS = ('results/collect1319_g4_coder_20261108_145817_172190', 'results/collect_test554_a10040_20261110_003940_743430',
               'results/collect_round4_g4_coder_20261114_024317_026220')
KEEP_BIG = ('sft_continuation.jsonl',)
# Builders of the rejected public-abstain experiment (trained on public questions) are not part of the solution.
DOCS = ('README.md', 'LORA_V2_A100_GUIDE.md', 'COLLECT1319_GUIDE.md', 'AGENT_FLOW.md', 'EXTENDED_FAST_PATH.md',
        'DEBT_BINDING.md')
EXCLUDE_TRAINING = ('FINAL_TEACHER_CONTINUATION_GUIDE.md', 'build_public_abstain_codex_sft.py',
                    'build_final_public_continuation_sft.py', 'predict.sh')                 # raw dataset of the cont102 run
SFT = {'v1_lora_a100': 'drive_upload_lora_a100_v1/khoa/lora_a100/dataset_factored.json',
       'v2_clean': 'drive_upload_lora_v2_train_a100_clean_v1/khoa/lora_v2_train/dataset_factored.json',
       'collect1319': 'collect1319_training_bundle/khoa/lora_v2_train/dataset_factored.json',
       'teacher_codex_h1': 'drive_upload_codex_teacher_fixed/khoa/lora_v2_train/dataset_factored.json',
       'teacher_claude_h2': 'drive_upload_claude_h2_train_v2/khoa/lora_v2_train/dataset_factored.json',
       'round4': 'drive_upload_round4_train_a10080_complete_v2/khoa/lora_v2_train/dataset_factored.json'}
TEACHER = ('hard_collect1319_ids.jsonl', 'h2_test554_ids.json', 'claude_h2_programs', 'claude_h2_continuation_v1',
           'codex_verified_v3')
# Round 4: verified new records (collection-derived + teacher/contract programs) that were mixed into `round4`.
ROUND4 = ('collect_round4_v1', 'collect_round4_inputs', 'round4_codex_v3', 'round4_final45_v2', 'round4_manual_tail_v1',
          'round4_remaining_contract_v4', 'round4_remaining45.json', 'round4_remaining_candidate_audit.jsonl',
          'round4_rule_intent_matches.jsonl')
# Round 4 was trained as one run resumed on another GPU; the resume driver/trainer are packaged with the source.
MOLAB = ('train_lora_molab.py', 'train_kernels.py', 'run_molab_resume.py', 'install_kernels_molab.py',
         'monitor_resources.py', 'unpack_sft.py', 'requirements-train.txt', 'requirements-train-kernels.txt')


def skip(rel, patterns):
    return any(fnmatch.fnmatch(part, pat) for part in Path(rel).parts for pat in patterns)


def copy_tree(src, dst, patterns=(), max_mb=None, keep=()):
    n = 0
    for p in sorted(src.rglob('*')):
        rel = p.relative_to(src)
        if p.is_dir() or skip(rel, patterns):
            continue
        if max_mb and p.stat().st_size > max_mb * 2**20 and p.name not in keep:
            continue
        (dst / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, dst / rel); n += 1
    return n


def code(text):
    compile(text, 'docker-notebook', 'exec')
    return {'cell_type': 'code', 'metadata': {}, 'execution_count': None, 'outputs': [], 'source': text.splitlines(True)}


def md(text):
    return {'cell_type': 'markdown', 'metadata': {}, 'source': text.splitlines(True)}


SETUP = r'''from google.colab import drive
drive.mount('/content/drive')
import json, os, subprocess, sys, shutil, hashlib, time
from pathlib import Path
ROOT = Path('/content/drive/MyDrive/ZAIC')           # chỉnh nếu Drive khác
BUNDLE = ROOT/'khoa/docker_bundle'
if (ROOT/'khoa/docker_bundle.zip').exists():   # một file zip upload nhanh hơn 4.000 file lẻ
    BUNDLE = Path('/content/docker_bundle')
    if not (BUNDLE/'src/run.py').exists():
        subprocess.run(['unzip','-q','-o',str(ROOT/'khoa/docker_bundle.zip'),'-d','/content'], check=True)
RESULTS = ROOT/'khoa/results'
FINAL_RUN, FINAL_SUBDIR = 'round4_molab_20261115_from0160', 'checkpoint-0414'
RESUME_SEGMENTS = ('lora_v2_a100_20261114_071730_113063', 'round4_molab_20261114_from0040')  # same run, resumed twice
SELECTOR_RUN = 'selector4b_20261110_180828_112799'
TEAM_TAG = 'zaic2026_datamate_fithcmus-6:final'
ARCHIVE = 'zaic2026_datamate_fithcmus-6.tar.gz'
BASE_IMAGE = 'vllm/vllm-openai:v0.33.0'
OUT_DRIVE = ROOT/'docker_submission_c0414'                 # tar.gz + md5 + size được chép vào đây
W = Path('/content/dockerbuild'); W.mkdir(exist_ok=True)
for p in (BUNDLE/'src/run.py', RESULTS/FINAL_RUN/FINAL_SUBDIR/'adapter_model.safetensors',
          RESULTS/SELECTOR_RUN/'verifier/adapter_final/adapter_model.safetensors'):
    assert p.exists(), p
free = shutil.disk_usage('/content').free/2**30
print('GPU:', subprocess.run(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader'],capture_output=True,text=True).stdout.strip(), '| free disk GiB:', round(free))
assert free > 140, 'Cần >140 GiB đĩa trống (A100 80GB / G4 runtime)'
def sh(cmd, log=None):
    print('$', cmd, flush=True)
    with subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, executable='/bin/bash') as p:
        for line in p.stdout:
            print(line, end='', flush=True)
            if log: open(log,'a').write(line)
        if p.wait(): raise RuntimeError(f'failed ({p.returncode}): {cmd}')
'''

BASE = r'''# 1) Base image (crane, không cần Docker daemon) + kiểm python/site-packages của image
sh('cd /content && curl -sL https://github.com/google/go-containerregistry/releases/download/v0.20.6/go-containerregistry_Linux_x86_64.tar.gz | tar -xz crane && ./crane version')
if not (W/'base.tar').exists():
    sh(f'/content/crane pull --platform linux/amd64 {BASE_IMAGE} {W}/base.tar.part && mv {W}/base.tar.part {W}/base.tar')
sh(f'python {BUNDLE}/docker/image_writer.py inspect {W}/base.tar --out {W}/base_inspect.json > /dev/null')
base = json.loads((W/'base_inspect.json').read_text())
print('python', base['python'], base['site_packages'], '| entrypoint', base['entrypoint'])
have = base['distributions']
for k in ('vllm','torch','transformers','numpy','requests','pandas','duckdb','openpyxl','python-calamine','nvidia-ml-py','huggingface-hub'):
    print(f'{k:16s}', have.get(k))
'''

PYLIB = r'''# 2) /code/pylib: chỉ các gói image chưa có (wheel đúng python của image, không đụng torch/vllm)
need = {'pandas':'pandas==2.2.3','numpy':'numpy==2.2.6','python-dateutil':'python-dateutil==2.9.0.post0','pytz':'pytz==2025.2',
        'tzdata':'tzdata==2025.2','six':'six==1.17.0','openpyxl':'openpyxl==3.1.5','et-xmlfile':'et_xmlfile==2.0.0',
        'python-calamine':'python-calamine==0.4.0','duckdb':'duckdb==1.3.2','requests':'requests==2.32.4',
        'nvidia-ml-py':'nvidia-ml-py==12.575.51'}
missing = [spec for name, spec in need.items() if name not in have]
PYLIB = W/'pylib'
if PYLIB.exists(): shutil.rmtree(PYLIB)
PYLIB.mkdir()
pyver = base['python'].replace('.','')
if missing:
    sh(f"{sys.executable} -m pip install -q --target {PYLIB} --python-version {base['python']} --implementation cp --abi cp{pyver} "
       f"--platform manylinux_2_28_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 --platform any "
       f"--only-binary=:all: --no-deps " + ' '.join(missing))
(PYLIB/'INSTALLED.json').write_text(json.dumps({'base_image': BASE_IMAGE, 'installed_here': missing,
    'from_base_image': {k: have.get(k) for k in need if k in have} | {k: have.get(k) for k in ('vllm','torch','transformers')}}, indent=2))
print('pylib:', missing or 'nothing missing')
'''

MODELS = r'''# 3) Model: 9B gốc đúng revision -> merge adapter c0414 (round 4); 4B đúng revision -> merge verifier (GPU, venv PEFT)
ENV = Path('/content/zaic_merge_env'); PY = ENV/'bin/python'
if not PY.exists():
    sh(f'{sys.executable} -m venv --without-pip --system-site-packages {ENV}')
sh(f'{PY} -m pip install -q -r {BUNDLE}/training_code/requirements.txt')
for repo, rev, dst in (('Qwen/Qwen3.5-9B','c202236235762e1c871ad0ccb60c8ee5ba337b9a', W/'base_9b'),
                       ('Qwen/Qwen3.5-4B','851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a', W/'base_4b')):
    if not (dst/'.zaic_revision').exists():
        sh(f"""{PY} -c "from huggingface_hub import snapshot_download as s; s('{repo}', revision='{rev}', local_dir='{dst}', max_workers=16); open('{dst}/.zaic_revision','w').write('{rev}')" """)
CODER = W/'models/qwen35_9b_datamate'; VERIFIER = W/'models/qwen35_4b_verifier_merged'
(W/'models').mkdir(exist_ok=True)
if not (CODER/'merge_complete.json').exists():
    sh(f'cd {BUNDLE}/src && {PY} tools/merge_pilot_lora.py --training_run {RESULTS/FINAL_RUN} --adapter_subdir {FINAL_SUBDIR} '
       f'--base_model {W}/base_9b --output {CODER} --receipt {W}/merge_9b_receipt.json')
if not (VERIFIER/'merge_complete.json').exists():
    sh(f'cd {BUNDLE}/src && {PY} tools/merge_verifier_4b.py --base_model {W}/base_4b '
       f'--adapter {RESULTS/SELECTOR_RUN}/verifier/adapter_final --output {VERIFIER}')
sh(f'du -sh {CODER} {VERIFIER}')
'''

ASSEMBLE = r'''# 4) Dựng /code (không gồm weights) + data_manifest.json
CODE = W/'code'
if CODE.exists(): shutil.rmtree(CODE)
sh(f'python {BUNDLE}/docker/assemble.py --bundle {BUNDLE} --results {RESULTS} --final_run {FINAL_RUN} '
   f'--final_subdir {FINAL_SUBDIR} --selector_run {SELECTOR_RUN} --pylib {W}/pylib --coder_model {CODER} '
   f'--verifier_model {VERIFIER} --out {CODE} --resume_segments ' + ' '.join(RESUME_SEGMENTS))
sh(f'cd {CODE} && find . -maxdepth 2 | sort | head -60 && du -sh {CODE}')
'''

SMOKE = r'''# 5) (Khuyên chạy, G4/A100) Smoke test predict pipeline ngoài Docker trên 8 câu public, offline.
#    Dùng venv vLLM 0.33 của project (giống image). Bỏ qua cell này nếu chỉ muốn build.
RUN_SMOKE = True
if RUN_SMOKE:
    STATE = W/'setup_state.json'
    sh(f'cd {BUNDLE}/src && {sys.executable} setup_colab.py restore --assets_dir {ROOT.parent}/ZAIC_assets --state_file {STATE} --coder_only --profile a10040')
    PYV = json.loads(STATE.read_text())['python']
    data = Path('/content/smoke_data'); res = Path('/content/smoke_result')
    shutil.rmtree(res, ignore_errors=True); data.mkdir(exist_ok=True)
    for name in ('questions.jsonl','rulebook.md','calendar.csv'):
        shutil.copy2(ROOT/'khoa/public1000_split'/name, data/name)
    qs = [json.loads(l) for l in (data/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if l.strip()]
    keep = qs[:8]
    (data/'data').mkdir(exist_ok=True)
    for b in sorted({q['business_id'] for q in keep}):
        if not (data/'data'/b).exists(): shutil.copytree(ROOT/'data_raw/public_test/data'/b, data/'data'/b)
    env = (f'DATAMATE_CODE={CODE} DATAMATE_DATA={data} DATAMATE_RESULT={res} DATAMATE_LIMIT=8 DATAMATE_SINGLE_GPU=1 '
           f'PYTHONPATH={CODE}/src:{CODE}/pylib HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0')
    os.symlink(W/'models', CODE/'models') if not (CODE/'models').exists() else None
    sh(f'cd {CODE}/src && env {env} {PYV} {CODE}/src/pipeline.py', log=str(W/'smoke.log'))
    (CODE/'models').unlink()
    rows = [json.loads(l) for l in (res/'submission.jsonl').read_text().splitlines()]
    logs = sorted((res/'logs').glob('*.json'))
    rec = json.loads(logs[0].read_text())
    print(len(rows), 'rows', [r['type'] for r in rows]); print('log fields:', [k for k in rec if k != 'trace'])
    assert len(rows) == 8 and len(logs) == 8 and {'id','answer','elapsed_ms','thinking'} <= set(rec)
'''

WRITE = r'''# 6) Ghi image (docker save format) -> pigz -> .tar.gz, MD5, kích thước tar chưa nén
sh('which pigz || apt-get -qq install -y pigz > /dev/null')
if (CODE/'models').is_symlink(): (CODE/'models').unlink()     # left over if the smoke test stopped early
assert not (CODE/'models').exists()
OUT = W/ARCHIVE
sh(f'set -o pipefail; python {BUNDLE}/docker/image_writer.py write {W}/base.tar '
   f'--layer {CODER}:/code/models/qwen35_9b_datamate --layer {VERIFIER}:/code/models/qwen35_4b_verifier_merged '
   f'--layer {CODE}:/code --tag {TEAM_TAG} 2> {W}/image_writer.log | pigz -p 8 > {OUT}')
print(open(W/'image_writer.log').read()[-1500:])
info = json.loads(open(W/'image_writer.log').read().strip().splitlines()[-1])
sh(f'cd {W} && md5sum {ARCHIVE} > {ARCHIVE}.md5 && cat {ARCHIVE}.md5')
size = info['uncompressed_tar_bytes']
assert size < 100e9, size
(W/'UNCOMPRESSED_TAR_BYTES.txt').write_text(str(size))
print('uncompressed .tar bytes:', size, '| .tar.gz GiB:', round(OUT.stat().st_size/2**30, 2))
'''

UPLOAD = r'''# 7) Kiểm tar.gz đọc lại được, rồi chép lên Drive
sh(f'cd {W} && pigz -dc {ARCHIVE} | tar -t | head -5 && md5sum -c {ARCHIVE}.md5')
OUT_DRIVE.mkdir(parents=True, exist_ok=True)
for name in (ARCHIVE, ARCHIVE+'.md5', 'UNCOMPRESSED_TAR_BYTES.txt'):
    sh(f'cp {W}/{name} {OUT_DRIVE}/{name}')
drive.flush_and_unmount()
print('XONG. Trên Drive: share file', ARCHIVE, '(Anyone with the link), dán link + MD5 vào trang Test Solution.')
'''


def notebook():
    cells = [md('# Build Docker image DataMate (FITHCMUS-6) không cần Docker daemon\n'
                'Runtime: **G4** (Blackwell, giống 5090, để smoke test) hoặc A100 80GB; cần >140 GiB đĩa và ~40 GB Drive trống. '
                'Upload `docker_bundle` vào `MyDrive/ZAIC/khoa/docker_bundle`, rồi Run all. Kết quả: `MyDrive/ZAIC/docker_submission_c0414/`.\n'),
             code(SETUP), md('## 1. Base image\n'), code(BASE), md('## 2. pylib\n'), code(PYLIB),
             md('## 3. Model\n'), code(MODELS), md('## 4. /code\n'), code(ASSEMBLE), md('## 5. Smoke test\n'), code(SMOKE),
             md('## 6. Ghi image\n'), code(WRITE), md('## 7. Drive\n'), code(UPLOAD)]
    return {'cells': cells, 'metadata': {'accelerator': 'GPU', 'kernelspec': {'display_name': 'Python 3', 'name': 'python3'},
            'language_info': {'name': 'python'}}, 'nbformat': 4, 'nbformat_minor': 5}


def build(out):
    b = out / 'docker_bundle'
    if b.exists():
        raise FileExistsError(b)
    src = b / 'src'; (src / 'tools').mkdir(parents=True)
    for name in INFERENCE:
        shutil.copy2(ROOT / name, src / name)
    shutil.copytree(ROOT / 'datamate', src / 'datamate', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in INFERENCE_TOOLS + ('merge_pilot_lora.py', 'merge_verifier_4b.py'):
        shutil.copy2(ROOT / 'tools' / name, src / 'tools' / name)
    shutil.copy2(ROOT / 'train_lora_a100.py', src / 'train_lora_a100.py')     # merge_pilot_lora imports it
    for name in ('requirements.txt', 'requirements-gpu.txt', 'requirements-train.txt'):  # setup_colab (smoke test)
        shutil.copy2(ROOT / name, src / name)
    shutil.copy2(ROOT / 'docker' / 'pipeline.py', src / 'pipeline.py')
    d = b / 'docker'; d.mkdir()
    for name in ('predict.sh', 'pipeline.py', 'image_writer.py', 'assemble.py', 'README.md', 'requirements.txt',
                 'Dockerfile.reference'):
        shutil.copy2(ROOT / 'docker' / name, d / name)
    (d / 'predict.sh').write_bytes((d / 'predict.sh').read_bytes().replace(b'\r\n', b'\n'))
    t = b / 'training_code'; t.mkdir()
    shutil.copy2(ROOT / 'docker' / 'TRAINING_README.md', t / 'README.md')
    shutil.copy2(ROOT / 'docker' / 'reproduce_training.py', t / 'reproduce_training.py')
    (t / 'train.sh').write_bytes(b'#!/usr/bin/env bash\n# Prints the full reproduction chain; add --run to execute it.\n'
                                 b'set -euo pipefail\ncd "$(dirname "$0")"\npython3 reproduce_training.py "$@"\n')
    reqs = (ROOT / 'requirements-train.txt').read_text(encoding='utf-8') + '\n# fast kernels\n' + \
        (ROOT / 'requirements-train-kernels.txt').read_text(encoding='utf-8')
    (t / 'requirements.txt').write_text(reqs, encoding='utf-8')
    n = 0
    for f in sorted(ROOT.iterdir()):
        if f.suffix == '.md' and f.name not in DOCS:
            continue                       # internal notes (machine names, personal paths) stay out of the image
        if f.is_file() and f.suffix in ('.py', '.txt', '.md', '.sh') and f.name not in EXCLUDE_TRAINING:
            (t / 'src').mkdir(exist_ok=True); shutil.copy2(f, t / 'src' / f.name); n += 1
    for sub in ('datamate', 'tools', 'tests'):
        n += copy_tree(ROOT / sub, t / 'src' / sub, ('__pycache__', '*.pyc') + tuple(EXCLUDE_TRAINING))
    (t / 'configs').mkdir()
    for nb in sorted(ROOT.glob('colab_*.ipynb')):
        shutil.copy2(nb, t / 'configs' / nb.name)
    data = t / 'data'
    counts = {'src_files': n,
              'provided_train': copy_tree(REPO / 'data_raw/train', data / 'provided_train'),
              'splits': copy_tree(REPO / 'training/splits_v1', data / 'splits_v1')}
    for name in ('collect1319_v1', 'collect_test554_v1'):
        counts[name] = copy_tree(REPO / 'training' / name, data / 'collection' / name)
    for name in ROUND4:
        p = REPO / 'training' / name
        if p.is_dir():
            counts[name] = copy_tree(p, data / 'round4' / name)
        else:
            (data / 'round4').mkdir(parents=True, exist_ok=True); shutil.copy2(p, data / 'round4' / name)
    molab = t / 'src' / 'molab_resume'; molab.mkdir(parents=True)
    for name in MOLAB:
        shutil.copy2(ROOT / 'molab_round4_resume_v1' / name, molab / name)
    for rel in COLLECTIONS:
        counts[Path(rel).name] = copy_tree(ROOT / rel, data / 'collection' / Path(rel).name,
                                           ('server_logs',), max_mb=40, keep=KEEP_BIG)
    for name, rel in SFT.items():
        (data / 'sft' / name).mkdir(parents=True)
        shutil.copy2(ROOT / rel, data / 'sft' / name / 'dataset_factored.json')
        manifest = (ROOT / rel).parent / 'DATA_MANIFEST.json'
        if manifest.exists():
            shutil.copy2(manifest, data / 'sft' / name / 'DATA_MANIFEST.json')
    for name in TEACHER:
        p = REPO / 'training/teacher_v1' / name
        if p.is_dir():
            copy_tree(p, data / 'teacher' / name, ('rehearsal_*', 'previous_*'))
        else:
            (data / 'teacher').mkdir(parents=True, exist_ok=True); shutil.copy2(p, data / 'teacher' / name)
    copy_tree(REPO / 'training/selector4b_v1', data / 'selector4b_v1', ('public_abstain_items.jsonl',))
    # Guard: nothing from the public test may be packaged as training material.
    import re
    public = {json.loads(l)['id'] for l in (REPO / 'data_raw/public_test/questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if l.strip()}
    leaked = {}
    for p in data.rglob('*'):
        if p.is_file() and p.suffix in ('.json', '.jsonl', '.py', '.txt', '.md'):
            hits = public & set(re.findall(r'q_[0-9a-f]{12}', p.read_text(encoding='utf-8', errors='ignore')))
            if hits:
                leaked[str(p.relative_to(b))] = len(hits)
    if leaked:
        raise ValueError('public-test IDs found in training material: ' + json.dumps(leaked)[:2000])
    nb = notebook()
    (ROOT / NOTEBOOK).write_text(json.dumps(nb, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    shutil.copy2(ROOT / NOTEBOOK, b / NOTEBOOK)
    files = [p for p in b.rglob('*') if p.is_file()]
    shutil.make_archive(str(out / 'docker_bundle'), 'zip', root_dir=out, base_dir='docker_bundle')
    print(json.dumps({'bundle': str(b), 'files': len(files), 'MiB': round(sum(p.stat().st_size for p in files) / 2**20, 1),
                      **counts}, indent=1))
    return b, public


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=ROOT / 'drive_upload_docker_v5')
    build(p.parse_args().out)

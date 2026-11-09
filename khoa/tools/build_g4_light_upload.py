"""Small G4 update folder; reuse business tables already present on Google Drive."""
import hashlib
import json
from pathlib import Path
import shutil
import argparse

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser()
parser.add_argument('--output_root',type=Path,default=ROOT/'drive_upload_g4_light')
args=parser.parse_args()
dest=args.output_root/'khoa'
if dest.exists(): raise FileExistsError(dest)
dest.mkdir(parents=True)
files=('run.py','start_servers.py','stop_servers.py','warmup_servers.py','monitor_vram.py',
       'runtime_profiles.py','colab_public_workflow.py','setup_colab.py','precache.py',
       'prepare_submission.py','evaluate.py','export_debug.py','requirements.txt',
       'requirements-gpu.txt')
for name in files: shutil.copy2(ROOT/name,dest/name)
shutil.copytree(ROOT/'datamate',dest/'datamate',ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo'))
shutil.copytree(ROOT/'samples100_v2',dest/'samples100_v2')
(dest/'tools').mkdir()
for name in ('analyze_code_vote.py','compare_m0.py'):
    shutil.copy2(ROOT/'tools'/name,dest/'tools'/name)
for name in ('extended_fast_g4_light_100_20261106_164721_615283',
             'v10_routes_v2_100_20261106_094203_713773','v10_100_20261105_175628_241717',
             'v10_routes_100_20261106_055956_037051'):
    folder=dest/'comparison_baselines'/name
    folder.mkdir(parents=True)
    for file in ('submission.jsonl','run_status.json','public_run_snapshot.json'):
        shutil.copy2(ROOT/'results'/name/file,folder/file)

nb=json.loads((ROOT/'colab_extended_fast_g4_100.ipynb').read_text(encoding='utf-8'))
for cell in nb['cells']:
    text=''.join(cell['source'])
    text=text.replace("BASELINE_RUN_NAMES=[", "BASELINE_RUN_NAMES=['extended_fast_g4_light_100_20261106_164721_615283',  # PA 0.76\n                    ")
    text=text.replace("comparison.append('extended_fast_v2='", "comparison.append('general_contracts_v3='")
    if cell['cell_type']=='code' and "'stage_train_data'" in text:
        old=text[:text.index("run_logged([PROJECT_PYTHON,'khoa/precache.py'")]
        new="""# Reuse tables already on Drive; gold is not passed to inference.
needed={json.loads(line)['business_id'] for line in (SAMPLE_SPLIT/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
candidates=[ROOT/'khoa/sample100_v2_data',ROOT/'data_raw/train/data',ROOT/'data_raw/train/train/data',ROOT/'data_raw/train']
SOURCE_DATA=next((p for p in candidates if all((p/b).is_dir() for b in needed)),None)
assert SOURCE_DATA is not None, 'Thiếu bảng dữ liệu trên Drive. Giữ khoa/sample100_v2_data từ gói cũ hoặc data_raw/train/data.'
print('Dùng lại dữ liệu Drive:',SOURCE_DATA)
stage="import json,shutil,sys; from pathlib import Path; src,dst=map(Path,sys.argv[1:3]); businesses=json.loads(sys.argv[3]); [shutil.copytree(src/b,dst/b,dirs_exist_ok=True) for b in businesses]; print('Staged businesses:',len(businesses))"
run_logged([PROJECT_PYTHON,'-c',stage,str(SOURCE_DATA),str(DATA_DIR),json.dumps(sorted(needed))],'stage_train_data')
"""
        text=text.replace(old,new)
    text=text.replace("'extended_fast_g4_100_'","'general_contracts_v3_g4_100_'")
    cell['source']=text.splitlines(keepends=True)
    if cell['cell_type']=='code': compile(text,'g4-light-notebook','exec')
nb['cells'][0]['source']=("# General metric contracts v3 — 100 mẫu v2 trên G4\n"
    "SQL JSON được thực thi và định dạng bởi runtime; sales phục hồi ô trống trước lọc; "
    "contract doanh thu/list/trend/ca, công nợ, nhập hàng/lợi nhuận, tồn kho/hạn dùng; "
    "quy đổi theo nguồn và ngày snapshot. SQL/Pandas dùng cùng canonical tables. K=3, 2 repair/slot, 6 worker; "
    "lập kế hoạch trong từng generator, không thêm 3 request plan riêng. "
    "So baseline mới PA0.76 và ba run cũ. Gold chỉ đọc sau inference.\n").splitlines(keepends=True)
(dest/'colab_extended_fast_g4_100.ipynb').write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
(dest/'UPLOAD_README.txt').write_text(
    'Copy/merge these files into MyDrive/ZAIC/khoa; replace matching source files.\n'
    'Keep existing sample100_v2_data, results and ZAIC_assets.\n'
    'Open colab_extended_fast_g4_100.ipynb, select G4, RESUME_RUN_NAME empty, Run all.\n'
    'Business tables are reused from khoa/sample100_v2_data or data_raw/train/data.\n'
    'Bundled baselines contain submissions/metadata only; historical latency requires old logs on Drive.\n',encoding='utf-8')
hashes={p.relative_to(dest).as_posix():{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in dest.rglob('*') if p.is_file()}
manifest={'files':len(hashes),'bytes':sum(x['bytes'] for x in hashes.values()),'sha256':hashes,
          'requires_existing':'Business tables on Drive and MyDrive/ZAIC_assets'}
(dest/'UPLOAD_MANIFEST.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({'folder':str(dest),'files':manifest['files'],'MiB':round(manifest['bytes']/1048576,3)},indent=2))

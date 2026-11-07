"""Build the G4 sample100_v2 notebook from the current extended-fast experiment.

The GPU settings differ, while the split, prompts, vote and repair budgets are kept.
"""
import json
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'colab_extended_fast_100.ipynb'
target=ROOT/'colab_extended_fast_g4_100.ipynb'
nb=json.loads(source.read_text(encoding='utf-8'))
config=next(c for c in nb['cells'] if "GPU_MIB=int(" in ''.join(c['source']))
text=''.join(config['source'])
old=("assert 38000<=GPU_MIB<70000, f'Notebook này yêu cầu A100 40GB (>=38000 và <70000 MiB), đang có {GPU_MIB} MiB'\n"
     "PROFILE_NAME='a10040'; PROFILE=PROFILES[PROFILE_NAME].copy(); WORKERS=min(4,PROFILE['workers'])")
new=("GPU_NAME=subprocess.check_output(['nvidia-smi','--query-gpu=name','--format=csv,noheader'],text=True).splitlines()[0]\n"
     "assert GPU_MIB>=90000, f'Cần G4 96GB: đang có {GPU_NAME}, {GPU_MIB} MiB'\n"
     "PROFILE_NAME='g4'; PROFILE=PROFILES[PROFILE_NAME].copy()\n"
     "WORKERS=6  # 6 câu song song; mỗi câu tối đa 3 slot, tổng request model được chặn ở 6\n"
     "assert 1<=WORKERS<=PROFILE['max_num_seqs']")
if old not in text: raise ValueError('A100 GPU configuration anchor changed')
text=text.replace(old,new).replace("'extended_fast_100_'","'extended_fast_g4_100_'")
text=text.replace("print('V10 diagnostic questions:',question_count,'| GPU MiB:',GPU_MIB,'| Profile:',PROFILE_NAME)",
    "print('Diagnostic questions:',question_count,'| GPU:',GPU_NAME,GPU_MIB,'MiB | Profile:',PROFILE_NAME,'| workers:',WORKERS)")
config['source']=text.splitlines(keepends=True)
nb['cells'][0]['source']=("# Extended fast v2 — 100 mẫu v2 trên Colab G4 96GB\n"
    "Cùng samples100_v2 và ba baseline; profile g4, 6 worker, KV coder/verifier 16/6 GiB, "
    "prefill 8192/4096. K=3 chase, tối đa 2 repair/slot, 360 giây/câu. "
    "Gold chỉ đọc sau inference. Footprint G4 không đại diện mỗi card 32GB của máy chấm.\n").splitlines(keepends=True)
nb['cells'][1]['source']=("## Mount Drive và cấu hình G4\n"
    "Chọn GPU G4 trong Colab; notebook kiểm tra card 96GB trước khi tải model. "
    "Giữ RESUME_RUN_NAME='' cho source mới. Compile cache được lưu riêng theo GPU/driver.\n").splitlines(keepends=True)
nb['cells'][8]['source']=("## Chạy và so sánh đúng 100 mẫu v2\n"
    "6 worker; 3 slot/câu; mỗi slot tối đa 1 lượt đầu + 2 repair. "
    "Sau inference tự chấm và so ba baseline, lưu debug, dừng server rồi trả GPU.\n").splitlines(keepends=True)

# Reuse the actual Blackwell preflight already used by the public G4 notebook.
g4=json.loads((ROOT/'colab_g4.ipynb').read_text(encoding='utf-8'))
preflight=next(c for c in g4['cells'] if c['cell_type']=='code' and "'blackwell_preflight'" in ''.join(c['source']))
restore=next(i for i,c in enumerate(nb['cells']) if c['cell_type']=='code' and "'restore_assets'" in ''.join(c['source']))
nb['cells'].insert(restore+1,json.loads(json.dumps(preflight)))
for cell in nb['cells']:
    if cell['cell_type']=='code':
        cell['execution_count']=None
        cell['outputs']=[]
        compile(''.join(cell['source']),str(target),'exec')
content=''.join(''.join(c['source']) for c in nb['cells'])
for required in ("PROFILE_NAME='g4'",'WORKERS=6',"'--expected_questions','100'",
                 "'--code_vote_strategy','chase'","'--max_retries','2'",'comparison_baselines',
                 "'blackwell_preflight'",'extended_fast_g4_100_'):
    if required not in content: raise ValueError('G4 notebook missing '+required)
target.write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print(target)

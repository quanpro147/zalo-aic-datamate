"""Build the A100 sample100_v2 v10 notebook from the audited diagnostic template."""
from pathlib import Path
import json


ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'colab_sample100_v2.ipynb'
target=ROOT/'colab_v10_100.ipynb'


def lines(text):
    return text.splitlines(keepends=True)


nb=json.loads(source.read_text(encoding='utf-8'))
nb['cells'][0]['source']=lines("""# DataMate v10 routes — code-vote trên 100 mẫu (Colab A100 40 GB)
Chạy ba route độc lập: Pandas schema-first, SQL query-plan và decomposition. Chỉ phát hành khi ít nhất hai route family đồng ý; mỗi slot lỗi được sửa tối đa một lần. Không dùng compute-plan hay 4B review code. Gold chỉ được đọc sau inference.
""")
nb['cells'][1]['source']=lines("""## 1. Mount Drive và cấu hình
Để tiếp tục run bị ngắt, điền đúng `RESUME_RUN_NAME` rồi Run all. Để trống sẽ tạo run mới. Notebook yêu cầu A100 40 GB: 4 worker, context 32768, KV 9B/4B = 6/1.5 GiB.
""")
cell2=''.join(nb['cells'][2]['source'])
cell2=cell2.replace("sample100v2_'+datetime", "v10_routes_v2_100_'+datetime")
cell2=cell2.replace("WORKERS=PROFILE['workers']", "WORKERS=min(4,PROFILE['workers'])")
cell2=cell2.replace("'Diagnostic questions:'", "'V10 diagnostic questions:'")
nb['cells'][2]['source']=lines(cell2)
nb['cells'][8]['source']=lines("""## 4. Chạy v10 routes, chấm offline, phân tích ngưỡng và tự trả GPU
Workflow chạy smoke rồi đủ 100 câu với `K=3, min_votes=2, zero_min_votes=3, min_route_families=2, strategy=routes`. Sau inference, evaluator và `analyze_code_vote.py` mới đọc gold. Server luôn được dừng trong workflow và runtime được trả trong `finally`.
""")
cell9=''.join(nb['cells'][9]['source'])
needle="'--diagnostic_answers','--time_budget','300'"
replacement=("'--diagnostic_answers','--time_budget','300','--code_vote','--code_vote_k','3',"
             "'--code_vote_min','2','--code_vote_zero_min','3','--code_vote_strategy','routes',"
             "'--code_vote_min_families','2','--workers',str(WORKERS)")
if needle not in cell9:
    raise ValueError('Template workflow command changed')
cell9=cell9.replace(needle,replacement)
analysis=("    run_logged([PROJECT_PYTHON,'khoa/tools/analyze_code_vote.py','--run_dir',str(RUN_DIR),"
          "'--split_dir',str(SAMPLE_SPLIT),'--out',str(RUN_DIR/'code_vote_analysis.json')],'analyze_code_vote')\n")
anchor="    metrics=json.loads((RUN_DIR/'evaluation.json').read_text())['metrics']['all']\n"
cell9=cell9.replace(anchor,anchor+analysis)
cell9=cell9.replace("HOÀN TẤT DIAGNOSTIC:","HOÀN TẤT V10 DIAGNOSTIC:")
nb['cells'][9]['source']=lines(cell9)
target.write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print(target)

# Calibration notebook (PLAN_V10_VOTE section 4): same workflow on the 300 train-only
# code-routed questions of khoa/calib300_code (tools/build_calibration_split.py).
calib=json.loads(json.dumps(nb))
swaps=[("ROOT/'khoa/samples100_v2'","ROOT/'khoa/calib300_code'"),
       ("question_count==100","question_count==300"),
       ("Cần đúng 100 câu","Cần đúng 300 câu"),
       ("'--expected_questions','100','--total_budget','7200'","'--expected_questions','300','--total_budget','21600'"),
       ("manifest['predictions']==100","manifest['predictions']==300"),
       ("v10_routes_v2_100_","v10_calib300_v3_")]
for old,new in swaps:
    hits=0
    for cell in calib['cells']:
        text=''.join(cell['source'])
        if old in text:
            hits+=1; cell['source']=lines(text.replace(old,new))
    if not hits:
        raise ValueError(f'Calibration swap not found: {old}')
calib['cells'][0]['source']=lines("""# DataMate v10 routes — hiệu chỉnh trên 300 câu train (Colab A100 40 GB)
300 câu train đi code path theo router luật, không trùng samples100/samples100_v2 (`khoa/calib300_code`). Cùng cấu hình routes; mục tiêu là đọc precision theo số phiếu và chọn ngưỡng. Gold chỉ được đọc sau inference.
""")
calib['cells'][8]['source']=lines("""## 4. Chạy và chấm 300 câu
Workflow chạy smoke rồi 300 câu với K=3, min_votes=2 và 4 worker. Gold chỉ được đọc sau inference; cuối run tự dừng server và trả GPU.
""")
calib_target=ROOT/'colab_v10_calib300.ipynb'
calib_target.write_text(json.dumps(calib,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print(calib_target)

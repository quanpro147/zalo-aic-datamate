"""Create the G4 notebook for the v1+v2 code-path-only diagnostic split."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
split = ROOT / "codepath_v1v2"
count = len([line for line in (split / "questions.jsonl").read_text(encoding="utf-8-sig").splitlines() if line.strip()])
if count < 1:
    raise ValueError("codepath_v1v2 is empty; build the split first")

source = ROOT / "colab_extended_fast_g4_100.ipynb"
target = ROOT / "colab_codepath_v1v2_g4.ipynb"
nb = json.loads(source.read_text(encoding="utf-8"))
for cell in nb["cells"]:
    text = "".join(cell["source"])
    text = text.replace("ROOT/'khoa/samples100_v2'", "ROOT/'khoa/codepath_v1v2'")
    text = text.replace("DATA_DIR=Path('/content/datamate_data/sample100_v2')", "DATA_DIR=Path('/content/datamate_data/codepath_v1v2')")
    text = text.replace("assert question_count==100, f'Cần đúng 100 câu, tìm thấy {question_count}'", f"assert question_count=={count}, f'Cần đúng {count} câu code-path, tìm thấy {{question_count}}'")
    text = text.replace("'extended_fast_g4_100_'", "'codepath_v1v2_g4_v2_'")
    text = text.replace("'--expected_questions','100'", f"'--expected_questions','{count}'")
    text = text.replace("'--code_vote','--code_vote_k'", "'--code_only','--code_vote','--code_vote_k'")
    text = text.replace("manifest['predictions']==100", f"manifest['predictions']=={count}")
    text = text.replace("BASELINE_RUN_NAMES=['v10_routes_v2_100_20261106_094203_713773',  # baseline mạnh nhất: PA 0.64\n                    'v10_100_20261105_175628_241717',\n                    'v10_routes_100_20261106_055956_037051']", "BASELINE_RUN_NAMES=[]  # split khác hoàn toàn; không so chéo baseline 100 cũ")
    text = text.replace("Đang flush Drive và giải phóng A100", "Đang flush Drive và giải phóng G4")
    if cell['cell_type']=='code' and "'stage_train_data'" in text:
        precache=text[text.index("run_logged([PROJECT_PYTHON,'khoa/precache.py'"):]
        precache=precache.replace("'--report'", "'--report','--execution_check'")
        text='''needed={json.loads(line)['business_id'] for line in (SAMPLE_SPLIT/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines() if line.strip()}
candidates=[ROOT/'khoa/sample100_v2_data',ROOT/'data_raw/train/data',ROOT/'data_raw/train/train/data',ROOT/'data_raw/train']
SOURCE_DATA=next((p for p in candidates if all((p/b).is_dir() for b in needed)),None)
assert SOURCE_DATA is not None, 'Thiếu bảng train trên Drive: giữ sample100_v2_data hoặc data_raw/train/data.'
stage="import json,shutil,sys\\nfrom pathlib import Path\\nsrc,dst=map(Path,sys.argv[1:3])\\nbusinesses=json.loads(sys.argv[3])\\nfor index,b in enumerate(businesses,1):\\n shutil.copytree(src/b,dst/b,dirs_exist_ok=True)\\n print(f'[{index}/{len(businesses)}] Staged {b}',flush=True)"
run_logged([PROJECT_PYTHON,'-c',stage,str(SOURCE_DATA),str(DATA_DIR),json.dumps(sorted(needed))],'stage_train_data')
'''+precache
    anchor = "    comparison=[]\n"
    if anchor in text:
        text = text.replace(anchor, '''    from collections import Counter
    from evaluate import evaluate, read_jsonl
    selected=json.loads((SAMPLE_SPLIT/'selection.json').read_text(encoding='utf-8'))
    gold=read_jsonl(SAMPLE_SPLIT/'answers.jsonl')
    predictions=read_jsonl(RUN_DIR/'submission.jsonl')
    questions=read_jsonl(SAMPLE_SPLIT/'questions.jsonl')
    logs=[json.loads((RUN_DIR/'logs'/(q['id']+'.json')).read_text(encoding='utf-8')) for q in questions]
    route_audit={'questions':len(logs),'paths':dict(Counter(x.get('path') for x in logs)),
                 'code_only':sum(bool(x.get('code_only')) for x in logs),
                 'code_vote_questions':sum('code_vote' in x for x in logs)}
    (RUN_DIR/'codepath_route_audit.json').write_text(json.dumps(route_audit,indent=2),encoding='utf-8')
    failures=[{'id':q['id'],'stage':log.get('error_stage') or log.get('error_phase'),'error':log.get('error')}
              for q,log in zip(questions,logs) if log.get('path')!='code' or not log.get('code_only')]
    route_audit['route_failures']=failures
    route_audit['complete']=not failures
    (RUN_DIR/'codepath_route_audit.json').write_text(json.dumps(route_audit,ensure_ascii=False,indent=2),encoding='utf-8')
    source_metrics={}
    for source in sorted({x['source'] for x in selected}):
        ids={x['id'] for x in selected if x['source']==source}
        source_metrics[source]=evaluate([x for x in gold if x['id'] in ids],
            [x for x in predictions if x['id'] in ids],[x for x in questions if x['id'] in ids])['metrics']['all']
    (RUN_DIR/'evaluation_by_source.json').write_text(json.dumps(source_metrics,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Code path audit:',route_audit)
    print('Results by source:',source_metrics)
    if failures:
        raise RuntimeError(f"Code-path diagnostic incomplete: {len(failures)}/{question_count} questions failed before code; see codepath_route_audit.json. Submission and evaluation were saved.")
    comparison=[]
''')
    cell["source"] = text.splitlines(keepends=True)
    if cell["cell_type"] == "code":
        compile(text, str(target), "exec")

nb["cells"][0]["source"] = (
    "# Code path diagnostic — 99 câu từ samples v1 + v2 trên G4\n"
    "Chỉ giữ câu mà direct contracts hiện tại không trả lời; --code_only đưa toàn bộ câu qua code. "
    "K=3 CHASE routes, tối đa 2 repair/slot, 6 worker. Đây đo code path, không phải score end-to-end. "
    "Gold chỉ được đọc sau inference.\n"
).splitlines(keepends=True)
for cell in nb["cells"]:
    if cell["cell_type"] == "markdown":
        text = "".join(cell["source"])
        text = text.replace("đúng 100 mẫu v2", f"đúng {count} câu code-path v1+v2")
        cell["source"] = text.splitlines(keepends=True)

target.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(target)

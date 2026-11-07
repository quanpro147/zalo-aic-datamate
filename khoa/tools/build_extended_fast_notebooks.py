"""Build new notebooks without overwriting the CHASE experiment."""
import json
from pathlib import Path

root=Path(__file__).resolve().parents[1]
specs=[('colab_chase_100.ipynb','colab_extended_fast_100.ipynb','chase_xiyan_100_','extended_fast_100_'),
       ('colab_chase_calib300.ipynb','colab_extended_fast_calib300.ipynb','chase_xiyan_calib300_','extended_fast_calib300_')]
for source,target,old,new in specs:
    nb=json.loads((root/source).read_text(encoding='utf-8'))
    for cell in nb['cells']:
        cell['source']=''.join(cell['source']).replace(old,new).splitlines(keepends=True)
    if target=='colab_extended_fast_100.ipynb':
        config_cell=next(cell for cell in nb['cells'] if "RESUME_RUN_NAME=''" in ''.join(cell['source']))
        config=''.join(config_cell['source'])
        anchor="RESUME_RUN_NAME=''  #"
        baselines=("BASELINE_RUN_NAMES=['v10_routes_v2_100_20261106_094203_713773',  # baseline mạnh nhất: PA 0.64\n"
                   "                    'v10_100_20261105_175628_241717',\n"
                   "                    'v10_routes_100_20261106_055956_037051']\n")
        config=config.replace(anchor,baselines+anchor)
        config_cell['source']=config.splitlines(keepends=True)

        workflow_cell=next(cell for cell in nb['cells'] if "'analyze_code_vote'" in ''.join(cell['source']))
        workflow=''.join(workflow_cell['source'])
        analysis_anchor=("    run_logged([PROJECT_PYTHON,'khoa/tools/analyze_code_vote.py','--run_dir',str(RUN_DIR),"
                         "'--split_dir',str(SAMPLE_SPLIT),'--out',str(RUN_DIR/'code_vote_analysis.json')],'analyze_code_vote')\n")
        comparison=("    comparison=[]\n"
                    "    for baseline_name in BASELINE_RUN_NAMES:\n"
                    "        live_dir=RUNS_ROOT/baseline_name\n"
                    "        bundled_dir=ROOT/'khoa/comparison_baselines'/baseline_name\n"
                    "        baseline_dir=live_dir if (live_dir/'submission.jsonl').exists() else bundled_dir\n"
                    "        if (baseline_dir/'submission.jsonl').exists(): comparison.append(baseline_name+'='+str(baseline_dir))\n"
                    "        else: print('Không thấy baseline live hoặc bundled, bỏ qua:',baseline_name)\n"
                    "    comparison.append('extended_fast_v2='+str(RUN_DIR))\n"
                    "    if len(comparison)>1:\n"
                    "        run_logged([PROJECT_PYTHON,'khoa/tools/compare_m0.py','--split_dir',str(SAMPLE_SPLIT),"
                    "                    '--out',str(RUN_DIR/'comparison'),*comparison],'compare_sample100_v2')\n"
                    "        print((RUN_DIR/'comparison/m0_comparison.md').read_text(encoding='utf-8'))\n"
                    "    else: print('Không có baseline cũ; evaluation hiện tại vẫn đã được lưu.')\n")
        if analysis_anchor not in workflow: raise ValueError('Cannot locate analysis anchor')
        workflow_cell['source']=workflow.replace(analysis_anchor,analysis_anchor+comparison).splitlines(keepends=True)
    content=''.join(''.join(cell['source']) for cell in nb['cells'])
    for item in (new,"'--code_vote_strategy','chase'","'--max_retries','2'","'--workers',str(WORKERS)"):
        if item not in content: raise ValueError('Missing notebook configuration: '+item)
    nb['cells'][0]['source']=("# Extended fast path v2 + 3 code slots (A100 40 GB)\n"
        "Bốn metric contract đã audit có thể chạy trước code; candidate khác vẫn cần code vote. "
        "Gold chỉ dùng sau inference. Bản 100 câu tự so paired với ba baseline bundled hoặc run cũ trên Drive.\n").splitlines(keepends=True)
    (root/target).write_text(json.dumps(nb,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    print(root/target)

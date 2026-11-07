"""Create separate A100 experiment notebooks; preserve the v10 baseline notebooks."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
for source,target,old_run,new_run in [
    ('colab_v10_100.ipynb','colab_chase_100.ipynb','v10_routes_v2_100_','chase_xiyan_100_'),
    ('colab_v10_calib300.ipynb','colab_chase_calib300.ipynb','v10_calib300_v3_','chase_xiyan_calib300_')]:
    notebook=json.loads((ROOT/source).read_text(encoding='utf-8'))
    for cell in notebook['cells']:
        text=''.join(cell['source'])
        text=text.replace(old_run,new_run)
        text=text.replace("'--code_vote_strategy','routes'","'--code_vote_strategy','chase'")
        text=text.replace("'--time_budget','300'","'--time_budget','360','--max_retries','2'")
        cell['source']=text.splitlines(keepends=True)
    alltext=''.join(''.join(c['source']) for c in notebook['cells'])
    for required in (new_run,"'--code_vote_strategy','chase'","'--max_retries','2'","'--workers',str(WORKERS)"):
        if required not in alltext: raise ValueError('Notebook template missing '+required)
    count=300 if 'calib300' in target else 100
    notebook['cells'][0]['source']=(f"# Thử nghiệm CHASE/XiYan-inspired trên {count} câu (A100 40 GB)\n"
        "Ba route có kế hoạch riêng; 4B chọn cặp ở chế độ shadow, không thay đổi kết quả vote. "
        "Mỗi slot tối đa 3 lần sinh; gold chỉ đọc sau inference.\n").splitlines(keepends=True)
    notebook['cells'][8]['source']=(f"## Chạy {count} câu và chấm offline\n"
        "K=3, min=2, tối đa 2 repair/slot, 4 worker, 360 giây/câu. "
        "Selector 4B chỉ ghi log. Server được dừng và GPU trả sau workflow.\n").splitlines(keepends=True)
    (ROOT/target).write_text(json.dumps(notebook,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    print(ROOT/target)

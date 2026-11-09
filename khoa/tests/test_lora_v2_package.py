import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from build_lora_v2_eval_upload import build_v2
from build_lora_v2_train_upload import notebook


def test_diagnostic_bundle_has_fixed_disjoint_groups_and_pinned_sources(tmp_path):
    dest=tmp_path/'khoa'
    build_v2(dest)
    bundle=dest/'lora_eval'
    groups=json.loads((bundle/'diagnostic/groups.json').read_text(encoding='utf-8'))
    assert len(groups['regression13'])==13 and len(groups['control26'])==26
    assert not set(groups['regression13'])&set(groups['control26'])
    ids={json.loads(line)['id'] for line in (bundle/'diagnostic/questions.jsonl').read_text(encoding='utf-8').splitlines()}
    assert ids==set(groups['regression13']+groups['control26'])
    pinned=json.loads((bundle/'updated_sources.json').read_text(encoding='utf-8'))
    assert {'datamate/agent.py','datamate/llm.py','datamate/metrics.py','datamate/prompts.py'} <= set(pinned['changed_from_baseline'])
    for name,digest in pinned['source_hashes'].items():
        assert hashlib.sha256((dest/name).read_bytes()).hexdigest()==digest
    for name in ('colab_lora_diagnostic_a10040.ipynb','colab_lora_v2_full631_a10040.ipynb'):
        nb=json.loads((dest/name).read_text(encoding='utf-8'))
        for cell in nb['cells']:
            if cell['cell_type']=='code':compile(''.join(cell['source']),name,'exec')


def test_warm_start_notebook_selects_new_optimizer_run():
    nb=notebook()
    source='\n'.join(''.join(c['source']) for c in nb['cells'])
    assert "'--init_adapter',str(PARENT)" in source
    assert "'--learning_rate','0.00002'" in source
    assert "RESUME_RUN_NAME=''" in source
    assert "PACKAGE=ROOT/'khoa/lora_v2_train'" in source


def test_final_dataset_split_balance_and_lossless_upload(tmp_path):
    from collections import Counter,defaultdict
    from unpack_sft import unpack
    from datamate.prompts import INTENT_EXAMPLES
    repo=ROOT.parent
    path=repo/'training/pilot_v2_experimental_clean/sft_v2.jsonl'
    rows=[json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines()]
    ids={json.loads(line)['id'] for line in (repo/'training/splits_v1/train/questions.jsonl').read_text(encoding='utf-8-sig').splitlines()}
    for split in ('validation','test'):
        held={json.loads(line)['id'] for line in (repo/'training/splits_v1'/split/'questions.jsonl').read_text(encoding='utf-8-sig').splitlines()}
        assert not held & {r['source_id'] for r in rows}
    assert all(r['source_id'] in ids for r in rows)
    counts=Counter(r['task'] for r in rows)
    assert counts['intent']==300 and counts['generation_unanswerable']==1 and len(rows)==763
    weights=defaultdict(float)
    for row in rows:weights[row['source_id']]+=row['source_weight']
    assert all(abs(x-1)<1e-9 for x in weights.values())
    examples=json.dumps(INTENT_EXAMPLES,ensure_ascii=False)
    assert all(examples not in r['messages'][1]['content'] for r in rows if r['task']=='intent')
    package=ROOT/'drive_upload_lora_v2_train_a100_clean_v1/khoa/lora_v2_train'
    restored=tmp_path/'sft.jsonl'
    unpack(package/'dataset_factored.json',restored)
    assert restored.read_bytes()==path.read_bytes()

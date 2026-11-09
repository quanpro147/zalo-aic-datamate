import hashlib
import json
from pathlib import Path
import sys
import subprocess
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tools'))
from colab_collect1319_workflow import data_hashes,plan
from build_collect1319_splits import build
from build_collect1319_upload import notebook,cpu_notebook
from test_fast_path import FastPathTests,FixedLLM


def test_frozen_splits_reuse_old_code_and_never_read_gold_for_selection(tmp_path):
    out=tmp_path/'split';manifest=build(out,100)
    assert (manifest['intent_questions'],manifest['old_code_questions'],manifest['new_code_questions'])==(1319,300,1019)
    assert not manifest['gold_used_for_selection']
    ids={}
    for item in manifest['chunks']:
        folder=out/'chunks'/item['name']
        assert not (folder/'answers.jsonl').exists()
        assert hashlib.sha256((folder/'questions.jsonl').read_bytes()).hexdigest()==item['questions_sha256']
        ids.setdefault(item['mode'],[]).extend(json.loads(x)['id'] for x in (folder/'questions.jsonl').read_text(encoding='utf-8').splitlines())
    old={json.loads(x)['id'] for x in (ROOT.parent/'training/train_pilot_pool_v1/questions.jsonl').read_text(encoding='utf-8').splitlines()}
    assert len(ids['intent'])==len(set(ids['intent']))==1319
    assert len(ids['code'])==len(set(ids['code']))==1019
    assert set(ids['intent'])==set(ids['code'])|old and not set(ids['code'])&old
    assert plan(manifest['chunks'])[0]['name']=='code_001'


def test_intent_only_collects_without_generation_or_final_answer():
    fixture=FastPathTests();llm=FixedLLM(fixture.intent());agent=fixture.agent(llm)
    agent.intent_only=True
    with patch.object(agent,'_code_path',side_effect=AssertionError('must not generate code')):
        result,log=agent.solve(fixture.question())
    assert result['type']=='abstain' and log['path']=='intent_only'
    assert 'error' not in log
    assert log['intent_collection_status']=='observed' and log['intent_llm'] is not None
    assert 'intent' in llm.stages and 'code' not in llm.stages


def test_notebooks_compile_and_data_hash_changes(tmp_path):
    for nb in (notebook(),cpu_notebook()):
        for c in nb['cells']:
            if c['cell_type']=='code':compile(''.join(c['source']),'collect-notebook','exec')
    business=tmp_path/'biz';business.mkdir();(business/'data.csv').write_text('one',encoding='utf-8')
    first=data_hashes(tmp_path,['biz'])
    (business/'data.csv').write_text('two',encoding='utf-8')
    assert data_hashes(tmp_path,['biz'])!=first


def test_budget_stop_does_not_write_abstain_placeholders(tmp_path):
    split=ROOT.parent/'training/extended_fast_v1/train/residual'
    output=tmp_path/'batch'/'working.jsonl'
    result=subprocess.run([sys.executable,str(ROOT/'run.py'),'--split_dir',str(split),
        '--data_dir',str(tmp_path),'--out',str(output),'--backend','mock','--limit','2',
        '--total_budget','0','--stop_on_budget'],capture_output=True,text=True,encoding='utf-8')
    assert result.returncode!=0
    assert not (output.parent/'run_status.json').exists()
    assert not output.exists() or not output.read_text(encoding='utf-8').strip()
    failure=json.loads((output.parent/'run_failure.json').read_text(encoding='utf-8'))
    assert 'global time budget exhausted' in failure['error']


def test_upload_manifest_and_isolated_train_builder():
    folder=ROOT/'drive_upload_collect1319_v1/khoa'
    manifest=json.loads((folder/'COLLECT1319_UPLOAD_MANIFEST.json').read_text(encoding='utf-8'))
    for name,details in manifest['files'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==details['sha256']
    for name in ('colab_collect1319.ipynb','colab_process_collect1319.ipynb','colab_lora_v2_full631_a10040.ipynb'):
        notebook_data=json.loads((folder/name).read_text(encoding='utf-8'))
        for cell in notebook_data['cells']:
            if cell['cell_type']=='code':compile(''.join(cell['source']),name,'exec')
    train_source=''.join(cpu_notebook()['cells'][1]['source'])
    assert "'--previous_packed',previous" in train_source
    assert 'TRAIN_BUNDLE_NAME' in train_source and 'RESUME_POSTPROCESS' in train_source


def test_cpu_replay_resumes_only_unfinished_records(tmp_path,monkeypatch):
    import replay_pilot_training_records as module
    folder=tmp_path/'records';folder.mkdir();(folder/'replay').mkdir()
    pool=tmp_path/'pool';pool.mkdir()
    questions=[{'id':f'q{i}','business_id':'biz','question':'doanh thu tháng 1/2025',
                'as_of_date':'2025-02-01'} for i in (1,2)]
    gold=[{'id':q['id'],'type':'number','answer':1} for q in questions]
    def write(path,rows):path.write_text(''.join(json.dumps(x)+'\n' for x in rows),encoding='utf-8')
    write(pool/'questions.jsonl',questions);write(pool/'answers.jsonl',gold)
    (pool/'rulebook.md').write_text('rules',encoding='utf-8')
    (pool/'calendar.csv').write_text('date\n2025-01-01\n',encoding='utf-8')
    records=[{'record_id':f'r{i}','task':'generation','code':f'answer("number", {i})',
              'provenance':{'source_id':f'q{i}','business_id':'biz','family':'decomposition'},
              'messages':[{'role':'system','content':'s'},{'role':'user','content':'u'},
                          {'role':'assistant','content':'code'}], 'quality':{}} for i in (1,2)]
    write(folder/'records_provisional.jsonl',records)
    write(folder/'replay/results_partial.jsonl',[{'record_id':'r1','source_id':'q1','business_id':'biz',
                                                   'passed':True,'answer':{'type':'number','answer':1}}])
    calls=[]
    class FakeSandbox:
        def __init__(self,*args):pass
        def run(self,code,*args,**kwargs):calls.append(code);return {'answer':{'type':'number','answer':1},'error':None}
        def close(self):pass
    monkeypatch.setattr(module,'Sandbox',FakeSandbox)
    module.replay(folder,pool,tmp_path,workers=1,resume=True)
    assert calls==[records[1]['code']]
    rows=[json.loads(line) for line in (folder/'replay/sft_replayed.jsonl').read_text(encoding='utf-8').splitlines()]
    assert {r['record_id'] for r in rows}=={'r1','r2'}


def test_postprocess_end_to_end_with_mocked_execution(tmp_path,monkeypatch):
    import collect1319_postprocess as post
    import replay_pilot_training_records as replay_module
    from datamate.metrics import Intent
    collection=ROOT.parent/'training/collect1319_v1'
    spec=json.loads((collection/'manifest.json').read_text(encoding='utf-8'))
    run=tmp_path/'run';run.mkdir()
    (run/'collection_status.json').write_text('{"status":"completed"}')
    snapshot={'manifest_sha256':post.sha(collection/'manifest.json'),'sources':{},'businesses':[],
              'data_sha256':{},'merge_receipt':{'identity':{'adapter_files':{'adapter_model.safetensors':'mockhash'}}}}
    (run/'collection_snapshot.json').write_text(json.dumps(snapshot))
    code_written=intent_written=False
    code_ids=set()
    for chunk in spec['chunks']:
        folder=run/'chunks'/chunk['name'];(folder/'logs').mkdir(parents=True)
        if chunk['mode']=='code':(folder/'system_prompt.txt').write_text('system',encoding='utf-8')
        questions=[json.loads(line) for line in (collection/'chunks'/chunk['name']/'questions.jsonl').read_text(encoding='utf-8').splitlines()]
        for q in questions:
            if chunk['mode']=='code':code_ids.add(q['id'])
            log={'question':q,'events':[],'code_only':chunk['mode']=='code'}
            if chunk['mode']=='code' and not code_written:
                code="x = len([1])\nanswer('number', x)"
                digest=hashlib.sha256(code.encode()).hexdigest()
                log.update(context='base\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n[]\nMEASURED DATA STRUCTURE:\n{}',
                    code_vote={'programs':[{'member':'code_0','route_family':'decomposition',
                                             'attempts':[{'attempt':1,'code_hash':digest}]}]},
                    events=[{'stage':'code','payload':{'route_family':'decomposition','feedback':{}},'response':code},
                            {'stage':'execute','member':'code_0','attempt':1,'code':code,
                             'answer':{'type':'number','answer':1},'error':None}])
                code_written=True
            elif chunk['mode']=='intent' and not intent_written:
                intent=Intent('revenue',{'start':'2025-01-01','end':'2025-01-31'}).to_dict()
                log.update(intent_llm=intent,fast_context='{}',
                           events=[{'stage':'intent','payload':{'question':q['question'],'as_of_date':q['as_of_date']},'response':json.dumps(intent)}])
                intent_written=True
            (folder/'logs'/(q['id']+'.json')).write_text(json.dumps(log,ensure_ascii=False),encoding='utf-8')
    oldrun=tmp_path/'oldrun';(oldrun/'train/logs').mkdir(parents=True)
    all_questions=[json.loads(line) for line in (collection/'postprocess_gold/questions.jsonl').read_text(encoding='utf-8').splitlines()]
    old_questions=[q for q in all_questions if q['id'] not in code_ids]
    assert len(old_questions)==300
    for index,q in enumerate(old_questions):
        log={'question':q,'events':[],'code_only':True}
        if index==0:
            code='x = 0';digest=hashlib.sha256(code.encode()).hexdigest()
            log.update(code_vote={'programs':[{'member':'code_0','route_family':'decomposition','attempts':[{'attempt':1,'code_hash':digest}]}]},
                       events=[{'stage':'execute','member':'code_0','attempt':1,'code':code,'error':'TypeError'}])
        (oldrun/'train/logs'/(q['id']+'.json')).write_text(json.dumps(log,ensure_ascii=False),encoding='utf-8')
    class FakeSandbox:
        def __init__(self,*args):pass
        def run(self,*args,**kwargs):return {'answer':{'type':'number','answer':1},'error':None}
        def close(self):pass
    monkeypatch.setattr(post,'data_hashes',lambda *a:{})
    monkeypatch.setattr(post,'load_business',lambda *a:({},{}))
    monkeypatch.setattr(post,'build_views',lambda *a:object())
    monkeypatch.setattr(post,'intent_errors',lambda *a:[])
    monkeypatch.setattr(post,'metric_run',lambda *a:{'type':'number','answer':1})
    monkeypatch.setattr(post,'matches',lambda *a:True)
    monkeypatch.setattr(replay_module,'Sandbox',FakeSandbox)
    monkeypatch.setattr(replay_module,'matches',lambda *a:True)
    output=tmp_path/'output'
    monkeypatch.setattr(sys,'argv',['postprocess','--run',str(run),'--collection',str(collection),
                                    '--data_dir',str(tmp_path),'--out',str(output),'--workers','1','--old_run',str(oldrun)])
    post.main()
    result=json.loads((output/'manifest.json').read_text(encoding='utf-8'))
    assert (result['code_questions'],result['intent_questions'])==(1019,1319)
    assert (result['replayed_code'],result['intent']['matched_provisional'],result['sft_records'])==(1,1,2)
    assert result['archived_negative_attempts']==1
    data=[json.loads(line) for line in (output/'sft_experimental.jsonl').read_text(encoding='utf-8').splitlines()]
    assert {r['task'] for r in data}=={'generation','intent'}

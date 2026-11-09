import hashlib
import json
from pathlib import Path
import sys
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tools'))
from analyze_lora_eval import paired_report
from merge_pilot_lora import adapter_identity
from colab_lora_eval_workflow import AGENT_ARGS, check_complete, evaluation_settings, server_command
from build_lora_eval_upload import notebook, build


def test_a10040_launch_is_accepted_and_does_not_change_shared_profiles(tmp_path,monkeypatch):
    from runtime_profiles import PROFILES
    import start_servers
    before=json.loads(json.dumps(PROFILES))
    profile=evaluation_settings('a10040')
    assert profile['coder_kv_gib']==10 and profile['workers']==4
    assert profile['max_model_len']==32768 and profile['device_limit_gib']==34
    assert 17.98+profile['coder_kv_gib']+2.5<profile['device_limit_gib']
    assert PROFILES==before
    # Exercise the real launcher parser, but stop before any GPU/process access.
    def reached_gpu():
        raise RuntimeError('parser accepted all eval overrides')
    monkeypatch.setattr(start_servers,'gpu_layout',reached_gpu)
    for name in ('a10040','g4_coder'):
        cmd=server_command(ROOT,tmp_path/'model',tmp_path/name,name)
        monkeypatch.setattr(sys,'argv',cmd[1:])
        with pytest.raises(RuntimeError,match='parser accepted'):
            start_servers.main()


def test_a10040_notebook_threads_profile_through_restore_and_workflow():
    text='\n'.join(''.join(c['source']) for c in notebook()['cells'])
    assert 'GPU_MIB>=38000' in text and 'GPU_MIB>=90000' not in text
    assert "PROFILE='a10040';WORKERS=4" in text
    assert "'--state_file',STATE,'--coder_only','--profile',PROFILE" in text
    assert "'--model',MERGED,'--run_dir',RUN,'--profile',PROFILE,'--total_budget','21600'" in text
    assert "'--workers',str(WORKERS)" in text
    assert 'lora_eval_a10040_' in text
    for c in notebook()['cells']:
        if c['cell_type']=='code': compile(''.join(c['source']),'a10040-eval','exec')


def test_paired_abstain_cost_and_regression():
    qs = [{'id': str(i), 'business_id': 'b'+str(i%2)} for i in range(4)]
    gold = {str(i): {'id': str(i), 'type': 'number', 'answer': 1} for i in range(4)}
    baseline = {k: dict(v) for k,v in gold.items()}
    baseline['0'] = {'id': '0', 'type': 'abstain'}
    current = {k: dict(v) for k,v in gold.items()}
    current['1'] = {'id': '1', 'type': 'number', 'answer': 99}
    report = paired_report(qs, gold, baseline, current)
    assert report['transitions']['abstain->correct'] == 1
    assert report['transitions']['correct->wrong'] == 1
    assert report['delta_PA'] == -0.25
    with pytest.raises(ValueError):
        paired_report(qs, gold, {}, current)


def test_adapter_requires_real_completed_artifact(tmp_path):
    (tmp_path/'train_status.json').write_text(json.dumps({'status':'completed','records':462}))
    (tmp_path/'train_config.json').write_text(json.dumps({'model':'Qwen/Qwen3.5-9B',
        'revision':'pinned','data_sha256':'dataset'}))
    with pytest.raises(ValueError, match='Missing adapter'):
        adapter_identity(tmp_path)
    adapter=tmp_path/'adapter_final';adapter.mkdir()
    (adapter/'adapter_config.json').write_text('{}')
    (adapter/'adapter_model.safetensors').write_bytes(b'weight-version-1')
    first=adapter_identity(tmp_path)
    (adapter/'adapter_model.safetensors').write_bytes(b'weight-version-2')
    assert adapter_identity(tmp_path)!=first


def test_workflow_rejects_budget_placeholders_and_errors(tmp_path):
    logs=tmp_path/'logs';logs.mkdir()
    status=tmp_path/'run_status.json'
    status.write_text(json.dumps({'status':'completed','questions_written':20}))
    check_complete(tmp_path,20)
    (logs/'q.json').write_text(json.dumps({'reason':'global time budget exhausted'}))
    with pytest.raises(RuntimeError, match='Budget exhausted'):
        check_complete(tmp_path,20)
    assert AGENT_ARGS[AGENT_ARGS.index('--max_retries')+1]=='2'
    assert '--no_thinking' not in AGENT_ARGS


def test_package_frozen_policy_and_notebook(tmp_path):
    # The current intent/queue patch intentionally changes baseline hashes.
    # A new experiment must opt in rather than masquerade as frozen baseline.
    with pytest.raises(ValueError,match='Source differs from baseline'):
        build(tmp_path/'frozen')
    dest=build(tmp_path/'khoa',allow_updated_sources=True)
    manifest=json.loads((dest/'LORA_EVAL_UPLOAD_MANIFEST.json').read_text())
    assert manifest['total_bytes']<2*1024**2
    for name, item in manifest['files'].items():
        assert hashlib.sha256((dest/name).read_bytes()).hexdigest()==item['sha256']
    groups=json.loads((dest/'lora_eval/fixed_groups.json').read_text())
    assert {k:len(v) for k,v in groups.items()}=={'full631':631,'residual460':460,'direct171':171,'baseline_code139':139}
    assert not set(groups['residual460'])&set(groups['direct171'])
    for cell in notebook()['cells']:
        if cell['cell_type']=='code':
            compile(''.join(cell['source']),'eval-notebook','exec')
    # Replay archived baseline as "current": paired delta must be exactly zero
    # and the original PA/counts must survive packaging and group selection.
    package=dest/'lora_eval'
    archived=ROOT/'results/pilot760_g4_9b_20261107_165207_203906'
    run=tmp_path/'run';run.mkdir()
    (run/'eval_workflow_status.json').write_text('{"status":"completed"}')
    predictions=[json.loads(line) for line in (package/'baseline_predictions.jsonl').read_text(encoding='utf-8').splitlines()]
    smoke_ids={json.loads(line)['id'] for line in (package/'smoke20/questions.jsonl').read_text(encoding='utf-8').splitlines()}
    for phase in ('validation','smoke'):
        folder=run/phase;folder.mkdir();(folder/'logs').mkdir()
        rows=predictions if phase=='validation' else [r for r in predictions if r['id'] in smoke_ids]
        (folder/'submission.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
        for row in rows:
            path=archived/'validation/logs'/(row['id']+'.json')
            old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'path':'direct'}
            minimal={'id':row['id'],'path':old.get('path'),'code_vote':{'programs':[
                {'answer':p.get('answer'),'route_family':p.get('route_family')}
                for p in (old.get('code_vote') or {}).get('programs',[])]}}
            (folder/'logs'/(row['id']+'.json')).write_text(json.dumps(minimal),encoding='utf-8')
    result=subprocess.run([sys.executable,str(ROOT/'tools/analyze_lora_eval.py'),
        '--run_dir',str(run),'--package',str(package)],capture_output=True,text=True,encoding='utf-8')
    assert result.returncode==0,result.stdout+result.stderr
    report=json.loads((run/'analysis/lora_eval_report.json').read_text(encoding='utf-8'))
    assert report['groups']['full631']['adapter']['correct']==592
    assert report['groups']['residual460']['adapter']['wrong']==10
    assert report['groups']['baseline_code139']['adapter']['correct']==100
    assert all(g['paired']['delta_PA']==0 for g in report['groups'].values())

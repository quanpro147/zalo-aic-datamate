"""Dedicated G4 profile and end-to-end removal of the verifier dependency."""
from argparse import Namespace
import json
from pathlib import Path
import sys
from unittest import mock

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import colab_public_workflow as workflow
import setup_colab
from runtime_profiles import PROFILES,resolve_settings
from start_servers import server_command
from datamate.llm import LocalLLM


def test_dedicated_g4_profile_uses_coder_cache_and_preserves_headroom():
    args=Namespace(profile='g4_coder',max_num_batched_tokens=None,quantization=None,enforce_eager=False,kv_flag='--kv-cache-memory-bytes')
    resolve_settings(args,97887)
    assert PROFILES['g4_coder']['workers']==8
    assert args.coder_kv_gib==64 and args.verifier_kv_gib==0
    assert (args.max_num_seqs,args.max_model_len,args.coder_max_num_batched_tokens)==(12,32768,8192)
    estimated=18.95+2.08+args.coder_kv_gib
    assert estimated<args.device_limit_gib
    assert estimated+args.runtime_reserve_mib/1024<97887/1024
    command=server_command('coder','local/coder',8000,.9,args)
    assert command[command.index('--kv-cache-memory-bytes')+1]==str(64*1024**3)
    with pytest.raises(ValueError):resolve_settings(Namespace(profile='g4_coder',max_num_batched_tokens=None),81920)


def test_workflow_coder_only_never_passes_or_requires_verifier_model(tmp_path):
    split=tmp_path/'split';split.mkdir()
    (split/'questions.jsonl').write_text('{"id":"q"}\n',encoding='utf-8')
    run=tmp_path/'run';commands=[]
    def capture(command,path):
        commands.append(command)
        if path.name=='smoke.log':
            logs=run/'smoke/logs';logs.mkdir(parents=True)
            (logs/'q.json').write_text(json.dumps({'path':'code','events':[{'stage':'execute'}]}))
    args=['workflow','--split_dir',str(split),'--data_dir',str(tmp_path),'--run_dir',str(run),
        '--coder_model',str(tmp_path/'coder'),'--profile','g4_coder','--expected_questions','1',
        '--code_vote','--code_vote_k','3','--no_verifier']
    with mock.patch.object(sys,'argv',args),mock.patch.object(workflow,'run_logged',side_effect=capture), \
         mock.patch.object(workflow,'prepare',return_value={}),mock.patch.object(workflow,'stop',return_value={}):
        workflow.main()
    assert '--coder_only' in commands[0]
    assert '--verifier_model' not in commands[0]
    assert commands[0][commands[0].index('--coder_kv_gib')+1]=='64.0'
    for command in commands[1:]:
        assert '--no_verifier' in command
        assert '--code_only' not in command
        assert command[command.index('--model_max_inflight')+1]=='8'
    snapshot=json.loads((run/'public_run_snapshot.json').read_text())
    assert snapshot['agent_config']['no_verifier']


def test_single_model_restore_fetches_only_pinned_coder(tmp_path):
    assets=tmp_path/'assets';persistent=assets/'environments/env';persistent.mkdir(parents=True)
    config={name:'test-'+name for name in setup_colab.PLATFORM_KEYS}
    (persistent/'manifest.json').write_text(json.dumps(config))
    (persistent/'lock.txt').write_text('test==1\n')
    (persistent/'wheels.tar').write_bytes(b'test')
    (assets/'models').mkdir()
    (assets/'models/manifest.json').write_text(json.dumps({'coder':{'revision':'coder-revision'},'verifier':{'revision':'verifier-revision'}}))
    commands=[]
    def fetch(command):
        commands.append(command)
        dest=Path(command[command.index('--dest')+1]);dest.mkdir(parents=True)
        (dest/'.zaic_revision').write_text('coder-revision')
    state=tmp_path/'state.json'
    with mock.patch.object(setup_colab,'identity',return_value=('env',config)), \
         mock.patch.object(setup_colab,'find_environment',return_value=(persistent,'exact')), \
         mock.patch.object(setup_colab,'unpack_directory'), \
         mock.patch.object(setup_colab,'ensure_environment',return_value=Path('python')), \
         mock.patch.object(setup_colab,'run',side_effect=fetch), \
         mock.patch.object(setup_colab.subprocess,'check_output',return_value='G4 test GPU'):
        setup_colab.restore(assets,tmp_path/'runtime',state,coder_only=True,profile='g4_coder')
    restored=json.loads(state.read_text())
    assert set(restored['models'])=={'coder'}
    assert restored['coder_only'] and restored['profile']=='g4_coder'
    assert len(commands)==1
    assert 'Qwen/Qwen3.5-9B' in commands[0]
    assert commands[0][commands[0].index('--revision')+1]=='coder-revision'


def test_coder_only_client_has_no_verifier_endpoint():
    llm=LocalLLM(verifier_enabled=False,max_inflight=8)
    assert set(llm.urls)=={'coder'}
    seen=[]
    response=mock.Mock(ok=True)
    response.json.return_value={'data':[{'id':'coder'}]}
    with mock.patch.object(llm,'session') as session:
        session.return_value.get.side_effect=lambda url,**kwargs:seen.append(url) or response
        llm.check_ready()
    assert len(seen)==2 and all('8000' in url for url in seen)


def test_generated_public_notebook_is_full_pipeline_and_one_model():
    notebook=json.loads((ROOT/'drive_upload_g4_public1000_9b/khoa/colab_public1000_g4_9b.ipynb').read_text(encoding='utf-8'))
    source=''.join(''.join(cell['source']) for cell in notebook['cells'])
    assert "'--no_verifier'" in source
    assert "'--coder_only'" in source
    assert "'--verifier_model'" not in source
    assert "'--code_only'" not in source
    assert "'--diagnostic_answers'" not in source
    assert "['models']['verifier']" not in source
    assert "'--code_vote_strategy','chase'" in source
    assert "'--expected_questions','1000'" in source
    for cell in notebook['cells']:
        if cell['cell_type']=='code':compile(''.join(cell['source']),'public9b-notebook','exec')

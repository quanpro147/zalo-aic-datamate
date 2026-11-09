import json
from pathlib import Path
import sys
import threading
import time

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from datamate.metrics import Intent
from datamate.llm import LocalLLM, RequestGate
from test_fast_path import FastPathTests, FixedLLM


def test_empty_comparison_is_removed_only_when_safe():
    base=Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'}).to_dict()
    assert Intent.from_dict({**base,'compare_filters':{'customer_group':'  '}}).compare_filters=={}
    with pytest.raises(ValueError,match='Comparison filters'):
        Intent.from_dict({**base,'compare_filters':{'shift':'afternoon'}})
    with pytest.raises(ValueError,match='Invalid comparison'):
        Intent.from_dict({**base,'compare_filters':{'unknown':''}})
    with pytest.raises(ValueError):
        Intent.from_dict({**base,'operation':'growth','compare_to':base['period'],
                          'compare_filters':{'shift':None}})


def test_model_repair_uses_error_and_does_not_bypass_grounding():
    fixture=FastPathTests()
    intent=fixture.intent()
    class BrokenFirst(FixedLLM):
        def complete(self,role,system,prompt,stage='',timeout=300):
            if stage=='intent':
                payload=json.loads(prompt.rsplit('\n',1)[-1])
                self.stages.append(stage)
                if 'previous_intent' not in payload:
                    return json.dumps({**intent.to_dict(),'compare_filters':{'shift':'afternoon'}})
                assert 'Comparison filters' in payload['validation_error']
                return json.dumps(intent.to_dict())
            return super().complete(role,system,prompt,stage=stage,timeout=timeout)
    llm=BrokenFirst(intent)
    result,log=fixture.agent(llm).solve(fixture.question())
    assert result['answer']==60 and log['path']=='fast'
    assert llm.stages.count('intent')==2
    assert log['intent_repair']['status']=='parsed'
    assert 'intent_error' not in log


def test_probe_uses_reserved_short_slot_with_live_client():
    llm=LocalLLM(max_inflight=2)
    gate=llm._slots
    assert gate.acquire(False,1)
    class Response:
        status_code=200
        def json(self): return {'choices':[{'message':{'content':'{"checks":[]}'},'finish_reason':'stop'}]}
    class Session:
        def post(self,*args,**kwargs): return Response()
    llm.session=lambda:Session()
    try:
        assert llm.complete('coder','s','p',stage='probe',timeout=.2)=='{"checks":[]}'
        assert llm.last_call_info()['queue_seconds']<.15
        assert llm.last_call_info()['service_seconds']>=0
    finally: gate.release(False)


def test_short_burst_cannot_starve_waiting_long_request():
    gate=RequestGate(2)
    assert gate.acquire(False,1)
    assert gate.acquire(True,1)
    acquired=threading.Event()
    def long_call():
        if gate.acquire(False,1):
            acquired.set();gate.release(False)
    worker=threading.Thread(target=long_call);worker.start()
    time.sleep(.03)
    # After a bounded burst and a long slot release, waiting long can proceed.
    gate.short_streak=4
    gate.release(False)
    try: assert acquired.wait(.5)
    finally:
        gate.release(True);worker.join()


def test_warm_start_checks_parent_revision_and_hash(tmp_path):
    import hashlib
    from train_lora_a100 import parent_adapter_identity
    (tmp_path/'train_config.json').write_text(json.dumps({'model':'Qwen/Qwen3.5-9B','revision':'correct'}))
    folder=tmp_path/'adapter_final';folder.mkdir()
    (folder/'adapter_config.json').write_text(json.dumps({'base_model_name_or_path':'Qwen/Qwen3.5-9B','r':16}))
    weights=folder/'adapter_model.safetensors';weights.write_bytes(b'parent')
    identity=parent_adapter_identity(folder,'Qwen/Qwen3.5-9B','correct',16)
    assert identity['files'][weights.name]==hashlib.sha256(b'parent').hexdigest()
    with pytest.raises(ValueError,match='base model/revision'):
        parent_adapter_identity(folder,'Qwen/Qwen3.5-9B','other',16)
    with pytest.raises(ValueError,match='rank'):
        parent_adapter_identity(folder,'Qwen/Qwen3.5-9B','correct',32)


def test_unanswerable_coverage_counterfactuals():
    sys.path.insert(0,str(ROOT/'tools'))
    from finalize_lora_v2_data import fixture_check
    fixture_check()

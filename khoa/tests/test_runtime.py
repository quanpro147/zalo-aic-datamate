import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from argparse import Namespace
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from runtime_profiles import resolve_settings, PROFILES
from datamate.llm import LocalLLM, ModelServerError
from datamate.agent import Agent
from datamate.profiler import Profiler
from warmup_servers import warmup_servers
import pandas as pd


class ProfileTests(unittest.TestCase):
    def test_g4_profile_fits_96gb_and_rejects_smaller_cards(self):
        args=Namespace(profile='g4',max_num_batched_tokens=None)
        profile=resolve_settings(args,97887)
        self.assertEqual((profile['workers'],args.max_num_seqs,args.max_model_len),(12,12,32768))
        self.assertEqual((args.coder_max_num_batched_tokens,args.verifier_max_num_batched_tokens),(8192,4096))
        # weights+non-torch (18.95/10.17) + activation (2.08/1.29) + KV must stay inside each pool cap and the card.
        coder=18.95+2.08+args.coder_kv_gib; verifier=10.17+1.29+args.verifier_kv_gib
        self.assertLess(coder,profile['coder_pool_gib']); self.assertLess(verifier,profile['verifier_pool_gib'])
        self.assertLess(coder+verifier,args.colocated_limit_gib)
        with self.assertRaises(ValueError): resolve_settings(Namespace(profile='g4',max_num_batched_tokens=None),81920)

    def test_a10080_profile_and_explicit_overrides(self):
        args=Namespace(profile='a10080',max_num_batched_tokens=None)
        profile=resolve_settings(args,81920)
        self.assertEqual(args.coder_max_num_batched_tokens,2048)
        self.assertEqual(args.verifier_max_num_batched_tokens,2048)
        self.assertEqual(args.runtime_reserve_mib,6144)
        self.assertLess(profile['coder_gpu_memory']+profile['verifier_gpu_memory'],.90)
        args=Namespace(profile='a10080',max_num_batched_tokens=2048,max_num_seqs=4)
        resolve_settings(args,81920)
        self.assertEqual(args.coder_max_num_batched_tokens,2048)
        self.assertEqual(args.max_num_seqs,4)

    def test_high_ram_is_not_enough_to_select_80gb_profile(self):
        with self.assertRaises(ValueError):
            resolve_settings(Namespace(profile='a10080',max_num_batched_tokens=None),40960)

    def test_role_batch_sizes_make_it_into_server_commands(self):
        from start_servers import server_command
        args=Namespace(profile='a10080',max_num_batched_tokens=None,quantization=None,enforce_eager=False)
        resolve_settings(args,81920)
        for role,size in [('coder','2048'),('verifier','2048')]:
            command=server_command(role,'local/model',8000,.55,args)
            self.assertEqual(command[command.index('--max-num-batched-tokens')+1],size)
            self.assertNotIn('--enforce-eager',command)


class ServiceTests(unittest.TestCase):
    def test_remote_aliases_cover_schema_prompt_and_restore_executable_literals(self):
        from datamate.transport_privacy import mask_payload, restore_text, SENSITIVE
        source={'messages':[{'content':"Zalo AI Challenge, ZAIC, DataMate; channel='zalo'"}],
                'schema':{'enum':['zalo','cash']},'max_tokens':256}
        masked,aliases=mask_payload(source)
        self.assertIsNone(SENSITIVE.search(json.dumps(masked)))
        self.assertEqual(source['schema']['enum'][0],'zalo')
        self.assertEqual(masked,mask_payload(source)[0])
        self.assertEqual(restore_text(masked['messages'][0]['content'],aliases),source['messages'][0]['content'])
        session=mock.Mock()
        response=mock.Mock(status_code=200)
        def reply(*args,**kwargs):
            wire=kwargs['json']
            self.assertIsNone(SENSITIVE.search(json.dumps(wire)))
            response.json.return_value={'choices':[{'message':{'content':wire['messages'][1]['content']},'finish_reason':'stop'}]}
            return response
        session.post.side_effect=reply
        with mock.patch.dict('os.environ',{'LLM_REDACT_IDENTIFIERS':'1'}):
            llm=LocalLLM(thinking=False)
            with mock.patch.object(llm,'session',return_value=session):
                self.assertEqual(llm.complete('coder','DataMate','channel = "zalo"',stage='code'),'channel = "zalo"')

    def test_session_bearer_header_is_optional_and_never_uses_environment_proxy(self):
        for key in (None, 'test-session-key'):
            with self.subTest(key_present=key is not None):
                with mock.patch.dict('os.environ', {}, clear=True):
                    if key is not None:
                        import os
                        os.environ['LLM_API_KEY'] = key
                    llm = LocalLLM()
                    session = llm.session()
                    self.assertFalse(session.trust_env)
                    self.assertIs(session, llm.session())
                    self.assertEqual(session.headers.get('Authorization'),
                                     None if key is None else 'Bearer ' + key)
                    session.close()

    def test_http500_opens_circuit_and_prevents_further_requests(self):
        llm=LocalLLM()
        session=mock.Mock()
        response=mock.Mock(status_code=500,text='EngineDeadError: CUDA OOM')
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            for role in ['verifier','coder']:
                with self.assertRaises(ModelServerError): llm.complete(role,'system','question',stage='code')
        self.assertEqual(session.post.call_count,1)
        self.assertTrue(llm.failed.is_set())

    def test_thinking_mode_adds_reasoning_budget_sampling_and_keeps_reasoning(self):
        llm=LocalLLM(thinking=True); session=mock.Mock()
        response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':"answer('number',1)",'reasoning':'look at orders'},
                                                'finish_reason':'stop'}],'usage':{'completion_tokens':40}}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            self.assertEqual(llm.complete('coder','system','question',stage='code'),"answer('number',1)")
        payload=session.post.call_args.kwargs['json']
        self.assertEqual(payload['max_tokens'],3072+4096)
        self.assertEqual(payload['thinking_token_budget'],4096)
        self.assertTrue(payload['chat_template_kwargs']['enable_thinking'])
        self.assertEqual((payload['temperature'],payload['top_k'],payload['seed']),(0.6,20,0))
        self.assertEqual(llm.last_call_info()['reasoning'],'look at orders')

    def test_complete_n_requests_and_records_independent_choices(self):
        llm=LocalLLM(thinking=True); session=mock.Mock()
        response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[
            {'index':0,'message':{'content':"answer('number',1)"},'finish_reason':'stop'},
            {'index':1,'message':{'content':"answer('number',2)"},'finish_reason':'length'}],
            'usage':{'completion_tokens':20}}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            result=llm.complete_n('coder','system','question',2,stage='code',thinking=False,
                                  temperature=.7,top_p=.95,seed=123)
        self.assertEqual(result,["answer('number',1)","answer('number',2)"])
        payload=session.post.call_args.kwargs['json']
        self.assertEqual((payload['n'],payload['temperature'],payload['top_p'],payload['seed']),(2,.7,.95,123))
        self.assertEqual([x['finish_reason'] for x in llm.last_call_infos()],['stop','length'])

    def test_only_code_and_verify_think_other_stages_stay_greedy(self):
        llm=LocalLLM(thinking=True); session=mock.Mock()
        response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':'{}'},'finish_reason':'stop'}]}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            for stage,thinks in [('normalize',False),('intent',False),('intent_verify',False),('select',False),
                                 ('verify',True),('code',True)]:
                llm.complete('verifier' if stage in ('verify','intent_verify','select') else 'coder','s','q',stage=stage)
                payload=session.post.call_args.kwargs['json']
                self.assertEqual(payload['chat_template_kwargs']['enable_thinking'],thinks,stage)
                self.assertEqual(payload['temperature'],0.6 if thinks else 0,stage)
                self.assertEqual(payload.get('thinking_token_budget'),(2048 if stage=='verify' else 4096) if thinks else None)
        self.assertEqual(session.post.call_args_list[0].kwargs['json']['max_tokens'],192)

    def test_context_overflow_shrinks_output_budget_once(self):
        llm=LocalLLM(thinking=True); session=mock.Mock()
        too_long=mock.Mock(status_code=400,text="This model's maximum context length is 32768 tokens. However, you requested 34000 tokens (26832 in the messages, 7168 in the completion).")
        ok=mock.Mock(status_code=200)
        ok.json.return_value={'choices':[{'message':{'content':"answer('number',1)"},'finish_reason':'stop'}]}
        session.post.side_effect=[too_long,ok]
        with mock.patch.object(llm,'session',return_value=session):
            llm.complete('coder','s','q',stage='code')
        self.assertEqual(session.post.call_args.kwargs['json']['max_tokens'],32768-26832-16)
        self.assertEqual(llm.last_call_info()['clamped_max_tokens'],32768-26832-16)
        self.assertEqual(session.post.call_args.kwargs['json']['thinking_token_budget'],32768-26832-16-3072)
        self.assertFalse(llm.failed.is_set())

    def test_strip_thinking_handles_prompt_side_open_tag_and_unfinished_block(self):
        from datamate.llm import strip_thinking
        self.assertEqual(strip_thinking('plan...</think>\n{"a":1}'),'{"a":1}')
        self.assertEqual(strip_thinking('<think>x</think>ok'),'ok')
        self.assertEqual(strip_thinking('<think>never finished'),'')

    def test_server_command_enables_reasoning_parser_by_default(self):
        from start_servers import server_command
        args=Namespace(max_model_len=4096,max_num_seqs=2,max_num_batched_tokens=512,quantization=None,enforce_eager=False)
        command=server_command('coder','local/model',8000,.5,args)
        self.assertEqual(command[command.index('--reasoning-parser')+1],'qwen3')
        args.reasoning_parser=''
        self.assertNotIn('--reasoning-parser',server_command('coder','local/model',8000,.5,args))

    def test_short_plan_token_budget_and_usage_are_recorded(self):
        llm=LocalLLM(thinking=False); session=mock.Mock()
        response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':'plan'},'finish_reason':'stop'}],
                                    'usage':{'prompt_tokens':100,'completion_tokens':12}}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            self.assertEqual(llm.complete('coder','system','question',stage='code'),'plan')
        self.assertEqual(session.post.call_args.kwargs['json']['max_tokens'],3072)
        self.assertEqual(llm.last_call_info()['usage']['completion_tokens'],12)

    def test_agent_marks_infrastructure_failure_separately(self):
        llm=mock.Mock()
        llm.complete.side_effect=ModelServerError('verifier unavailable')
        agent=Agent(llm,Profiler({}, {'readme':''}),mock.Mock(),'rules',pd.DataFrame())
        _,log=agent.solve({'id':'q1','question':'doanh thu','as_of_date':'2026-01-01'})
        self.assertTrue(log['infrastructure_error'])

    def test_warmup_catches_chat_failure_even_when_health_passes(self):
        llm=mock.Mock()
        llm.check_ready.return_value=True
        llm.complete.side_effect=ModelServerError('CUDA OOM')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'warmup.json'
            with self.assertRaises(ModelServerError):
                warmup_servers(path,concurrency=2,prompt_chars=100,llm=llm)
            report=json.loads(path.read_text())
            self.assertEqual(report['status'],'failed')
            self.assertEqual(len(report['calls']),2)

    def test_code_vote_warmup_skips_unused_plan_and_code_verifier(self):
        from datamate.metrics import Intent
        class VoteWarmupLLM:
            def __init__(self): self.stages=[]
            def check_ready(self): return True
            def complete(self,role,system,prompt,stage='',timeout=120):
                self.stages.append(stage)
                if stage=='code': return "answer('number',1)"
                if stage=='sql': return json.dumps({'query':'SELECT 1 AS value','type':'number','rounding':'none','reason':''})
                if stage=='intent': return json.dumps(Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'}).to_dict())
                if stage=='normalize': return json.dumps({'question':'Doanh thu tháng 1/2026 là bao nhiêu?'})
                if stage=='probe': return json.dumps({'checks':[{'op':'date_bounds','table':'sales','columns':['order date'],
                    'right_table':None,'right_columns':[],'value':None,'limit':1}]})
                if stage=='intent_verify': return json.dumps({'choice':'rules','issues':[],
                    'rules_issues':[],'llm_issues':[]})
                raise AssertionError(stage)
            def last_call_info(self): return None
        llm=VoteWarmupLLM()
        with tempfile.TemporaryDirectory() as directory:
            report=warmup_servers(Path(directory)/'warmup.json',concurrency=6,prompt_chars=100,
                                  llm=llm,thinking=False,code_vote=True)
        self.assertEqual(report['status'],'passed')
        self.assertFalse({'plan','verify','select'} & set(llm.stages))
        self.assertTrue({'code','intent_verify'} <= set(llm.stages))

    def test_failed_warmup_preserves_stage_and_truncated_reasoning(self):
        class EmptyThinking:
            def check_ready(self): return True
            def complete(self,*args,**kwargs): return ''
            def last_call_info(self): return {'finish_reason':'length','reasoning':'unfinished thought','max_tokens':2432}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'warmup.json'
            with self.assertRaises(ModelServerError):
                warmup_servers(path,concurrency=2,prompt_chars=100,llm=EmptyThinking())
            report=json.loads(path.read_text())
            self.assertEqual({x['stage'] for x in report['calls']},{'intent','verify'})
            self.assertTrue(all(x['llm_info']['finish_reason']=='length' for x in report['calls']))
            self.assertTrue(all(x['llm_info']['reasoning']=='unfinished thought' for x in report['calls']))

    def test_runner_stops_with_error_instead_of_100_abstains(self):
        requests_seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def reply(self,code,data):
                payload=json.dumps(data).encode()
                self.send_response(code); self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
            def do_GET(self):
                role='verifier' if 'verifier' in self.path else 'coder'
                self.reply(200,{'data':[{'id':role}]} if self.path.endswith('/models') else {})
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length','0')))
                requests_seen.append(self.path)
                if 'verifier' in self.path: self.reply(500,{'error':'EngineDeadError: CUDA OOM'})
                else: self.reply(200,{'choices':[{'message':{'content':"answer('number',30)"},'finish_reason':'stop'}]})
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root=Path(directory); business=root/'data/store'; business.mkdir(parents=True)
                (business/'sales.csv').write_text('order_id,amount\nA,10\nB,20\n',encoding='utf-8')
                questions=[{'id':f'q{i}','business_id':'store','question':'doanh thu tháng này','as_of_date':'2026-01-30'} for i in range(2)]
                (root/'questions.jsonl').write_text(''.join(json.dumps(q)+'\n' for q in questions),encoding='utf-8')
                (root/'rulebook.md').write_text('Use provided data.',encoding='utf-8')
                (root/'calendar.csv').write_text('date\n2026-01-01\n',encoding='utf-8')
                output=root/'output/submission.jsonl';base=f'http://127.0.0.1:{server.server_port}'
                result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'run.py'),
                    '--split_dir',str(root),'--out',str(output),'--concurrency','1',
                    '--coder_url',base+'/coder/v1','--verifier_url',base+'/verifier/v1'],capture_output=True,text=True,timeout=45)
                self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual(output.read_text(encoding='utf-8'),'')
                self.assertTrue((output.parent/'run_failure.json').exists())
                log=json.loads((output.parent/'logs/q0.json').read_text(encoding='utf-8'))
                self.assertTrue(log['infrastructure_error'])
                self.assertEqual(len(requests_seen),4)  # probe, plan, code, then fatal verifier failure
                self.assertEqual(requests_seen[-1],'/verifier/v1/chat/completions')
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)


if __name__=='__main__': unittest.main()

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
    def test_http500_opens_circuit_and_prevents_further_requests(self):
        llm=LocalLLM()
        session=mock.Mock()
        response=mock.Mock(status_code=500,text='EngineDeadError: CUDA OOM')
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            for role in ['verifier','coder']:
                with self.assertRaises(ModelServerError): llm.complete(role,'system','question',stage='plan')
        self.assertEqual(session.post.call_count,1)
        self.assertTrue(llm.failed.is_set())

    def test_short_plan_token_budget_and_usage_are_recorded(self):
        llm=LocalLLM(); session=mock.Mock()
        response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':'plan'},'finish_reason':'stop'}],
                                    'usage':{'prompt_tokens':100,'completion_tokens':12}}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session):
            self.assertEqual(llm.complete('coder','system','question',stage='plan'),'plan')
        self.assertEqual(session.post.call_args.kwargs['json']['max_tokens'],1024)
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
                else: self.reply(200,{'choices':[{'message':{'content':'Aggregate sales rows.'},'finish_reason':'stop'}]})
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
                self.assertEqual(len(requests_seen),2)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)


if __name__=='__main__': unittest.main()

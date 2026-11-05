import json
from pathlib import Path
import sys
import tempfile
import unittest
import contextlib
import io
import subprocess
import zipfile
import ast
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pandas as pd

from datamate.agent import Agent
from datamate.llm import MockLLM
from datamate.profiler import Profiler
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import evaluate, matches, validate_prediction


class ScoringTests(unittest.TestCase):
    def test_strict_types_alias_and_rounding(self):
        self.assertTrue(matches({'type':'string','answer':'SP01'},{'type':'string','answer':'Cà phê','alias':['SP01']}))
        self.assertFalse(matches({'type':'string','answer':'Ca phe'},{'type':'string','answer':'Cà phê'}))
        for wrong in [True,'123',float('nan')]:
            self.assertFalse(matches({'type':'number','answer':wrong},{'type':'number','answer':123}))
        self.assertTrue(matches({'type':'percent','answer':12.345},{'type':'percent','answer':12.35}))
        self.assertFalse(matches({'type':'date','answer':'2026-01-01'},{'type':'date','answer':'2026-01'}))

    def test_tables_order_columns_alias_and_multiset(self):
        gold={'type':'table','answer':{'columns':['khach_hang','so_tien_no'],'rows':[['An',20],['Bình',30]]},'alias':[['KH1'],['KH2']]}
        pred={'type':'table','answer':{'columns':['so_tien_no','khach_hang'],'rows':[[30,'KH2'],[20,'KH1']]}}
        self.assertTrue(matches(pred,gold))
        pred['answer']['rows']=[[20,'KH1'],[20,'KH1']]
        self.assertFalse(matches(pred,gold))

    def test_pa_missing_abstain_wrong(self):
        gold=[{'id':str(i),'type':'number','answer':1} for i in range(3)]
        report=evaluate(gold,[{'id':'0','type':'number','answer':1},{'id':'1','type':'number','answer':2}])
        self.assertEqual(report['metrics']['all']['PA'],0)
        self.assertEqual(report['metrics']['all']['abstain'],1)


class DataTests(unittest.TestCase):
    def test_prompt_examples_execute_with_order_rules(self):
        from datamate.examples import EXAMPLES
        from datamate import helpers
        sales=pd.DataFrame({'order_id':['A','A','B','C','D'],
                            'placed_at':pd.to_datetime(['2026-01-02']*5),
                            'status':['Đã giao','Đã giao','Hủy','Trả hàng','Đang giao'],
                            'amount':[10,20,100,200,50], 'qty':[1]*5,'product_id':['P']*5})
        for category,expected in [('revenue',80),('order_count',2),('avg_order',40),('cancel',25)]:
            namespace={name:getattr(helpers,name) for name in helpers.__all__}
            namespace.update(tables={'sales':sales},P=helpers.Periods('2026-01-31'))
            out=io.StringIO()
            with contextlib.redirect_stdout(out): exec(EXAMPLES[category],namespace)
            result=json.loads(out.getvalue().split('__ANSWER__')[-1])
            self.assertEqual(result['answer'],expected)

    def test_months_relative_and_leap(self):
        for expr, start, end in [('Th 1/26','2026-01-01','2026-01-31'),('8-2026','2026-08-01','2026-08-31'),
                                 ('Quý 2/2026','2026-04-01','2026-06-30'),('hqua','2026-02-27','2026-02-27'),
                                 ('tuần rồi','2026-02-16','2026-02-22')]:
            result=parse_time_expr(expr,'2026-02-28')['periods']
            self.assertEqual((result[0]['start'],result[0]['end']),(start,end))

    def test_profile_mentions(self):
        df=pd.DataFrame({'Tên hàng':['Cà phê sữa','Trà đào'],'Trạng thái':['Hủy','Đang giao']})
        profiler=Profiler({'sales':df},{'kinds':{},'readme':'ghi chú'})
        result=profiler.find_mentions('ca phe sua bán được bao nhiêu')
        self.assertEqual(result[0]['value'],'Cà phê sữa')
        self.assertEqual(profiler.profile['tables']['sales']['rows'],2)

    def test_dedupe_transaction_id(self):
        from datamate.loader import _postprocess
        df=pd.DataFrame({'Mã giao dịch':['D1','D1','D2'],'Thanh tien':[10,10,10]})
        self.assertEqual(len(_postprocess(df,[],'lines')),2)


class SandboxTests(unittest.TestCase):
    def test_isolation_error_and_kill_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            pd.DataFrame({'Mã đơn':['D1','D2'],'Giá trị':[10,20]}).to_csv(path/'sales.csv',index=False)
            box=Sandbox(path,pd.DataFrame(),'test rules')
            try:
                first=box.run("tables['sales'].iloc[0,1]=999\nanswer('number',int(tables['sales'].iloc[0,1]))",'2026-01-01',10)
                self.assertEqual(first['answer']['answer'],999,first)
                second=box.run("answer('number',int(tables['sales'].iloc[0,1]))",'2026-01-01',10)
                self.assertEqual(second['answer']['answer'],10,second)
                bad=box.run("raise ValueError('broken')",'2026-01-01',10)
                self.assertIn('broken',bad['error'])
                timeout=box.run('while True: pass','2026-01-01',2)
                self.assertEqual(timeout['error'],'Execution timeout')
            finally: box.close()


class ScriptedLLM:
    def __init__(self, reject=False, hard=False):
        self.stages=[]; self.reject=reject; self.verifications=0
    def complete(self, role, system, prompt, stage='', timeout=120):
        self.stages.append(stage)
        if stage in ('code','candidate_b'): return "print('evidence')\nanswer('number',12)"
        if stage=='verify':
            self.verifications+=1
            if self.reject and self.verifications==1: return '{"verdict":"fix","issues":["wrong filter"],"confidence":0.1}'
            return '{"verdict":"ok","issues":[],"confidence":0.9}'
        return '{"choice":"A","issues":["filters and evidence agree"]}'


class FakeSandbox:
    def run(self, code, as_of, timeout=20):
        return {'answer':{'type':'number','answer':12},'error':None,'stdout':'rows=2; total=12'}


class RoutingTests(unittest.TestCase):
    def solve(self, question, llm, retries=5):
        profiler=Profiler({}, {'readme':''})
        agent=Agent(llm,profiler,FakeSandbox(),'Rules',pd.DataFrame(),max_retries=retries)
        return agent.solve({'question':question,'as_of_date':'2026-01-30'})

    def test_no_second_candidate_for_easy_verified_question(self):
        llm=ScriptedLLM(); result,log=self.solve('doanh thu tháng này',llm)
        self.assertEqual(result['answer'],12,log)
        self.assertNotIn('candidate_b',llm.stages)
        self.assertIn('plan',llm.stages)
        self.assertNotIn('plan_verify',llm.stages)

    def test_fix_only_after_verifier_requests_it(self):
        llm=ScriptedLLM(reject=True); result,log=self.solve('doanh thu tháng này',llm)
        self.assertEqual(llm.stages.count('code'),2)
        self.assertEqual(result['answer'],12,log)

    def test_hard_question_uses_single_verified_code_path(self):
        llm=ScriptedLLM(); result,log=self.solve('tổng công nợ đến hôm nay',llm)
        self.assertEqual(llm.stages,['plan','code','verify'])
        self.assertEqual(result['answer'],12,log)

    def test_mock_never_pretends_accuracy(self):
        result,_=self.solve('doanh thu tháng này',MockLLM())
        self.assertEqual(result['type'],'abstain')


class CLITests(unittest.TestCase):
    def test_incremental_output_resume_partial_tail_and_input_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); split=root/'split'; business=split/'data'/'store'
            business.mkdir(parents=True)
            pd.DataFrame({'Mã đơn':['A','B'],'Giá trị':[10,20]}).to_csv(business/'sales.csv',index=False)
            (split/'questions.jsonl').write_text(json.dumps({'id':'q1','business_id':'store','question':'doanh thu tháng này','as_of_date':'2026-01-30'})+'\n',encoding='utf-8')
            (split/'rulebook.md').write_text('Use provided data.',encoding='utf-8')
            pd.DataFrame({'date':['2026-01-01']}).to_csv(split/'calendar.csv',index=False)
            out=root/'output'/'submission.jsonl'
            cmd=[sys.executable,str(Path(__file__).resolve().parents[1]/'run.py'),'--split_dir',str(split),'--out',str(out),'--backend','mock','--concurrency','1']
            run=subprocess.run(cmd,capture_output=True,text=True,timeout=45)
            self.assertEqual(run.returncode,0,run.stderr)
            rows=[json.loads(l) for l in out.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(rows),1); self.assertEqual(rows[0]['type'],'abstain')
            self.assertTrue((out.parent/'logs/q1.json').exists())
            with out.open('ab') as f: f.write(b'{"id":')
            resumed=subprocess.run(cmd+['--resume'],capture_output=True,text=True,timeout=20)
            self.assertEqual(resumed.returncode,0,resumed.stderr)
            self.assertEqual(len(out.read_text(encoding='utf-8').splitlines()),1)
            (split/'rulebook.md').write_text('Changed rulebook.',encoding='utf-8')
            mismatch=subprocess.run(cmd+['--resume'],capture_output=True,text=True,timeout=20)
            self.assertNotEqual(mismatch.returncode,0)
            self.assertIn('mismatch',mismatch.stderr)

    def test_global_deadline_emits_abstain(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'questions.jsonl').write_text(json.dumps({'id':'q1','business_id':'missing','question':'doanh thu','as_of_date':'2026-01-30'})+'\n',encoding='utf-8')
            (root/'rulebook.md').write_text('Rules',encoding='utf-8')
            (root/'calendar.csv').write_text('date\n2026-01-01\n',encoding='utf-8')
            out=root/'output/submission.jsonl'
            result=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'run.py'),'--split_dir',str(root),'--out',str(out),'--backend','mock','--total_budget','0'],capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr)
            log=json.loads((out.parent/'logs/q1.json').read_text(encoding='utf-8'))
            self.assertEqual(log['reason'],'global time budget exhausted')


class DebugBundleTests(unittest.TestCase):
    def test_notebook_logs_failure_and_top_level_exports_in_finally(self):
        notebook=json.loads((Path(__file__).resolve().parents[1]/'colab_run.ipynb').read_text(encoding='utf-8'))
        definitions=[]
        for cell in notebook['cells']:
            if cell['cell_type']!='code': continue
            tree=ast.parse(''.join(cell['source']))
            definitions.extend(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='run_logged')
        self.assertEqual(len(definitions),1)
        with tempfile.TemporaryDirectory() as directory:
            namespace={'RUN_DIR':Path(directory),'subprocess':subprocess,'json':json,
                       'project_env':lambda:None}
            exec(compile(ast.Module(body=definitions,type_ignores=[]),'<notebook helper>','exec'),namespace)
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    namespace['run_logged']([sys.executable,'-c',"print('diagnostic'); raise SystemExit(3)"],'failure')
            status=json.loads((Path(directory)/'failure.status.json').read_text())
            self.assertEqual(status['returncode'],3)
            self.assertIn('diagnostic',(Path(directory)/'failure.log').read_text(encoding='utf-8'))
        all_source='\n'.join(''.join(c.get('source',[])) for c in notebook['cells'])
        self.assertIn('finally:',all_source)
        self.assertIn('export_debug_bundle()',all_source)
        self.assertIn('runtime.unassign()',all_source)

    def test_bundle_keeps_diagnostics_source_and_inputs_without_weights(self):
        from export_debug import export_bundle
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); run=root/'run'; split=root/'split'; model=root/'model'
            (run/'logs').mkdir(parents=True); split.mkdir(); model.mkdir()
            (run/'submission.jsonl').write_text('{"id":"q1","type":"abstain"}\n',encoding='utf-8')
            (run/'logs/q1.json').write_text(json.dumps({'seconds':1,'final':{'type':'abstain'},
                'context':'profile','events':[{'stage':'execute','error':'bad code'}]}),encoding='utf-8')
            for name in ['questions.jsonl','rulebook.md','calendar.csv']:
                (split/name).write_text('test',encoding='utf-8')
            (split/'answers.jsonl').write_text('must not include',encoding='utf-8')
            (model/'config.json').write_text('{"model_type":"test"}',encoding='utf-8')
            (model/'model.safetensors').write_bytes(b'not a real weight')
            servers=root/'servers'; servers.mkdir()
            (servers/'gpu_memory.jsonl').write_text('{"free_mib":13731}\n',encoding='utf-8')
            archive=export_bundle(run,split,server_logs=servers,model_dirs=[model],collect_environment=False)
            with zipfile.ZipFile(archive) as z:
                names=z.namelist()
                self.assertIn('source/datamate/agent.py',names)
                self.assertIn('run/logs/q1.json',names)
                self.assertIn('server_logs/gpu_memory.jsonl',names)
                self.assertIn('split/questions.jsonl',names)
                self.assertNotIn('split/answers.jsonl',names)
                self.assertFalse(any(x.endswith('.safetensors') or x.endswith('.zip') for x in names))
                env=json.loads(z.read('run/environment.json'))
                self.assertIn('config.json',env['models'][0]['files'])
                summary=json.loads(z.read('run/debug_summary.json'))
                self.assertEqual(summary['execution_errors'],{'bad code':1})
                self.assertEqual(summary['questions_logged'],1)


class ServerConfigurationTests(unittest.TestCase):
    def test_launcher_retries_only_measured_early_reservation_failure(self):
        import start_servers
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            processes=[]; commands=[]
            def launch(command, **kwargs):
                commands.append(command)
                proc=mock.Mock(pid=1000+len(commands))
                proc.poll.return_value=1 if len(commands)==2 else None
                processes.append(proc)
                if len(commands)==2:
                    kwargs['stdout'].write('Free memory on device cuda:0 (13.41/39.49 GiB) on startup is less than desired GPU memory utilization (0.35, 13.82 GiB).\n')
                    kwargs['stdout'].flush()
                return proc
            snapshots=[{'total_mib':39.49*1024,'free_mib':free,'used_mib':0,'gpu':'0','time':0}
                       for free in [40000,16000,16000,13700,16000,1000]]
            with mock.patch.object(sys,'argv',['start_servers.py','--log_dir',str(root),'--runtime_reserve_mib','0','--verifier_pool_gib','24','--skip_warmup','--skip_vram_monitor']), \
                 mock.patch('start_servers.gpu_layout',return_value=[('0',.64),('0',.35)]), \
                 mock.patch('start_servers.kv_cache_flag',return_value='--kv-cache-memory-bytes'), \
                 mock.patch('start_servers.gpu_memory_snapshot',side_effect=snapshots), \
                 mock.patch('start_servers.subprocess.Popen',side_effect=launch), \
                 mock.patch('start_servers.requests.get') as health, \
                 mock.patch('start_servers.stop_process') as stop, \
                 mock.patch('socket.socket') as socket, contextlib.redirect_stdout(io.StringIO()):
                health.return_value.ok=True
                socket.return_value.__enter__.return_value.connect_ex.return_value=1
                start_servers.main()
            self.assertEqual(len(commands),3)
            first=float(commands[1][commands[1].index('--gpu-memory-utilization')+1])
            second=float(commands[2][commands[2].index('--gpu-memory-utilization')+1])
            self.assertEqual(first,.35); self.assertAlmostEqual(second,.3269)
            stop.assert_called_once_with(processes[1])
            config=json.loads((root/'verifier.config.json').read_text())
            self.assertEqual(len(config['attempts']),2)
            self.assertEqual(config['target_gpu_memory_utilization'],.35)
            self.assertEqual(len((root/'gpu_memory.jsonl').read_text().splitlines()),6)
            self.assertEqual(json.loads((root/'pids.json').read_text())['verifier'],1003)

    def test_effective_fraction_uses_actual_free_memory(self):
        from start_servers import bounded_fraction
        snapshot={'total_mib':39.49*1024,'free_mib':13.41*1024}
        fraction=bounded_fraction(.35,snapshot)
        self.assertLess(fraction,.35)
        self.assertLessEqual(fraction*snapshot['total_mib'],snapshot['free_mib']-768)
        self.assertAlmostEqual(fraction,.3205,places=4)
        self.assertEqual(bounded_fraction(.64,{'total_mib':40960,'free_mib':40000}),.64)
        with self.assertRaises(RuntimeError): bounded_fraction(.35,{'total_mib':40960,'free_mib':500})

    def test_engine_measured_reservation_failure_is_parsed(self):
        from start_servers import free_memory_failure,bounded_fraction,failure_message
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'verifier.log'
            path.write_text('ValueError: Free memory on device cuda:0 (13.41/39.49 GiB) on startup is less than desired GPU memory utilization (0.35, 13.82 GiB).',encoding='utf-8')
            snapshot=free_memory_failure(path)
            self.assertAlmostEqual(snapshot['free_mib'],13.41*1024)
            self.assertAlmostEqual(bounded_fraction(.35,snapshot,512),.3269,places=4)
            self.assertIn('startup reservation failure',failure_message('verifier',path))

    def test_old_failure_does_not_trigger_retry_of_different_current_error(self):
        from start_servers import free_memory_failure
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'verifier.log'
            path.write_text('Free memory on device cuda:0 (13.41/39.49 GiB) on startup is less than desired\nLAUNCH new command\nValueError: 1.11 GiB KV cache is needed, larger than available memory',encoding='utf-8')
            self.assertIsNone(free_memory_failure(path))

    def test_memory_pools_leave_cache_room_and_headroom(self):
        from start_servers import layout_for_memory
        layout=layout_for_memory([40960])
        # A100 40GB chạy chung 2 model: fraction chỉ là ngưỡng kiểm tra lúc khởi động, KV cấp tuyệt đối.
        self.assertEqual(layout,[('0',.64),('0',.33)])
        self.assertAlmostEqual(sum(x[1] for x in layout),.97)
        self.assertEqual(layout_for_memory([81920]),[('0',.55),('0',.30)])
        self.assertEqual(layout_for_memory([32768,32768]),[('0',.99),('1',.99)])
        with self.assertRaises(RuntimeError): layout_for_memory([24576])

    def test_text_only_command_and_prefill_cap(self):
        from start_servers import server_command
        from argparse import Namespace
        args=Namespace(max_model_len=32768,max_num_seqs=8,max_num_batched_tokens=2048,quantization=None,enforce_eager=False)
        command=server_command('coder','local/model',8000,.62,args)
        self.assertIn('--language-model-only',command)
        self.assertIn('--enable-chunked-prefill',command)
        self.assertEqual(command[command.index('--max-num-batched-tokens')+1],'2048')
        self.assertNotIn('--limit-mm-per-prompt',command)
        args.enforce_eager=True
        self.assertIn('--enforce-eager',server_command('coder','local/model',8000,.62,args))

    def test_startup_error_reports_kv_root_cause(self):
        from start_servers import failure_message
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'coder.log'
            path.write_text('ValueError: 1.11 GiB KV cache is needed, larger than available memory 0.01 GiB',encoding='utf-8')
            message=failure_message('coder',path)
            self.assertIn('KV cache budget is insufficient',message)
            self.assertIn('1.11 GiB',message)
            self.assertNotIn('try --quantization fp8',message)


if __name__=='__main__': unittest.main()

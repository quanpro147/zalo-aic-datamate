import ast
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pandas as pd
from datamate.llm import code_response,LocalLLM
from datamate.contracts import validate_review
from datamate.helpers import count_orders,debt_by_order,Periods,checked_merge,shift_mask
import setup_colab


class SetupTests(unittest.TestCase):
    def test_cache_archive_roundtrip_and_path_safety(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);src=root/'source';src.mkdir()
            (src/'file.txt').write_text('cached')
            setup_colab.pack_directory(src,root/'cache.tar')
            setup_colab.unpack_directory(root/'cache.tar',root/'restored')
            self.assertEqual((root/'restored/file.txt').read_text(),'cached')
            with tarfile.open(root/'bad.tar','w') as tar:
                info=tarfile.TarInfo('../escape');info.size=1;tar.addfile(info,io.BytesIO(b'x'))
            with self.assertRaises(ValueError): setup_colab.unpack_directory(root/'bad.tar',root/'restored')

    def test_environment_install_is_targeted_to_venv_and_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);calls=[]
            def run(command):
                calls.append([str(x) for x in command])
                if 'venv' in command:
                    py=setup_colab.python_in(root/'env');py.parent.mkdir(parents=True);py.touch()
            with mock.patch('setup_colab.ensure_uv',return_value=Path('uv')),mock.patch('setup_colab.run',side_effect=run):
                py=setup_colab.ensure_environment(root/'wheels',root)
                self.assertEqual(py,setup_colab.python_in(root/'env'))
                self.assertTrue(any('--python' in c and str(py) in c and 'install' in c for c in calls))
                self.assertTrue(any('--no-index' in c for c in calls))
                count=len(calls)
                setup_colab.ensure_environment(root/'wheels',root)
                self.assertEqual(len(calls),count)

    def test_model_fetched_from_hub_once_per_revision(self):
        import types
        calls=[]
        def snapshot_download(repo,revision,local_dir,max_workers):
            calls.append((repo,revision))
            Path(local_dir).mkdir(parents=True,exist_ok=True)
            (Path(local_dir)/'model.safetensors').write_bytes(b'1234')
        hub=types.SimpleNamespace(snapshot_download=snapshot_download,
                                  HfApi=lambda: types.SimpleNamespace(model_info=lambda repo: types.SimpleNamespace(sha='latest-sha')))
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(sys.modules,{'huggingface_hub':hub}):
            dest=Path(directory)/'coder'
            setup_colab.fetch_model('Qwen/Qwen3.5-9B','revision-1',dest)
            setup_colab.fetch_model('Qwen/Qwen3.5-9B','revision-1',dest)
            self.assertEqual(calls,[('Qwen/Qwen3.5-9B','revision-1')])
            self.assertEqual((dest/'.zaic_revision').read_text(),'revision-1')
            setup_colab.fetch_model('Qwen/Qwen3.5-9B',None,dest)
            self.assertEqual(calls[-1],('Qwen/Qwen3.5-9B','latest-sha'))

    def test_notebooks_parse_and_project_commands_use_project_python(self):
        root=Path(__file__).resolve().parents[1]
        for name in ['colab_run.ipynb','prepare_assets.ipynb']:
            nb=json.loads((root/name).read_text(encoding='utf-8'))
            for cell in nb['cells']:
                if cell['cell_type']!='code':continue
                source=''.join(cell['source']);ast.parse(source)
                if name=='colab_run.ipynb':
                    self.assertNotIn("'-m','pip','install','-r'",source)
                    if "'khoa/start_servers.py'" in source or "'khoa/run.py'" in source and 'run_logged([' in source:
                        self.assertNotIn("run_logged([sys.executable,'khoa/run.py'",source)
                        self.assertNotIn("run_logged([sys.executable,'khoa/start_servers.py'",source)


class ContractTests(unittest.TestCase):
    def test_unclosed_python_fence_and_unanswerable_adapter(self):
        self.assertEqual(code_response("```python\nanswer('number', 1)"),"answer('number', 1)")
        code=code_response('{"type":"unanswerable","answer":{"reason":"missing cost"}}')
        reasons=[];exec(code,{'unanswerable':reasons.append})
        self.assertEqual(reasons,['missing cost'])
        self.assertEqual(code_response('{"type":"number","answer":123}'),'{"type":"number","answer":123}')

    def test_final_answer_is_not_accepted_as_review(self):
        with self.assertRaises(ValueError):validate_review('verify',{'type':'number','answer':123})
        self.assertEqual(validate_review('verify',{'verdict':'ok','issues':[],'confidence':.9})['verdict'],'ok')

    def test_client_sends_strict_stage_schema(self):
        llm=LocalLLM();session=mock.Mock();response=mock.Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':'{"verdict":"ok","issues":[],"confidence":0.9}'},'finish_reason':'stop'}]}
        session.post.return_value=response
        with mock.patch.object(llm,'session',return_value=session): llm.complete('verifier','system','context',stage='verify')
        payload=session.post.call_args.kwargs['json']
        self.assertEqual(payload['response_format']['type'],'json_schema')
        self.assertTrue(payload['response_format']['json_schema']['strict'])
        self.assertIn('audit only',payload['messages'][0]['content'])

    def test_format_repair_does_not_regenerate_valid_code(self):
        from datamate.agent import Agent
        from datamate.profiler import Profiler
        class LLM:
            def __init__(self):self.codes=0;self.reviews=0
            def complete(self,role,system,prompt,stage='',timeout=120):
                if stage=='plan':return 'Count distinct valid orders.'
                if stage=='plan_verify':return '{"ok":true,"issues":[]}'
                if stage=='code':self.codes+=1;return "answer('number',12)"
                if stage=='verify':
                    self.reviews+=1
                    return '{"type":"number","answer":12}' if self.reviews==1 else '{"verdict":"ok","issues":[],"confidence":0.9}'
                raise AssertionError(stage)
        box=mock.Mock();box.run.return_value={'answer':{'type':'number','answer':12},'error':None,'stdout':'distinct orders=12'}
        llm=LLM();agent=Agent(llm,Profiler({}, {'readme':''}),box,'rules',pd.DataFrame())
        result,log=agent.solve({'question':'số đơn tháng này','as_of_date':'2026-01-30'})
        self.assertEqual(result['answer'],12,log)
        self.assertEqual((llm.codes,llm.reviews),(1,2))


class BusinessAndMemoryTests(unittest.TestCase):
    def test_old_monitor_ready_marker_cannot_validate_new_process(self):
        from start_servers import monitor_ready_for
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'ready.json';path.write_text('{"pid":123}')
            self.assertTrue(monitor_ready_for(path,123))
            self.assertFalse(monitor_ready_for(path,456))
    def test_debt_preaggregates_payments_and_filters_cutoff_status_cod(self):
        orders=pd.DataFrame({'id':['A','B','C','D','E'],'date':pd.to_datetime(['2026-01-01']*4+['2026-02-01']),
            'total':[100]*5,'status':['completed','returned','cancelled','completed','completed'],
            'pay':['debt','debt','debt','COD','debt']})
        payments=pd.DataFrame({'order':['A','A','B','A'],'date':pd.to_datetime(['2026-01-02','2026-01-03','2026-01-02','2026-02-01']),
                               'amount':[20,30,10,50]})
        result=debt_by_order(orders,payments,order_col='id',order_date_col='date',total_col='total',status_col='status',pay_col='pay',
            payment_order_col='order',payment_date_col='date',payment_amount_col='amount',as_of='2026-01-31')
        self.assertEqual(dict(zip(result['id'],result['_debt'])),{'A':50,'B':90})
        self.assertEqual(len(result),2)

    def test_distinct_order_count_and_checked_join(self):
        df=pd.DataFrame({'id':['A','A','B','C'],'status':['completed','completed','returned','shipping']})
        self.assertEqual(count_orders(df,'id',status_col='status'),2)
        with self.assertRaises(pd.errors.MergeError):
            checked_merge(df,pd.DataFrame({'id':['A','A']}),on='id',validate='many_to_one')
        times=pd.Series(['2026-01-01 05:59','2026-01-01 06:00','2026-01-01 13:59','2026-01-01 14:00'])
        self.assertEqual(shift_mask(times).tolist(),[False,True,True,False])

    def test_coder_absolute_pool_cap_on_80gb_and_32gb(self):
        from start_servers import bounded_fraction
        for total in [81920,32768]:
            fraction=bounded_fraction(.99,{'total_mib':total,'free_mib':total},reserve_mib=0,pool_gib=30)
            self.assertLessEqual(fraction*total/1024,30)
        from monitor_vram import process_family,measured_gib
        family=process_family(100,{100:1,101:100,102:101,200:1})
        self.assertEqual(family,{100,101,102})
        self.assertEqual(measured_gib([{'pid':101,'bytes':30*1024**3},{'pid':200,'bytes':10*1024**3}],family),30)


if __name__=='__main__':unittest.main()

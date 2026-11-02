import json
from pathlib import Path
import sys
import tempfile
import unittest
import contextlib
import io
import subprocess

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
        if stage=='plan': return 'Aggregate valid orders in the requested month.'
        if stage=='plan_verify': return '{"ok":true,"issues":[]}'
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
        self.assertLess(llm.stages.index('plan_verify'),llm.stages.index('code'))

    def test_fix_only_after_verifier_requests_it(self):
        llm=ScriptedLLM(reject=True); result,log=self.solve('doanh thu tháng này',llm)
        self.assertEqual(llm.stages.count('code'),2)
        self.assertEqual(result['answer'],12,log)

    def test_hard_question_compares_evidence(self):
        llm=ScriptedLLM(); result,log=self.solve('tổng công nợ đến hôm nay',llm)
        self.assertIn('candidate_b',llm.stages); self.assertIn('select',llm.stages)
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


if __name__=='__main__': unittest.main()

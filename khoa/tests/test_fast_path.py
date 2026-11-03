"""Fast/code routing with fixed mocked intents; no model or reference answer file."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.agent import Agent
from datamate.profiler import Profiler
from datamate.intent_rules import parse_intent_rules
from datamate.metrics import Intent,NotApplicable
from datamate.semantic import build_views
from datamate.intent_examples import EXAMPLES
from datamate.contracts import SCHEMAS
from datamate.rule_variants import KNOWN

RULES='\n'.join('| '+k+' | '+v+' |' for k,v in KNOWN['train'].items())
TABLES={'sales':pd.DataFrame({'order_id':['A','A','B'],
                             'order date':pd.to_datetime(['2026-01-02','2026-01-02','2026-01-03']),
                             'status':['completed']*3,'product name':['Tea','Coffee','Tea'],
                             'qty':[1,1,2],'line amount':[10,20,30]})}


class FixedLLM:
    def __init__(self,intent,choice='rules',code_answer=60,selector='A',broken=False):
        self.intent=intent;self.choice=choice;self.stages=[];self.code_answer=code_answer
        self.selector=selector;self.broken=broken;self.systems={}
    def complete(self,role,system,prompt,stage='',timeout=300):
        self.stages.append(stage);self.systems[stage]=system
        if stage=='intent':
            return json.dumps(self.intent.to_dict())
        if stage=='intent_verify':
            return json.dumps({'choice':self.choice,'issues':[]})
        if stage in ('code','candidate_b'):
            return "answer('number',"+str(self.code_answer)+")"
        if stage=='verify':
            return '{"verdict":"fix","issues":["unfinished' if self.broken else '{"verdict":"ok","issues":[],"confidence":0.95}'
        if stage=='select':
            return json.dumps({'choice':self.selector,'issues':[]})
        raise AssertionError(stage)


class FastPathTests(unittest.TestCase):
    def agent(self,llm,rules=RULES,answer=60):
        views=build_views(TABLES,{})
        box=Mock();box.run.return_value={'answer':{'type':'number','answer':answer},'error':None,'stdout':'line sum='+str(answer)}
        agent=Agent(llm,Profiler(TABLES,{'readme':''}),box,rules,pd.DataFrame(),views=views)
        return agent

    def question(self,text='doanh thu tháng 1/2026'):
        return {'question':text,'as_of_date':'2026-01-31'}

    def intent(self,metric='revenue'):
        return Intent(metric,{'start':'2026-01-01','end':'2026-01-31'})

    def test_matching_intents_take_fast_without_code_or_verifier(self):
        llm=FixedLLM(self.intent())
        result,log=self.agent(llm).solve(self.question())
        self.assertEqual(result,{'type':'number','answer':60},log)
        self.assertEqual(llm.stages,['intent'])
        self.assertEqual(log['path'],'fast')
        self.assertTrue(log['views_report']['roles']['orders']['ok'])
        self.assertEqual(log['fast_evidence']['orders_valid'],2)
        self.assertNotIn('HELPER SIGNATURES',llm.systems['intent'])

    def test_differing_intents_require_intent_verifier(self):
        llm=FixedLLM(self.intent('order_count'),choice='rules')
        result,log=self.agent(llm).solve(self.question())
        self.assertEqual(result['answer'],60,log)
        self.assertEqual(llm.stages,['intent','intent_verify'])
        self.assertEqual(log['intent_choice'],'rules')

    def test_none_and_not_applicable_fall_back_to_code(self):
        for choice,unknown in [('none',False),('rules',True)]:
            llm=FixedLLM(self.intent('order_count'),choice=choice)
            rules=RULES.replace(KNOWN['train']['Doanh thu một đơn'],'Use payments.') if unknown else RULES
            result,log=self.agent(llm,rules).solve(self.question())
            self.assertEqual(log['path'],'code',log)
            self.assertIn('code',llm.stages)
            self.assertEqual(result['answer'],60,log)

    def test_metric_exception_falls_back(self):
        llm=FixedLLM(self.intent())
        with patch('datamate.agent.metric_run',side_effect=ArithmeticError('synthetic failure')):
            result,log=self.agent(llm).solve(self.question())
        self.assertEqual(log['path'],'code')
        self.assertIn('code',llm.stages)

    def test_hard_fast_and_code_match_or_selector_none_keeps_fast(self):
        question=self.question('doanh thu tháng 1/2026 tăng hay giảm bao nhiêu % so với tháng trước')
        llm=FixedLLM(self.intent(),choice='llm')
        # A fixed mocked hard classification tests corroboration independently of period coverage.
        classification={'category':'revenue','tags':['revenue'],'difficulty':'hard'}
        for code_answer,selector in [(60,'A'),(999,'none'),(999,'B')]:
            llm=FixedLLM(self.intent(),code_answer=code_answer,selector=selector)
            agent=self.agent(llm,answer=code_answer)
            with patch('datamate.agent.classify',return_value=classification):
                result,log=agent.solve(self.question())
            self.assertEqual(log['path'],'fast+code',log)
            self.assertEqual(result['answer'],999 if selector=='B' else 60,log)
            self.assertEqual(llm.stages.count('code'),1)
            self.assertNotIn('candidate_b',llm.stages)

    def test_failed_corroboration_does_not_erase_fast(self):
        llm=FixedLLM(self.intent())
        agent=self.agent(llm)
        with patch('datamate.agent.classify',return_value={'category':'revenue','tags':['revenue'],'difficulty':'hard'}),patch.object(agent,'_code_path',side_effect=TimeoutError('deadline')):
            result,log=agent.solve(self.question())
        self.assertEqual(result['answer'],60,log)
        self.assertEqual(log['path'],'fast+code')
        self.assertIn('code_corroboration_error',log)

    def test_unreviewed_code_cannot_override_mismatching_metric(self):
        llm=FixedLLM(self.intent(),code_answer=999,broken=True)
        agent=self.agent(llm,answer=999)
        with patch('datamate.agent.classify',return_value={'category':'revenue','tags':['revenue'],'difficulty':'hard'}):
            result,log=agent.solve(self.question())
        self.assertEqual(result['answer'],60,log)
        self.assertNotIn('select',llm.stages)
        self.assertEqual(log['verifier_repairs'],0)

    def test_unsupported_inventory_never_uses_intent(self):
        llm=FixedLLM(self.intent())
        result,log=self.agent(llm).solve(self.question('tồn kho cuối ngày 31/01/2026 là bao nhiêu'))
        self.assertEqual(log['path'],'code')
        self.assertNotIn('intent',llm.stages)

    def test_candidate_comparison_uses_numeric_and_table_output_semantics(self):
        from datamate.agent import same_answer
        self.assertTrue(same_answer({'type':'number','answer':12},{'type':'number','answer':12.0}))
        self.assertFalse(same_answer({'type':'number','answer':12},{'type':'string','answer':'12'}))
        a={'type':'table','answer':{'columns':['customer','amount'],'rows':[['A',1],['B',2]]}}
        b={'type':'table','answer':{'columns':['customer','amount'],'rows':[['B',2],['A',1]]}}
        self.assertTrue(same_answer(a,b))

    def test_notebook_smoke_accepts_fast_without_execution_and_rejects_empty(self):
        import ast
        root=Path(__file__).resolve().parents[1]
        notebook=json.loads((root/'colab_run.ipynb').read_text(encoding='utf-8'))
        source=next(''.join(c['source']) for c in notebook['cells'] if c['cell_type']=='code' and 'smoke_logs=' in ''.join(c['source']))
        assertion=next(node for node in ast.parse(source).body if isinstance(node,ast.Assert))
        code=compile(ast.Module(body=[assertion],type_ignores=[]),'<smoke contract>','exec')
        for logs in [[{'path':'fast','fast_answer':{'type':'number','answer':60},'events':[]}],
                     [{'path':'code','events':[{'stage':'execute'}]}]]:
            exec(code,{'smoke_logs':logs})
        with self.assertRaises(AssertionError):
            exec(code,{'smoke_logs':[{'path':'code','events':[]}]})

    def test_examples_and_schema_have_intents_without_answer_or_ids(self):
        self.assertTrue(10<=len(EXAMPLES)<=20)
        self.assertEqual(set(SCHEMAS['intent']['properties']),set(Intent.__dataclass_fields__))
        for example in EXAMPLES:
            self.assertEqual(set(example),{'question','as_of_date','intent'})
            self.assertNotIn('answer',example['intent'])
            Intent.from_dict(example['intent'])


if __name__=='__main__':
    unittest.main()

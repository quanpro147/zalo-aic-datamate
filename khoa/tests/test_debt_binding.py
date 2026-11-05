"""Registry and debt dispatch acceptance, using independent synthetic ledger oracles."""
import ast
import copy
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

import pandas as pd

KHOA=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(KHOA));sys.path.insert(0,str(KHOA/'validation'));sys.path.insert(0,str(KHOA/'tools'))
from synthetic_shops import shop
from datamate.tool_specs import TOOL_SPECS, ToolSpec, Param, bind_call, binding_fields, prompt_specs, ToolContractError, normalize
from datamate.verified_tools import VerifiedTools, checked, static_tool_errors
from datamate.debt_binding import eligibility, validate_binding, dispatch, decline, reference_catalog, execution_code
from datamate.compute_plan import PLAN_VERSION
from datamate.profiler import Profiler
from datamate.agent import Agent
from datamate.sandbox import _run_child
from datamate.llm import stage_max_tokens, stage_thinks
from build_verifier_set import build, evaluation_request
from score_verifier import score
from warmup_servers import warmup_servers


class RegistryTests(unittest.TestCase):
    def test_type_matrix_and_binding_wire_schema(self):
        import jsonschema
        from datamate.debt_binding import BIND_SCHEMA
        f=shop();frame=pd.DataFrame({'x':[1]})
        matrix=[(Param('frame'),frame,1),(Param('column',frame='f'),['x'],['x','x']),
                (Param('columns',frame='f'),('x',),[1]),(Param('date'),'2026-01-01',True),
                (Param('policy',choices=('keep',)),'keep',False),(Param('bool'),True,1),
                (Param('rule'),f['rulebook'], 'invented provenance quote')]
        for param,valid,invalid in matrix:
            with self.subTest(kind=param.kind):
                normalize(param,valid,{'f':frame},f['rulebook'])
                with self.assertRaises((ValueError,TypeError)): normalize(param,invalid,{'f':frame},f['rulebook'])
        jsonschema.Draft202012Validator.check_schema(BIND_SCHEMA)
        schema=jsonschema.Draft202012Validator(BIND_SCHEMA)
        self.assertFalse(list(schema.iter_errors(f['plan'])))
        self.assertFalse(list(schema.iter_errors(decline('unsupported'))))
        # vLLM guided decoding rejects this otherwise-valid JSON Schema keyword.
        # Runtime validation still rejects duplicate evidence IDs.
        self.assertNotIn('uniqueItems',json.dumps(BIND_SCHEMA))

    def test_spec_signatures_match_all_real_methods(self):
        for name,spec in TOOL_SPECS.items():
            with self.subTest(tool=name):
                self.assertEqual(str(spec.signature()),str(inspect.signature(getattr(VerifiedTools(),name))))
                self.assertIn('tools.'+name,prompt_specs())
                self.assertEqual(set(binding_fields(name)['inputs']['required']),set(spec.positional))

    def test_normalization_and_collected_errors(self):
        f=shop();plan=f['plan'];params=plan['params'];frames={k:f['tables'][v] for k,v in plan['inputs'].items()}
        raw_rule=f['rulebook'].splitlines()[4]
        bound=bind_call('debt',[],{**frames,**params,'payment_key':params['payment_key'][0],
            'order_key':[params['order_key']],'rule':'"'+raw_rule.replace(' ','  ')+'"'},runtime_text=f['rulebook'])
        self.assertEqual(bound['payment_key'],params['payment_key'])
        self.assertEqual(bound['order_key'],params['order_key'])
        with self.assertRaises(ToolContractError) as exc:
            bind_call('debt',[],{'bogus':1,'negative_balance':False,'cutoff':True})
        for text in ('bogus','missing required','negative_balance','cutoff','Exact signature'):
            self.assertIn(text,str(exc.exception))

    def test_shared_registry_handles_added_fake_tool_without_other_edits(self):
        TOOL_SPECS['fixture_total']=ToolSpec({'frame':Param('frame'),'column':Param('column',frame='frame')},
            ('frame',),'tools.fixture_total(frame, column="value")')
        class Tools(VerifiedTools):
            @checked
            def fixture_total(self,frame,*,column): return float(frame[column].sum())
        try:
            self.assertIn('fixture_total',prompt_specs())
            self.assertIn('column',binding_fields('fixture_total')['params']['required'])
            self.assertFalse(static_tool_errors("tools.fixture_total(frame, column='value')",['frame']))
            self.assertEqual(Tools().fixture_total(pd.DataFrame({'value':[2,3]}),column=['value']),5)
            with self.assertRaises(ToolContractError): Tools().fixture_total(pd.DataFrame({'other':[1]}),column='value')
        finally: del TOOL_SPECS['fixture_total']

    def test_static_checks_defer_dynamic_args_and_report_all_known_errors(self):
        self.assertFalse(static_tool_errors('mapping={}\ntools.debt(**mapping)'))
        self.assertFalse(static_tool_errors('frames=[]\njoin_options={}\ntools.merge(*frames, **join_options)'))
        errors=static_tool_errors("tools.debt(headers, payments, wrong=1, negative_balance=False)")
        for text in ('wrong','missing required','negative_balance'): self.assertIn(text,str(errors))

    def test_bool_date_missing_columns_duplicate_columns_and_policies_rejected(self):
        f=pd.DataFrame({'x':[1],'y':[2]})
        invalid=[{'left_on':['x','x'],'right_on':['y'],'validate':'m:1'},
                 {'left_on':'unknown','right_on':'y','validate':'m:1'},
                 {'left_on':'x','right_on':'y','validate':True},
                 {'left_on':'x','right_on':'y','validate':'m:1','require_left_coverage':'yes'}]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs),self.assertRaises(ToolContractError):
                bind_call('merge',[f,f],kwargs)


class DebtDispatchTests(unittest.TestCase):
    def execute(self,f):
        tools=VerifiedTools(f['rulebook'],f['meta']['readme'])
        q=f['question']
        value=dispatch(f['tables'],f['plan'],tools,q['as_of_date'],f['rulebook'],f['meta']['readme'],q['question'])
        return value,tools.audit

    def validate(self,f):
        return validate_binding(f['plan'],f['tables'],f['rulebook'],f['meta']['readme'],
                                f['question']['question'],f['question']['as_of_date'])

    def test_twenty_renamed_permuted_synthetic_shops_match_independent_oracle(self):
        for seed in range(20):
            with self.subTest(seed=seed):
                f=shop(seed);before={n:d.copy(deep=True) for n,d in f['tables'].items()}
                self.assertEqual(eligibility(f['tables'],{'category':'debt'})['status'],'eligible')
                value,audit=self.execute(f)
                self.assertEqual(value,f['expected'])
                self.assertEqual(audit[0]['tool'],'debt');self.assertEqual(audit[0]['status'],'passed')
                self.assertEqual(audit[0]['total_balance'],f['expected']['answer'])
                self.assertIn('binding',audit[0]);self.assertIn('filters',audit[0])
                for n in before: pd.testing.assert_frame_equal(before[n],f['tables'][n])

    def test_count_positive_invoice_rows_and_group_by_identity(self):
        f=shop(1);f['plan']['reduce']['op']='count_positive'
        self.assertEqual(self.execute(f)[0]['answer'],f['expected_positive'])
        f['plan']['reduce'].update(op='group_sum',group_by=f['columns']['group'],label=f['columns']['label'])
        f['plan']['output_type']='table'
        rows=self.execute(f)[0]['answer']['rows']
        self.assertEqual(dict(rows),{'An':f['balances']['a'],'Bình':f['balances']['b']})
        f['plan']['reduce']['label']=f['columns']['group']
        self.assertEqual(dict(self.execute(f)[0]['answer']['rows']),{'c1':f['balances']['a'],'c2':f['balances']['b']})

    def test_valid_filter_no_rows_is_zero_and_date_endpoints_need_not_occur(self):
        f=shop();question='Công nợ của khách Chi đến hết ngày 05/01/2026 là bao nhiêu?'
        f['question']['question']=question
        f['plan']['filters'].append({'input':'headers','column':f['columns']['group'],'op':'eq','values':['c3'],
                                    'reference':'Q001'})
        self.assertEqual(self.execute(f)[0]['answer'],0)
        f['plan']['filters'].pop()
        f['plan']['filters'].append({'input':'headers','column':f['plan']['params']['order_date'],
            'op':'date_between','values':['2025-12-31','2026-01-07'],
            'reference':'Q001'})
        self.assertEqual(self.execute(f)[0],f['expected'])

    def test_unknown_columns_rules_operators_and_reductions_are_not_silently_repaired(self):
        for change in ('column','rule','op','reduce','claim','duplicate_evidence'):
            f=shop()
            if change=='column': f['plan']['params']['total']='missing'
            elif change=='rule': f['plan']['params']['rule']='R999'
            elif change=='op': f['plan']['filters'][0]['op']='python'
            elif change=='claim': f['plan']['evidence'][0]='R999'
            elif change=='duplicate_evidence': f['plan']['evidence']=[f['plan']['evidence'][0]]*2
            else: f['plan']['reduce']['op']='arbitrary_code'
            with self.subTest(change=change),self.assertRaises(ToolContractError): self.validate(f)

    def test_reference_ids_are_stable_and_decline_ignores_filler(self):
        f=shop();catalog=reference_catalog(f['rulebook'],f['meta']['readme'],f['question']['question'])
        self.assertEqual(catalog['R005']['text'],f['rulebook'].splitlines()[4])
        self.assertEqual(catalog['Q001']['source'],'question')
        plan=copy.deepcopy(f['plan']);plan['tool']='none';plan['reason']='unsupported'
        self.assertIsNone(validate_binding(plan,f['tables'],f['rulebook'],f['meta']['readme'],
                                           f['question']['question'],f['question']['as_of_date']))

    def test_ambiguous_group_and_missing_receipt_key_rejected(self):
        f=shop();h=f['tables'][f['plan']['inputs']['headers']]
        h.loc[h[f['columns']['group']]=='c2',f['columns']['label']]='An'
        f['plan']['reduce'].update(op='group_sum',group_by=f['columns']['group'],label=f['columns']['label'])
        f['plan']['output_type']='table'
        with self.assertRaises(ToolContractError): self.execute(f)
        f=shop();p=f['tables'][f['plan']['inputs']['payments']]
        p[f['plan']['params']['payment_key'][0]]='duplicate'
        with self.assertRaises(ToolContractError): self.execute(f)

    def test_not_debt_or_no_dated_journal_is_not_eligible(self):
        f=shop()
        self.assertEqual(eligibility(f['tables'],{'category':'revenue'})['status'],'not_eligible')
        self.assertEqual(eligibility({}, {'category':'debt'})['status'],'not_eligible')


class BindingRoutingTests(unittest.TestCase):
    def test_warmup_covers_generic_plan_schema_before_dataset(self):
        class LLM:
            def check_ready(self): return True
            def last_call_info(self): return {'reasoning':'synthetic mock trace'}
            def complete(self,role,system,prompt,stage='',timeout=120):
                if stage=='code': return "answer('number',1)"
                return prompt.rsplit('Return exactly this JSON for the schema smoke test: ',1)[-1]
        with tempfile.TemporaryDirectory() as folder:
            report=warmup_servers(Path(folder)/'warmup.json',6,100,llm=LLM())
        self.assertEqual(report['status'],'passed')
        self.assertEqual(len(report['calls']),10)
        self.assertIn('plan',{c['stage'] for c in report['calls']})

    def solve(self,mode='ok',duplicate=False):
        f=shop(3)
        if duplicate:
            p=f['tables'][f['plan']['inputs']['payments']];p[f['plan']['params']['payment_key'][0]]='duplicate'
        class Box:
            def __init__(self): self.calls=0
            def run(self,code,as_of,timeout=20):
                self.calls+=1
                return _run_child(code,f['tables'],f['meta'],pd.DataFrame(),as_of,f['rulebook'],timeout)
        class LLM:
            def __init__(self): self.stages=[]
            def complete(self,role,system,prompt,stage='',timeout=120):
                self.stages.append(stage)
                if stage=='probe': return '{"checks":[]}'
                if stage=='plan':
                    if mode=='invalid': return '{}'
                    p=f['plan']; headers=p['inputs']['headers']; payments=p['inputs']['payments']
                    return json.dumps({'version':PLAN_VERSION,'objective':'Compute dated receivables',
                        'inputs':[{'alias':'headers','table':headers,'grain':[p['params']['order_key']]},
                                  {'alias':'payments','table':payments,'grain':p['params']['payment_key']}],
                        'filters':[],'joins':[],
                        'steps':[{'id':'S1','op':'checked_tool','inputs':['headers','payments'],'output':'balances',
                                  'columns':[p['params']['total'],p['params']['amount']],
                                  'primitive':'debt','claim':'Build one reconciled balance per invoice'},
                                 {'id':'S2','op':'aggregate','inputs':['balances'],'output':'total','columns':['_balance'],
                                  'primitive':None,'claim':'Sum the requested positive balances'}],
                        'output':{'type':'number','source':'total'},'uncertainties':[]},ensure_ascii=False)
                if stage=='code':
                    return execution_code(f['plan'],f['question']['question']) if mode!='fallback' else "answer('number',0)"
                packet=json.loads(prompt.rsplit('\n',1)[-1])
                has_plan=packet.get('compute_plan') is not None
                if mode=='fix' and self.stages.count('verify')==1:
                    checks=[{'step_id':'S1','status':'contradicted','evidence_refs':['L1'],'issue':'Wrong test filter'},
                            {'step_id':'S2','status':'unverified','evidence_refs':['L1'],'issue':None}] if has_plan else []
                    return json.dumps({'verdict':'fix','issues':['Wrong test filter'],'confidence':0.2,'claim_checks':checks})
                checks=[{'step_id':'S1','status':'supported','evidence_refs':['T1'],'issue':None},
                        {'step_id':'S2','status':'supported','evidence_refs':['L1'],'issue':None}] if has_plan else []
                return json.dumps({'verdict':'ok','issues':[],'confidence':0.9,'claim_checks':checks})
        llm=LLM();box=Box()
        agent=Agent(llm,Profiler(f['tables'],f['meta']),box,f['rulebook'],pd.DataFrame())
        answer,log=agent.solve(f['question'])
        return f,answer,log,llm,box

    def test_generic_plan_reaches_checked_primitive_and_evidence_verify(self):
        f,answer,log,llm,box=self.solve()
        self.assertEqual(answer,f['expected'],log)
        self.assertEqual(llm.stages,['probe','plan','code','verify'])
        self.assertEqual(log['code_attempts'],1)
        self.assertEqual(log['compute_plan']['status'],'validated')
        self.assertEqual(box.calls,1)
        execute=next(e for e in log['events'] if e['stage']=='execute')
        self.assertEqual(execute['tool_audit'][0]['tool'],'debt')
        self.assertEqual(execute['tool_audit'][0]['primitive_id'],'debt@1.1.0')
        self.assertEqual(execute['evidence_bundle']['claims'][0]['status'],'supported')

    def test_invalid_plan_does_not_consume_a_code_attempt(self):
        _,answer,log,llm,box=self.solve('invalid')
        self.assertEqual(llm.stages,['probe','plan','code','verify'],log)
        self.assertEqual(log['code_attempts'],1)
        self.assertEqual(log['compute_plan']['status'],'unavailable')
        self.assertEqual(box.calls,1)
        self.assertEqual(answer['answer'],40)

    def test_fix_requires_a_second_evidence_review(self):
        _,answer,log,llm,_=self.solve('fix')
        self.assertEqual(llm.stages,['probe','plan','code','verify','code','verify'])
        self.assertEqual(answer['type'],'number')
        self.assertEqual(len(log['code_candidates']),1)

    def test_failed_tool_is_explicit_feedback_for_second_code_attempt(self):
        _,answer,log,llm,_=self.solve(duplicate=True)
        self.assertEqual(answer['type'],'abstain',log)
        self.assertEqual(llm.stages,['probe','plan','code','code'])
        executes=[e for e in log['events'] if e['stage']=='execute']
        self.assertEqual(executes[0]['tool_audit'][0]['status'],'failed')
        self.assertIn('Nonunique grain',executes[1]['error'])

    def test_plan_is_bounded_and_non_thinking(self):
        self.assertEqual(stage_max_tokens('plan','coder',True),1536)
        self.assertFalse(stage_thinks('plan',True))

    def test_truncated_plan_falls_back_and_deadline_stops_before_model_call(self):
        f=shop(); llm=Mock();llm.complete.return_value='{}'
        llm.last_call_info.return_value={'finish_reason':'length'}
        agent=Agent(llm,Profiler(f['tables'],f['meta']),Mock(),f['rulebook'],pd.DataFrame(),time_budget=0)
        result,log=agent.solve(f['question'])
        self.assertEqual(result['type'],'abstain');self.assertFalse(llm.complete.called)
        # Nonzero budget: probe and plan truncate, then code still has its full attempt budget.
        agent.time_budget=300
        llm.complete.side_effect=['{}','{}',"answer('number',1)",'{"verdict":"ok","issues":[],"confidence":0.9}']
        agent.sandbox.run.return_value={'answer':{'type':'number','answer':1},'error':None}
        _,log=agent.solve(f['question'])
        self.assertEqual(log['compute_plan']['status'],'unavailable')
        self.assertIn('truncated',log['compute_plan']['reason'])
        self.assertEqual(log['code_attempts'],1)


class OfflineVerifierTests(unittest.TestCase):
    def test_candidate_labels_use_execution_not_final_and_request_excludes_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);run=root/'run';(run/'logs').mkdir(parents=True)
            gold=root/'answers.jsonl';gold.write_text('{"id":"q","type":"number","answer":10}\n')
            payload={'code':"answer('number',99)",'execution':{'answer':{'type':'number','answer':99},'error':None}}
            log={'id':'q','question':{'business_id':'synthetic'},'context':'question context',
                 'final':{'type':'number','answer':10},'events':[{'stage':'verify','role':'verifier','payload':payload,
                    'response':'{"verdict":"fix","issues":[],"confidence":0.9}'},
                    {'stage':'execute','answer':{'type':'number','answer':10},'error':None}]}
            (run/'logs/q.json').write_text(json.dumps(log))
            rows=build([run],gold,'runtime instructions')
            self.assertFalse(rows[0]['correct']);self.assertTrue(rows[0]['repair_correct'])
            request=evaluation_request(rows[0])
            self.assertEqual(set(request),{'role','stage','system','prompt'})
            for key in ('correct','old_review','repair_answer','business_id'): self.assertNotIn(key,request)

    def test_new_predictions_do_not_reuse_historical_repair_success(self):
        rows=[{'id':'a','question_id':'q','correct':False,'old_review':{'verdict':'fix','issues':[],'confidence':0.9},
               'repair_answer':{'type':'number','answer':10},'repair_correct':True}]
        result=score(rows)
        self.assertEqual(result['policies']['historical_pipeline']['net_points'],1)
        newer=score(rows,[{'id':'a','verdict':'fix','issues':[],'confidence':0.9}])
        self.assertNotIn('historical_pipeline',newer['policies'])
        self.assertEqual(newer['policies']['ok_only']['abstain'],1)
        invalid=score(rows,[{'id':'a','verdict':'ok'}])
        self.assertEqual(invalid['confusion']['unreviewed:wrong'],1)
        with self.assertRaises(ValueError): score(rows,[])


if __name__=='__main__': unittest.main()

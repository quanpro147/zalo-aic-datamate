"""Acceptance tests for reusable manifest, typed plans and evidence-grounded review."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.profiler import Profiler
from datamate.compute_plan import (PLAN_VERSION, evidence_bundle, validate_claim_checks,
                                    validate_compute_plan)
from datamate.tool_specs import ToolContractError, registry_manifest
from datamate.verified_tools import VerifiedTools
from export_debug import parsed_verify_reviews


def frames():
    return {'events':pd.DataFrame({'event_id':['a','b'],'day':pd.to_datetime(['2026-01-01','2026-01-02']),
                                   'amount':[2,3]})}


def plan():
    return {'version':PLAN_VERSION,'objective':'Count events in period',
            'inputs':[{'alias':'events','table':'events','grain':['event_id']}],
            'filters':[{'input':'events','column':'day','op':'between',
                        'values':['2026-01-01','2026-01-31'],'basis':'question period'}],
            'joins':[],
            'steps':[{'id':'S1','op':'checked_tool','inputs':['events'],'output':'count',
                      'columns':['event_id','day'],'primitive':'count_events','claim':'Count each event once'}],
            'output':{'type':'number','source':'count'},'uncertainties':[]}


class ManifestTests(unittest.TestCase):
    def test_business_analysis_runs_once_and_is_reused(self):
        from datamate import data_context
        real=data_context.structural_context; calls=[]
        def counted(tables): calls.append(1); return real(tables)
        with patch.object(data_context,'structural_context',side_effect=counted):
            profiler=Profiler(frames(),{'readme':'One row is one event.'})
            first=profiler.context('count events')['business_manifest']
            second=profiler.context('another question')['business_manifest']
            profiler.structure_for('count events')
        self.assertEqual(len(calls),1)
        self.assertEqual(first['manifest_sha256'],second['manifest_sha256'])
        self.assertEqual(first['version'],'business-manifest/1')
        self.assertNotIn('question_id',str(first))


class ComputePlanTests(unittest.TestCase):
    def test_typed_dependencies_and_real_columns_are_enforced(self):
        valid=plan()
        self.assertIs(validate_compute_plan(valid,frames()),valid)
        broken=plan();broken['steps'][0]['inputs']=['future']
        with self.assertRaises(ToolContractError): validate_compute_plan(broken,frames())
        broken=plan();broken['filters'][0]['column']='invented'
        with self.assertRaises(ToolContractError): validate_compute_plan(broken,frames())

    def test_versioned_primitive_audit_and_claim_evidence(self):
        table=frames()['events'];tools=VerifiedTools('Every event is counted by event_id.')
        value=tools.count_events(table,event_key=['event_id'],date_col='day',
                                 start='2026-01-01',end='2026-01-31',
                                 rule='Every event is counted by event_id.')
        self.assertEqual(value,2)
        audit=tools.audit[0]
        self.assertEqual(audit['primitive_id'],'count_events@1.0.0')
        self.assertIn('distinct_event_count',audit['guarantees'])
        execution={'tool_audit':tools.audit,'independent_evidence':{'facts':[{'id':'E1'}]},'helper_trace':[]}
        bundle=evidence_bundle(plan(),execution)
        self.assertEqual(bundle['claims'][0]['status'],'supported')
        review={'verdict':'ok','issues':[],'confidence':.9,
                'claim_checks':[{'step_id':'S1','status':'supported','evidence_refs':['T1','E1'],'issue':None}]}
        self.assertIs(validate_claim_checks(review,plan(),execution,"answer('number',2)"),review)
        review['claim_checks'][0]['evidence_refs']=['T99']
        with self.assertRaises(ValueError): validate_claim_checks(review,plan(),execution,"answer('number',2)")

    def test_registry_is_one_versioned_source_of_truth(self):
        registry=registry_manifest()
        self.assertEqual(registry['registry_version'],'verified-primitives/1')
        self.assertEqual(set(registry['primitives']),{'select_period','distinct_count','safe_sum','group_sum',
                                                       'merge','debt','lot_balance','count_events'})
        for name,item in registry['primitives'].items():
            self.assertTrue(item['primitive_id'].startswith(name+'@'))
            self.assertTrue(item['guarantees'])

    def test_debug_parser_keeps_rejected_and_accepted_verifier_checks(self):
        logs=[{'events':[{'stage':'verify','response':'{"verdict":"fix","claim_checks":[{"status":"contradicted"}]}'},
                         {'stage':'verify','response':'{"verdict":"ok","claim_checks":[{"status":"supported"}]}'},
                         {'stage':'verify','response':'not-json'}]}]
        reviews=parsed_verify_reviews(logs)
        self.assertEqual([r['verdict'] for r in reviews],['fix','ok'])

    def test_small_primitives_compose_and_each_emit_versioned_evidence(self):
        table=frames()['events'];tools=VerifiedTools()
        selected=tools.select_period(table,date_col='day',start='2026-01-01',end='2026-01-31')
        self.assertEqual(tools.distinct_count(selected,key=['event_id']),2)
        self.assertEqual(tools.safe_sum(selected,column='amount'),5)
        grouped=tools.group_sum(selected,group_by=['event_id'],column='amount')
        self.assertEqual(grouped['_value'].sum(),5)
        self.assertEqual([a['tool'] for a in tools.audit],
                         ['select_period','distinct_count','safe_sum','group_sum'])
        self.assertTrue(all(a['primitive_version']=='1.0.0' for a in tools.audit))


if __name__=='__main__': unittest.main()

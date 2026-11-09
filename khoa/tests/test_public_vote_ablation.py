"""Policy ablations must preserve fast rows, independence and zero safeguards."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from public_vote_ablation import choose


def log(*answers):
    return {'path':'fast+code','code_vote':{'external_votes':[{'member':'intent','answer':{'type':'number','answer':999}}],
        'programs':[{'member':str(i),'route_family':family,'answer':None if value is None else {'type':'number','answer':value},
            'error_kind':'runtime' if value is None else None}
            for i,(family,value) in enumerate(zip(('decomposition','sql_plan','pandas_schema'),answers))]}}


def test_rescue_ignores_intent_and_requires_two_real_programs():
    row={'id':'q','type':'abstain'}
    assert choose('rescue_code2',row,log(10,10,20))=={'id':'q','type':'number','answer':10}
    assert choose('rescue_code2',row,log(999,None,None))==row


def test_rescue_preserves_all_existing_answers():
    row={'id':'q','type':'number','answer':999}
    assert choose('rescue_code2',row,log(10,10,20))==row


def test_zero_needs_all_three_programs_including_pair_experiments():
    row={'id':'q','type':'abstain'}
    assert choose('rescue_code2',row,log(0,0,20))==row
    assert choose('rescue_code2',row,log(0,0,0))=={'id':'q','type':'number','answer':0}
    assert choose('pair_sql_decomposition',row,log(0,0,0))==row


def test_pairs_select_exact_family_pair():
    row={'id':'q','type':'abstain'};record=log(10,10,20)
    assert choose('pair_sql_decomposition',row,record)['answer']==10
    assert choose('pair_sql_pandas',row,record)==row
    assert choose('pair_python',row,record)==row


def test_fast_direct_predictions_are_held_constant():
    row={'id':'q','type':'number','answer':999}
    for path in ('fast','extended_fast'):
        record=log(10,10,10);record['path']=path
        for policy in ('rescue_code2','pure_code2','pair_sql_decomposition','unanimous3'):
            assert choose(policy,row,record)==row


def test_pure_vote_can_remove_an_intent_supported_singleton():
    row={'id':'q','type':'number','answer':999}
    assert choose('pure_code2',row,log(999,10,20))=={'id':'q','type':'abstain'}


def test_duplicated_family_never_counts_twice():
    row={'id':'q','type':'abstain'};record=log(10,10,None)
    record['code_vote']['programs'][1]['route_family']='decomposition'
    assert choose('pure_code2',row,record)==row


def test_failed_slot_answer_is_not_counted():
    row={'id':'q','type':'abstain'};record=log(10,10,20)
    record['code_vote']['programs'][1]['error_kind']='runtime'
    assert choose('rescue_code2',row,record)==row

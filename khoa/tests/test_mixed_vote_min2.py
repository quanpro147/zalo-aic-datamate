from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from build_mixed_vote_min2 import mixed_choice


def record(programs,metrics):
    value=lambda x:{'type':'number','answer':x}
    return {'path':'fast+code','code_vote':{
        'programs':[{'member':f'code_{i}','route_family':family,'answer':value(x)}
                    for i,(family,x) in enumerate(zip(('decomposition','sql_plan','pandas_schema'),programs))],
        'external_votes':[{'member':name,'route_family':name,'answer':value(x)} for name,x in zip(('intent_rules','intent_llm'),metrics)]}}


def test_two_of_five_and_unique_winner():
    row,info=mixed_choice({'id':'q','type':'abstain'},record([10,20,30],[10,40]))
    assert row=={'id':'q','type':'number','answer':10}
    assert info['votes']==5


def test_tie_two_vs_two_is_not_arbitrarily_resolved():
    row,_=mixed_choice({'id':'q','type':'number','answer':10},record([10,20,30],[10,20]))
    assert row['type']=='abstain'


def test_three_code_votes_may_override_all_intents():
    row,_=mixed_choice({'id':'q','type':'abstain'},record([30,30,30],[10,20]))
    assert row['answer']==30


def test_literal_min2_accepts_two_zero_votes():
    row,_=mixed_choice({'id':'q','type':'abstain'},record([0,20,30],[0,40]))
    assert row['answer']==0


def test_fast_path_is_not_replaced():
    row={'id':'q','type':'number','answer':90};log=record([30,30,30],[10,20]);log['path']='fast'
    assert mixed_choice(row,log)[0]==row

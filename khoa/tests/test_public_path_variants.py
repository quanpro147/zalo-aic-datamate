from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from build_public_path_variants import path_variant


def test_path_partitions_include_fast_code_in_code_group():
    row={'id':'q','type':'number','answer':10}
    for path in ('fast','extended_fast','code','fast+code'):
        fast=path_variant('fast_direct_only',row,{'path':path})
        code=path_variant('code_paths_only',row,{'path':path})
        assert sum(x['type']!='abstain' for x in (fast,code))==1
        assert (fast==row)==(path in ('fast','extended_fast'))


def test_sql_fallback_preserves_existing_answers_even_when_sql_differs():
    row={'id':'q','type':'number','answer':10}
    log={'path':'code','code_vote':{'programs':[{'route_family':'sql_plan','answer':{'type':'number','answer':20}}]}}
    assert path_variant('abstain_sql_fallback',row,log)==row


def test_sql_fallback_accepts_singleton_zero_but_never_failed_sql():
    row={'id':'q','type':'abstain'}
    log={'path':'fast+code','code_vote':{'programs':[{'route_family':'pandas_schema','answer':{'type':'number','answer':5}},
        {'route_family':'sql_plan','answer':{'type':'number','answer':0}}]}}
    assert path_variant('abstain_sql_fallback',row,log)=={'id':'q','type':'number','answer':0}
    log['code_vote']['programs'][1]['error_kind']='runtime'
    assert path_variant('abstain_sql_fallback',row,log)==row


def test_sql_fallback_keeps_abstain_when_sql_is_invalid_or_abstain():
    row={'id':'q','type':'abstain'}
    for answer in (None,{'type':'abstain'},{'type':'number','answer':'invalid'}):
        log={'path':'code','code_vote':{'programs':[{'route_family':'sql_plan','answer':answer}]}}
        assert path_variant('abstain_sql_fallback',row,log)==row

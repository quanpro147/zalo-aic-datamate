"""The retry replaces infrastructure abstains only and never selects using gold."""
from pathlib import Path
import json
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from merge_sandbox_retry import combine,unique_rows


@pytest.fixture
def retry_run(tmp_path):
    split=ROOT/'codepath_sandbox_retry23'
    run=tmp_path/'retry';(run/'logs').mkdir(parents=True)
    questions=unique_rows(split/'questions.jsonl')
    rows=[]
    for qid,q in questions.items():
        rows.append({'id':qid,'type':'abstain','reason':'Synthetic test of merge only'})
        (run/'logs'/(qid+'.json')).write_text(json.dumps({'id':qid,'question':q,
            'path':'code','code_only':True,'code_vote':{'programs':[]}},ensure_ascii=False),encoding='utf-8')
    (run/'submission.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
    return run


def merge(retry_run,out):
    return combine(ROOT/'codepath_v1v2',ROOT/'codepath_sandbox_retry23',
        ROOT/'replay_baselines/codepath_v1v2_g4_20261107_031933_078932',retry_run,out)


def test_merge_retains_76_predictions_and_uses_all_23_retries(retry_run,tmp_path):
    out=tmp_path/'combined'
    report=merge(retry_run,out)
    assert report['kept']==76 and report['replaced']==23
    assert report['all_kept_predictions_unchanged']
    assert report['combined']['correct']==54
    assert report['combined']['wrong']==7
    assert report['combined']['abstain']==38
    new=unique_rows(retry_run/'submission.jsonl');combined=unique_rows(out/'submission.jsonl')
    assert all(combined[qid]==row for qid,row in new.items())
    assert len(list((out/'logs').glob('*.json')))==99
    assert report['by_source']['samples100']['n']==49
    assert report['by_source']['samples100_v2']['n']==50


def test_merge_rejects_incomplete_retry(retry_run,tmp_path):
    path=next((retry_run/'logs').glob('*.json'))
    log=json.loads(path.read_text(encoding='utf-8'));log.pop('code_vote')
    path.write_text(json.dumps(log,ensure_ascii=False),encoding='utf-8')
    with pytest.raises(ValueError,match='did not complete code path'):
        merge(retry_run,tmp_path/'combined')
    assert not (tmp_path/'combined').exists()


def test_merge_rejects_extra_prediction_ids(retry_run,tmp_path):
    with (retry_run/'submission.jsonl').open('a',encoding='utf-8') as handle:
        handle.write('{"id":"not_in_the_retry","type":"abstain"}\n')
    with pytest.raises(ValueError,match='Missing/extra IDs'):
        merge(retry_run,tmp_path/'combined')


def test_merge_does_not_overwrite_previous_result(retry_run,tmp_path):
    out=tmp_path/'combined';out.mkdir()
    with pytest.raises(FileExistsError):merge(retry_run,out)

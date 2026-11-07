"""Regression tests for the calibration workflow and flat-sales execution API."""
import json
from pathlib import Path
import sys
import tempfile
from unittest import mock

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import colab_public_workflow as workflow
from datamate.semantic import clean_sales_rows
from datamate.sandbox import _execute
from datamate.verified_tools import static_tool_errors


def flat_sales():
    return pd.DataFrame({
        'order_id':['A',None,'B',None,None],
        'order date':pd.to_datetime(['2025-06-14',None,'2025-06-15',None,None]),
        'status':['Đã giao',None,'Đã giao',None,None],
        'product name':['Tea','Coffee','Tea','Coffee','orphan'],
        'qty':[1,2,1,3,1], 'line amount':[30,60,30,90,30],
        '_file':['one']*5,'_sheet':['June']*4+['July'],
    })


def test_clean_flat_sales_restores_rows_without_crossing_sheets():
    original=flat_sales()
    cleaned=clean_sales_rows(original)
    assert pd.isna(original.loc[1,'order_id'])
    assert cleaned.loc[1,'order_id']=='A'
    assert cleaned.loc[1,'order date']==pd.Timestamp('2025-06-14')
    assert cleaned.loc[1,'status']=='Đã giao'
    assert pd.isna(cleaned.loc[4,'order_id'])
    assert pd.isna(cleaned.loc[4,'order date'])
    with pytest.raises(ValueError):
        clean_sales_rows(pd.DataFrame({'product name':['Tea'],'qty':[1]}))


def test_prepare_sales_is_available_to_generated_python_and_sql():
    code=("df=prepare_sales('sales')\n"
          "result=sql(\"SELECT COUNT(*) AS n FROM sales_clean WHERE \\\"order date\\\" = DATE '2025-06-14'\")\n"
          "answer('number',int(result.iloc[0,0]))")
    assert static_tool_errors(code,{'sales'})==[]
    conn=mock.Mock()
    _execute(conn,code,{'sales':flat_sales()},{'readme':''},pd.DataFrame(),'2025-06-19','rules')
    result=conn.send.call_args.args[0]
    assert result['error'] is None, result
    assert result['answer']=={'type':'number','answer':2}


@pytest.mark.parametrize('profile,workers',[('a10040',4),('g4',6)])
def test_workflow_passes_workers_to_smoke_and_inference_and_snapshot(profile,workers):
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary); split=root/'split'; split.mkdir()
        (split/'questions.jsonl').write_text('{"id":"q"}\n',encoding='utf-8')
        run=root/'run'; commands=[]
        def capture(command, path):
            commands.append(command)
            if path.name=='smoke.log':
                logs=run/'smoke'/'logs'; logs.mkdir(parents=True)
                (logs/'q.json').write_text(json.dumps({'path':'fast','fast_answer':{'type':'number','answer':1}}))
        args=['workflow','--split_dir',str(split),'--data_dir',str(root),'--run_dir',str(run),
              '--coder_model',str(root),'--verifier_model',str(root),'--expected_questions','1',
              '--profile',profile,'--workers',str(workers)]
        with mock.patch.object(sys,'argv',args), mock.patch.object(workflow,'run_logged',side_effect=capture), \
             mock.patch.object(workflow,'prepare',return_value={}), mock.patch.object(workflow,'stop',return_value={}):
            workflow.main()
        for command in commands[1:]:
            assert command[command.index('--model_max_inflight')+1]==str(workers)
        assert commands[-1][commands[-1].index('--concurrency')+1]==str(workers)
        snapshot=json.loads((run/'public_run_snapshot.json').read_text())
        assert snapshot['effective_workers']==workers
        assert snapshot['profile']==profile
        if profile=='g4':
            server=commands[0]
            assert server[server.index('--coder_kv_gib')+1]=='16.0'
            assert server[server.index('--verifier_kv_gib')+1]=='6.0'
            assert server[server.index('--coder_max_num_batched_tokens')+1]=='8192'


def test_smoke_accepts_direct_metric_contract_without_code_execution():
    assert workflow.valid_smoke([{'path':'extended_fast','fast_answer':{'type':'number','answer':0}}])
    assert not workflow.valid_smoke([{'path':'extended_fast','final':{'type':'abstain'}}])
    assert not workflow.valid_smoke([{'path':'code','events':[]}])

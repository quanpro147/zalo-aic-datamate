"""Exercise real chat inference on both servers, including concurrent prefills."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import time

from datamate.llm import LocalLLM, ModelServerError, json_response, code_response, THINKING_STAGES
from datamate.contracts import validate_review
from datamate.metrics import Intent
from datamate.probes import validate_plan
from datamate.compute_plan import PLAN_VERSION, validate_compute_plan
from datamate.sql_route import compile_request
import pandas as pd

CODER_STAGES=('intent','normalize','code','probe','plan')
VERIFIER_STAGES=('verify','intent_verify','select')


def warmup_servers(report_path, concurrency=8, prompt_chars=12000, timeout=180, llm=None, thinking=True,
                   coder_only=False, code_vote=False, chase_vote=False):
    llm=llm or LocalLLM(max_inflight=concurrency,thinking=thinking,verifier_enabled=not coder_only)
    started=time.monotonic(); calls=[]
    coder_stages=tuple(x for x in CODER_STAGES if not code_vote or x!='plan')
    verifier_stages=('intent_verify',) if code_vote else VERIFIER_STAGES
    if code_vote:
        coder_stages+=('sql',)
    if chase_vote:
        verifier_stages=('intent_verify','select')
    try:
        llm.check_ready()
        context=('Example sales row: order completed, quantity 2, amount 100000; use only this context.\n' *
                 (prompt_chars//85+2))[:prompt_chars]
        def request_once(index, attempt=1, request_timeout=timeout, previous_error=None):
            role='coder' if coder_only or index%2==0 else 'verifier'
            begin=time.monotonic(); stage=None; text=''; completed=False
            try:
                stages=verifier_stages if role=='verifier' else coder_stages
                stage=stages[(index if coder_only else index//2)%len(stages)]
                expected={'intent':Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'}).to_dict(),
                          'sql':{'query':'SELECT 1 AS value','type':'number','rounding':'none','reason':''},
                          'normalize':{'question':'Doanh thu tháng 1/2026 là bao nhiêu?'},
                          'chase_plan':{'steps':['inspect sales'],'checks':['check dates'],'example':''},
                          'probe':{'checks':[{'op':'date_bounds','table':'sales','columns':['order date'],'right_table':None,
                                              'right_columns':[],'value':None,'limit':1}]},
                          'plan':{'version':PLAN_VERSION,'objective':'Sum synthetic sales amount',
                                  'inputs':[{'alias':'sales','table':'sales','grain':['order id']}],
                                  'filters':[],'joins':[],
                                  'steps':[{'id':'S1','op':'aggregate','inputs':['sales'],'output':'total',
                                            'columns':['amount'],'primitive':None,'claim':'Sum amount once per order'}],
                                  'output':{'type':'number','source':'total'},'uncertainties':[]},
                          'verify':{'verdict':'ok','issues':[],'confidence':1},
                          'intent_verify':{'choice':'rules','issues':[],'rules_issues':[],'llm_issues':[]},'select':{'choice':'A','issues':[]}}.get(stage)
                instruction=("Return exactly one fenced Python block, with no prose. Copy these three lines exactly:\n"
                             "```python\nanswer('number', 1)\n```" if stage=='code'
                             else 'Return exactly this JSON for the schema smoke test: '+json.dumps(expected,ensure_ascii=False))
                if previous_error:
                    instruction+='\nThe previous response failed local validation: '+previous_error[:300]+'. Return a complete valid response.'
                text=llm.complete(role,'This is a synthetic service smoke test, not a dataset question.',context+f'\nRequest {index}. '+instruction,
                                  stage=stage,timeout=request_timeout)
                completed=True
                if not text.strip(): raise ValueError('Empty response to warmup chat')
                if role=='verifier': validate_review(stage,json_response(text))
                elif stage=='intent': Intent.from_dict(json_response(text))
                elif stage=='normalize':
                    if not json_response(text).get('question'): raise ValueError('Empty normalization')
                elif stage=='probe':
                    if not validate_plan(json_response(text))['checks']: raise ValueError('Probe warmup returned no checks')
                elif stage=='chase_plan':
                    if not json_response(text).get('steps'): raise ValueError('Empty chase plan')
                elif stage=='sql': compile_request(json_response(text))
                elif stage=='plan':
                    validate_compute_plan(json_response(text),{'sales':pd.DataFrame(columns=['order id','amount'])})
                elif 'answer(' not in code_response(text): raise ValueError('Code warmup returned no answer() call')
                return {'role':role,'stage':stage,'attempt':attempt,'seconds':round(time.monotonic()-begin,3),'response':text,
                        'llm_info':getattr(llm,'last_call_info',lambda:None)()}
            except Exception as exc:
                return {'role':role,'stage':stage,'attempt':attempt,'failure_kind':'response_validation' if completed else 'request',
                        'response':text,'llm_info':getattr(llm,'last_call_info',lambda:None)() if completed else None,'seconds':round(time.monotonic()-begin,3),'error':str(exc) + ('; schema backend rejected maxLength: remove maxLength from wire schema only, retain prompt/token/local limits' if 'maxlength' in str(exc).lower() else '')}
        def request(index):
            begin=time.monotonic(); attempts=[]
            # A syntactically bad generation is not a dead server. Retry only
            # local output validation, at most twice, within the original timeout.
            # HTTP/CUDA/schema-backend errors remain fatal without retry here.
            for attempt in range(1,4):
                remaining=timeout-(time.monotonic()-begin)
                if remaining<=0: break
                result=request_once(index,attempt,remaining,attempts[-1]['error'] if attempts else None)
                attempts.append(result)
                if 'error' not in result or result.get('failure_kind')!='response_validation': break
                if attempt<3:
                    print(f'[{index+1}/{count}] warmup {result["role"]}/{result["stage"]}: '
                          f'validation failed on attempt {attempt}/3; retrying',flush=True)
            result=dict(attempts[-1])
            result['attempts']=attempts
            result['seconds']=round(time.monotonic()-begin,3)
            return result
        # A full-size smoke covers every strict schema the run will send, including probe anyOf variants.
        count=max(2,concurrency)
        if coder_only: count=max(count,len(coder_stages))
        elif count>=6: count=max(count,2*max(len(coder_stages),len(verifier_stages)))
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            calls=[future.result() for future in as_completed([pool.submit(request,i) for i in range(count)])]
        failures=[call for call in calls if 'error' in call]
        if failures:
            details='; '.join(f"{c['role']}/{c['stage']}: {c['error'][:300]}" for c in failures)
            raise ModelServerError('Real chat warmup failed: '+details+'; inspect warmup.json and server logs')
        if thinking:
            # A missing reasoning parser lets the JSON grammar start at token one, silently disabling thinking.
            thinking_calls=[call for call in calls if call.get('stage') in THINKING_STAGES]
            silent=[call['stage'] for call in thinking_calls if not ((call.get('llm_info') or {}).get('reasoning') or '').strip()]
            if silent:
                raise ModelServerError('Thinking enabled but stages returned no reasoning: '+', '.join(silent)+'; check the server reasoning parser')
        llm.check_ready()
        status='passed'
    except Exception as exc:
        status='failed'; error=str(exc)
    report={'status':status,'seconds':round(time.monotonic()-started,3),'concurrency':concurrency,
            'prompt_chars':prompt_chars,'calls':calls}
    if status=='failed': report['error']=error
    Path(report_path).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if status=='failed': raise ModelServerError(error)
    return report

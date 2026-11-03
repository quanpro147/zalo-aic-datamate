"""Exercise real chat inference on both servers, including concurrent prefills."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import time

from datamate.llm import LocalLLM, ModelServerError, json_response
from datamate.contracts import validate_review
from datamate.metrics import Intent


def warmup_servers(report_path, concurrency=8, prompt_chars=12000, timeout=180, llm=None):
    llm=llm or LocalLLM(max_inflight=concurrency)
    started=time.monotonic(); calls=[]
    try:
        llm.check_ready()
        context=('Example sales row: order completed, quantity 2, amount 100000; use only this context.\n' *
                 (prompt_chars//85+2))[:prompt_chars]
        def request(index):
            role='coder' if index%2==0 else 'verifier'
            begin=time.monotonic()
            try:
                stage=('verify','intent_verify','select')[(index//2)%3] if role=='verifier' else 'intent'
                expected=Intent('revenue',{'start':'2026-01-01','end':'2026-01-31'}).to_dict() if role=='coder' else ({'verdict':'ok','issues':[],'confidence':1} if stage=='verify' else {'choice':'rules' if stage=='intent_verify' else 'A','issues':[]})
                instruction='Return exactly this JSON for the schema smoke test: '+json.dumps(expected)
                text=llm.complete(role,'This is a synthetic service smoke test, not a dataset question.',context+f'\nRequest {index}. '+instruction,
                                  stage=stage,timeout=timeout)
                if not text.strip(): raise ValueError('Empty response to warmup chat')
                if role=='verifier': validate_review(stage,json_response(text))
                else: Intent.from_dict(json_response(text))
                return {'role':role,'seconds':round(time.monotonic()-begin,3),'response':text,
                        'llm_info':getattr(llm,'last_call_info',lambda:None)()}
            except Exception as exc:
                return {'role':role,'seconds':round(time.monotonic()-begin,3),'error':str(exc) + ('; schema backend rejected maxLength: remove maxLength from wire schema only, retain prompt/token/local limits' if 'maxlength' in str(exc).lower() else '')}
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            calls=[future.result() for future in as_completed([pool.submit(request,i) for i in range(max(2,concurrency))])]
        if any('error' in call for call in calls): raise ModelServerError('Real chat warmup failed; inspect warmup.json and server logs')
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

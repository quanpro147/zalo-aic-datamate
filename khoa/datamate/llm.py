"""Local vLLM chat client and a deliberately non-scoring mock backend."""
import json
import re
import threading
import requests
from .contracts import SCHEMAS, contract_instruction


class ModelServerError(RuntimeError):
    """Shared inference service is unavailable; stop the batch, preserve progress."""


STAGE_TOKENS = {'verify':384,'select':256,'code':3072,'candidate_b':3072,'warmup':16,'intent':256,'intent_verify':256,'schema_map':1024}


def strip_thinking(text):
    return re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()


def json_response(text):
    text = strip_thinking(text)
    decoder = json.JSONDecoder()
    for m in re.finditer(r'\{', text):
        try:
            obj, _ = decoder.raw_decode(text[m.start():])
            if isinstance(obj, dict): return obj
        except ValueError: pass
    raise ValueError('Model did not return a JSON object')


def code_response(text):
    text = strip_thinking(text)
    m = re.search(r'```(?:python)?\s*\n(.*?)```', text, re.S)
    if m: return m[1].strip()
    # A token-limited response can have a valid Python body but no closing fence.
    text=re.sub(r'^```(?:python|py)?[ \t]*\r?\n','',text).strip()
    text=re.sub(r'\n```\s*$','',text).strip()
    try:
        obj=json.loads(text)
        if isinstance(obj,dict) and obj.get('type')=='unanswerable':
            reason=obj.get('reason')
            if not reason and isinstance(obj.get('answer'),dict): reason=obj['answer'].get('reason')
            if isinstance(reason,str) and reason: return 'unanswerable('+repr(reason)+')'
    except (ValueError,AttributeError): pass
    return text


class LocalLLM:
    def __init__(self, coder_url='http://127.0.0.1:8000/v1', verifier_url='http://127.0.0.1:8001/v1', thinking=False, max_inflight=8):
        self.urls = {'coder': coder_url.rstrip('/'), 'verifier': verifier_url.rstrip('/')}
        self.thinking = thinking
        self.failed = threading.Event()
        self.failure_reason = None
        self._local = threading.local()
        self._slots = threading.BoundedSemaphore(max_inflight)
        self._failure_lock = threading.Lock()

    def session(self):
        if not hasattr(self._local,'session'):
            self._local.session=requests.Session()
            self._local.session.trust_env=False
        return self._local.session

    def server_error(self, role, exc):
        with self._failure_lock:
            if self.failure_reason is None: self.failure_reason=f'{role} server unavailable: {exc}'
            self.failed.set()
        return ModelServerError(self.failure_reason)

    def check_ready(self, timeout=10):
        for role,url in self.urls.items():
            try:
                health=self.session().get(url.removesuffix('/v1')+'/health',timeout=timeout)
                health.raise_for_status()
                models=self.session().get(url+'/models',timeout=timeout)
                models.raise_for_status()
                if role not in {row['id'] for row in models.json()['data']}:
                    raise ValueError(f'Endpoint {url} is not serving model name {role}')
            except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
                raise self.server_error(role,exc) from exc
        return True

    def last_call_info(self):
        return getattr(self._local,'call_info',None)

    def complete(self, role, system, prompt, stage='', timeout=120):
        import time
        if self.failed.is_set(): raise ModelServerError(self.failure_reason)
        started=time.monotonic()
        if not self._slots.acquire(timeout=max(.1,timeout)): raise requests.Timeout('Model request queue timeout')
        try:
            if self.failed.is_set(): raise ModelServerError(self.failure_reason)
            left=timeout-(time.monotonic()-started)
            if left<=0: raise requests.Timeout('Model request queue exhausted time budget')
            payload={
                'model': role, 'messages': [{'role': 'system', 'content': system+'\n'+contract_instruction(stage)}, {'role': 'user', 'content': prompt}],
                'temperature': 0, 'seed': 0, 'max_tokens': STAGE_TOKENS.get(stage,4096 if role=='coder' else 1400),
                'chat_template_kwargs': {'enable_thinking': self.thinking}}
            if stage in SCHEMAS:
                payload['response_format']={'type':'json_schema','json_schema':{'name':stage,'strict':True,'schema':SCHEMAS[stage]}}
            response = self.session().post(self.urls[role] + '/chat/completions', json=payload, timeout=max(0.1,left))
            if response.status_code>=500 or response.status_code in (401,403,404):
                raise self.server_error(role,f'HTTP {response.status_code}: {response.text[:2000]}')
            if response.status_code>=400:
                raise requests.HTTPError(f'HTTP {response.status_code}: {response.text[:2000]}',response=response)
            result=response.json(); choice=result['choices'][0]
            self._local.call_info={'usage':result.get('usage'), 'finish_reason':choice.get('finish_reason')}
            return strip_thinking(choice['message']['content'] or '')
        except requests.ConnectionError as exc:
            raise self.server_error(role,exc) from exc
        finally:
            self._slots.release()


class MockLLM:
    """Exercise routing/execution without claiming model accuracy or using train answers."""
    def complete(self, role, system, prompt, stage='', timeout=120):
        if stage=='intent':
            from .intent_rules import parse_intent_rules
            try:
                data=json.loads(prompt.rsplit('\n',1)[-1])
                intent=parse_intent_rules(data['question'],data['as_of_date'])
                return json.dumps(intent.to_dict() if intent else {})
            except (ValueError,KeyError): return '{}'
        if stage=='intent_verify':return '{"choice":"rules","issues":[]}'
        if stage == 'verify': return '{"verdict":"ok","issues":[],"confidence":0.99}'
        if stage == 'select': return '{"choice":"none","issues":["mock backend"]}'
        if stage in ('code', 'candidate_b'):
            return "print('MOCK: no inference performed')\nanswer('number', 0)"
        return 'MOCK: inspect schema, resolve time, apply runtime rulebook, compute and validate type.'

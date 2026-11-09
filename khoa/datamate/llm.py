"""Local vLLM chat client and a deliberately non-scoring mock backend."""
import ast
import json
import os
import re
import threading
import requests
from .contracts import SCHEMAS, contract_instruction


class ModelServerError(RuntimeError):
    """Shared inference service is unavailable; stop the batch, preserve progress."""


STAGE_TOKENS = {'sql':2048,'verify':896,'select':256,'chase_plan':512,'code':3072,'candidate_b':3072,'warmup':16,'intent':512,'intent_verify':512,
                'schema_map':1024,'normalize':192,'probe':512,'plan':1536,'bind':3072}
# Reasoning only where it pays: 9B writing code and the 4B verifying it. Language/intent/selection
# stages stay non-thinking and greedy so they remain fast and deterministic.
THINKING_STAGES = {'sql','code','candidate_b','verify','bind'}
# Reasoning tokens count toward max_tokens; this allowance is added only for thinking stages.
THINKING_TOKENS = {'sql':2048,'code':4096,'candidate_b':4096,'verify':2048,'bind':4096}
# Qwen3.5 model card: greedy decoding in thinking mode risks endless repetition; use the
# "precise coding" thinking preset with a fixed per-request seed for reproducibility.
THINKING_SAMPLING = {'temperature':0.6,'top_p':0.95,'top_k':20,'min_p':0.0,'presence_penalty':0.0}
CONTEXT_ERROR = re.compile(r'maximum context length is (\d+).*?(\d+) in the messages', re.S)


def stage_thinks(stage, thinking):
    return thinking and stage in THINKING_STAGES


def stage_max_tokens(stage, role, thinking):
    base = STAGE_TOKENS.get(stage, 4096 if role == 'coder' else 1400)
    return base + (THINKING_TOKENS.get(stage, 0) if stage_thinks(stage, thinking) else 0)


def strip_thinking(text):
    # Without a server reasoning parser the template's opening <think> may sit in the prompt,
    # leaving only a closing tag; an unclosed block means the answer was never reached.
    if '</think>' in text:
        text = text.rsplit('</think>', 1)[1]
    return re.sub(r'<think>.*', '', text, flags=re.S).strip()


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
    def executable(candidate):
        tree=ast.parse(candidate)
        # A program may be truncated before its final answer call, but a real attempt still has
        # executable calls (pandas/sql/tools/print). Reject prose-like bare names/expressions.
        return any(isinstance(node,ast.Call) for node in ast.walk(tree))
    text = strip_thinking(text)
    try:
        obj=json.loads(text)
        if isinstance(obj,dict) and obj.get('type')=='unanswerable':
            reason=obj.get('reason')
            if not reason and isinstance(obj.get('answer'),dict): reason=obj['answer'].get('reason')
            if isinstance(reason,str) and reason: return 'unanswerable('+repr(reason)+')'
    except (ValueError,AttributeError): pass
    # Models sometimes emit several examples before the final program. Only the last complete
    # fenced block is the requested answer; never execute surrounding prose.
    blocks=re.findall(r'```(?:python|py)?[ \t]*\r?\n(.*?)```',text,re.S|re.I)
    if blocks:
        candidate=blocks[-1].strip()
        try: has_answer=executable(candidate)
        except SyntaxError as exc: raise ValueError(f'Last fenced Python block is invalid: {exc.msg}') from exc
        if not candidate: raise ValueError('Last fenced Python block is empty')
        if not has_answer: raise ValueError('Last fenced Python block has no executable call')
        return candidate
    # For a response cut before its closing fence, or plain code preceded by explanation, take
    # the longest suffix consisting of whole lines that parses as Python. This deliberately does
    # not guess by deleting arbitrary tokens inside a malformed program.
    text=re.sub(r'^```(?:python|py)?[ \t]*\r?\n','',text.strip(),flags=re.I)
    text=re.sub(r'\n```\s*$','',text).strip()
    lines=text.splitlines()
    for start in range(len(lines)):
        candidate='\n'.join(lines[start:]).strip()
        if not candidate: continue
        try: has_answer=executable(candidate)
        except SyntaxError: continue
        if has_answer: return candidate
    raise ValueError('Model response contains no executable Python suffix')


class RequestGate:
    """Keep one slot available for short interpretation requests, with short-call priority."""
    def __init__(self, capacity, reserve=1):
        if capacity<1: raise ValueError('max_inflight must be positive')
        self.capacity=capacity
        self.reserve=min(reserve,capacity-1)
        self.active=self.long_active=self.waiting_short=self.waiting_long=self.short_streak=0
        self.condition=threading.Condition()

    def acquire(self, short, timeout):
        import time
        deadline=time.monotonic()+max(0,timeout)
        with self.condition:
            if short: self.waiting_short+=1
            else: self.waiting_long+=1
            try:
                while (self.active>=self.capacity or
                       (not short and (self.long_active>=self.capacity-self.reserve or
                                       (self.waiting_short and self.short_streak<4))) or
                       (short and self.waiting_long and self.short_streak>=4 and
                        self.long_active<self.capacity-self.reserve)):
                    left=deadline-time.monotonic()
                    if left<=0: return False
                    self.condition.wait(left)
                self.active+=1
                if short: self.short_streak+=1
                else:
                    self.long_active+=1
                    self.short_streak=0
                return True
            finally:
                if short:
                    self.waiting_short-=1
                else: self.waiting_long-=1
                self.condition.notify_all()

    def release(self, short):
        with self.condition:
            self.active-=1
            if not short: self.long_active-=1
            self.condition.notify_all()


class LocalLLM:
    def __init__(self, coder_url='http://127.0.0.1:8000/v1', verifier_url='http://127.0.0.1:8001/v1', thinking=True, max_inflight=8,
                 verifier_enabled=True):
        self.urls = {'coder': coder_url.rstrip('/')}
        if verifier_enabled:
            self.urls['verifier'] = verifier_url.rstrip('/')
        self.thinking = thinking
        self.failed = threading.Event()
        self.failure_reason = None
        self._local = threading.local()
        self._slots = RequestGate(max_inflight)
        self._failure_lock = threading.Lock()

    def session(self):
        if not hasattr(self._local,'session'):
            self._local.session=requests.Session()
            self._local.session.trust_env=False
            # Remote servers (e.g. reached through an SSH tunnel) may require a per-session bearer key.
            if os.environ.get('LLM_API_KEY'):
                self._local.session.headers['Authorization']='Bearer '+os.environ['LLM_API_KEY']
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

    def last_call_infos(self):
        return getattr(self._local,'call_infos',None)

    def complete(self, role, system, prompt, stage='', timeout=120, thinking=None, reasoning_budget=None):
        return self._complete(role,system,prompt,stage,timeout,thinking,reasoning_budget,n=1,
                              temperature=None,top_p=None,seed=0)[0]

    def complete_n(self, role, system, prompt, n, stage='', timeout=120, thinking=None, reasoning_budget=None,
                   temperature=.7, top_p=.95, seed=0):
        """Return ``n`` independent OpenAI-compatible choices from one shared-prefix request.

        The caller owns strategy diversity; this method only supplies sampling diversity and
        records per-choice metadata.  ``complete`` stays byte-for-byte compatible with the
        previous greedy single-choice request.
        """
        if isinstance(n,bool) or not isinstance(n,int) or not 1<=n<=8:
            raise ValueError('n must be an integer in 1..8')
        if not 0<temperature<=2 or not 0<top_p<=1:
            raise ValueError('temperature must be in (0,2] and top_p in (0,1]')
        return self._complete(role,system,prompt,stage,timeout,thinking,reasoning_budget,n=n,
                              temperature=temperature,top_p=top_p,seed=seed)

    def _complete(self, role, system, prompt, stage, timeout, thinking, reasoning_budget, n,
                  temperature, top_p, seed):
        import time
        if role not in self.urls:
            raise ValueError(f'{role} model is disabled')
        if self.failed.is_set(): raise ModelServerError(self.failure_reason)
        started=time.monotonic()
        short=role=='verifier' or stage in ('normalize','intent','intent_verify','probe')
        gate=self._slots
        self._local.call_info=None
        self._local.call_infos=None
        if not gate.acquire(short,timeout=max(.1,timeout)):
            self._local.call_info={'queue_seconds':round(time.monotonic()-started,3),
                                   'service_seconds':0.0,'stage':stage,'failure':'queue_timeout'}
            raise requests.Timeout('Model request queue timeout')
        queue_seconds=time.monotonic()-started
        service_start=time.monotonic()
        try:
            if self.failed.is_set(): raise ModelServerError(self.failure_reason)
            left=timeout-(time.monotonic()-started)
            if left<=0: raise requests.Timeout('Model request queue exhausted time budget')
            enabled=self.thinking if thinking is None else self.thinking and thinking
            thinks=stage_thinks(stage,enabled)
            budget=THINKING_TOKENS.get(stage,0) if reasoning_budget is None else max(0,min(int(reasoning_budget),THINKING_TOKENS.get(stage,0)))
            payload={
                'model': role, 'messages': [{'role': 'system', 'content': system+'\n'+contract_instruction(stage)}, {'role': 'user', 'content': prompt}],
                'temperature': 0 if temperature is None else temperature, 'seed': seed,
                'max_tokens': STAGE_TOKENS.get(stage,4096 if role=='coder' else 1400)+(budget if thinks else 0),
                'chat_template_kwargs': {'enable_thinking': thinks}}
            if n>1: payload['n']=n
            if thinks:
                payload.update(THINKING_SAMPLING)
                # Reserve the base allowance for the final answer. A larger max_tokens alone
                # does not stop reasoning from consuming the entire response.
                payload['thinking_token_budget']=budget
            if temperature is not None:
                payload['temperature']=temperature
                payload['top_p']=top_p
            if stage in SCHEMAS:
                payload['response_format']={'type':'json_schema','json_schema':{'name':stage,'strict':True,'schema':SCHEMAS[stage]}}
            aliases={}
            if os.environ.get('LLM_REDACT_IDENTIFIERS')=='1':
                from .transport_privacy import mask_payload
                payload,aliases=mask_payload(payload)
            response = self.session().post(self.urls[role] + '/chat/completions', json=payload, timeout=max(0.1,left))
            clamped=None
            if response.status_code==400 and (match:=CONTEXT_ERROR.search(response.text)):
                # Long prompt + reasoning allowance exceeds max_model_len: shrink output budget once.
                clamped=int(match[1])-int(match[2])-16
                if clamped<STAGE_TOKENS.get(stage,256)//2:
                    raise requests.HTTPError(f'HTTP 400: prompt leaves {clamped} output tokens: {response.text[:500]}',response=response)
                payload['max_tokens']=clamped
                if thinks:
                    payload['thinking_token_budget']=min(budget,max(0,clamped-STAGE_TOKENS[stage]))
                left=timeout-(time.monotonic()-started)
                if left<=0: raise requests.Timeout('Model request exhausted time budget')
                response = self.session().post(self.urls[role] + '/chat/completions', json=payload, timeout=max(0.1,left))
            if response.status_code>=500 or response.status_code in (401,403,404):
                raise self.server_error(role,f'HTTP {response.status_code}: {response.text[:2000]}')
            if response.status_code>=400:
                raise requests.HTTPError(f'HTTP {response.status_code}: {response.text[:2000]}',response=response)
            result=response.json(); choices=result['choices']
            if len(choices)!=n:
                raise ValueError(f'Model returned {len(choices)} choices, expected {n}')
            texts=[]; infos=[]
            for choice in choices:
                message=choice['message']
                # vLLM's reasoning parser returns thinking separately ('reasoning' or older reasoning_content).
                reasoning=message.get('reasoning') or message.get('reasoning_content') or ''
                content=message.get('content') or ''
                if aliases:
                    from .transport_privacy import restore_text
                    reasoning=restore_text(reasoning,aliases)
                    content=restore_text(content,aliases)
                texts.append(strip_thinking(content))
                infos.append({'usage':result.get('usage'), 'finish_reason':choice.get('finish_reason'),
                              'queue_seconds':round(queue_seconds,3),
                              'service_seconds':round(time.monotonic()-service_start,3),
                              'thinking':thinks, 'reasoning':reasoning, 'max_tokens':payload['max_tokens'],
                              'clamped_max_tokens':clamped,'thinking_token_budget':payload.get('thinking_token_budget'),
                              'seed':seed,'temperature':payload['temperature'],'top_p':payload.get('top_p'),
                              'choice_index':choice.get('index')})
            self._local.call_infos=infos
            self._local.call_info=infos[0]
            return texts
        except requests.ConnectionError as exc:
            raise self.server_error(role,exc) from exc
        except Exception:
            self._local.call_info={'queue_seconds':round(queue_seconds,3),
                                   'service_seconds':round(time.monotonic()-service_start,3),
                                   'stage':stage,'failure':'request_error'}
            raise
        finally:
            gate.release(short)


class MockLLM:
    """Exercise routing/execution without claiming model accuracy or using train answers."""
    def complete(self, role, system, prompt, stage='', timeout=120):
        if stage=='bind':
            from .debt_binding import decline
            return json.dumps(decline('mock backend: no semantic binding'))
        if stage=='plan': return '{}'
        if stage=='probe': return '{"checks":[]}'
        if stage=='intent':
            from .intent_rules import parse_intent_rules
            try:
                data=json.loads(prompt.rsplit('\n',1)[-1])
                intent=parse_intent_rules(data['question'],data['as_of_date'])
                return json.dumps(intent.to_dict() if intent else {})
            except (ValueError,KeyError): return '{}'
        if stage=='normalize':
            # Identity rewrite: the mock never claims language understanding.
            try: return json.dumps({'question':json.loads(prompt.rsplit('\n',1)[-1])['question']},ensure_ascii=False)
            except (ValueError,KeyError): return '{}'
        if stage=='intent_verify':return '{"choice":"rules","issues":[],"rules_issues":[],"llm_issues":[]}'
        if stage == 'verify': return '{"verdict":"ok","issues":[],"confidence":0.99}'
        if stage == 'select': return '{"choice":"none","issues":["mock backend"]}'
        if stage in ('code', 'candidate_b'):
            return "print('MOCK: no inference performed')\nanswer('number', 0)"
        return 'MOCK: inspect schema, resolve time, apply runtime rulebook, compute and validate type.'

    def complete_n(self, role, system, prompt, n, stage='', timeout=120, **options):
        return [self.complete(role,system,prompt,stage,timeout) for _ in range(n)]

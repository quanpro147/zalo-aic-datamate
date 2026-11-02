"""Local vLLM chat client and a deliberately non-scoring mock backend."""
import json
import re
import requests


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
    return m[1].strip() if m else text


class LocalLLM:
    def __init__(self, coder_url='http://127.0.0.1:8000/v1', verifier_url='http://127.0.0.1:8001/v1', thinking=False):
        self.urls = {'coder': coder_url.rstrip('/'), 'verifier': verifier_url.rstrip('/')}
        self.thinking = thinking

    def complete(self, role, system, prompt, stage='', timeout=120):
        response = requests.post(self.urls[role] + '/chat/completions', json={
            'model': role, 'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}],
            'temperature': 0, 'seed': 0, 'max_tokens': 4096 if role == 'coder' else 1400,
            'chat_template_kwargs': {'enable_thinking': self.thinking}}, timeout=max(0.1, timeout))
        response.raise_for_status()
        return strip_thinking(response.json()['choices'][0]['message']['content'])


class MockLLM:
    """Exercise routing/execution without claiming model accuracy or using train answers."""
    def complete(self, role, system, prompt, stage='', timeout=120):
        if stage == 'plan_verify': return '{"ok":true,"issues":[]}'
        if stage == 'verify': return '{"verdict":"ok","issues":[],"confidence":0.99}'
        if stage == 'select': return '{"choice":"none","issues":["mock backend"]}'
        if stage in ('code', 'candidate_b'):
            return "print('MOCK: no inference performed')\nanswer('number', 0)"
        return 'MOCK: inspect schema, resolve time, apply runtime rulebook, compute and validate type.'

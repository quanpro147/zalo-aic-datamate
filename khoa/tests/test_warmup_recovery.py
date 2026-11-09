"""A bad warmup completion may recover; unavailable servers must still fail."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.llm import ModelServerError
from warmup_servers import warmup_servers


class SyntheticLLM:
    def __init__(self, code_failures=1, unavailable=False):
        self.code_failures = code_failures
        self.code_calls = 0
        self.unavailable = unavailable

    def check_ready(self):
        return True

    def complete(self, role, system, prompt, stage='', timeout=180):
        if self.unavailable:
            raise ModelServerError('CUDA OOM')
        if stage == 'code':
            self.code_calls += 1
            if self.code_calls <= self.code_failures:
                return "```python\nanswer('number, 1)\n```"
            return "```python\nanswer('number', 1)\n```"
        marker = 'Return exactly this JSON for the schema smoke test: '
        return json.dumps(json.JSONDecoder().raw_decode(prompt.split(marker, 1)[1])[0])

    def last_call_info(self):
        return {'reasoning': 'Synthetic service check', 'finish_reason': 'stop'}


def test_malformed_python_retries_only_failed_stage(tmp_path):
    llm = SyntheticLLM(code_failures=1)
    report = warmup_servers(tmp_path / 'warmup.json', concurrency=5, prompt_chars=100,
                            llm=llm, coder_only=True, code_vote=True, chase_vote=True)
    assert report['status'] == 'passed'
    assert llm.code_calls == 2
    code = next(call for call in report['calls'] if call['stage'] == 'code')
    assert code['attempt'] == 2
    assert len(code['attempts']) == 2
    assert code['attempts'][0]['failure_kind'] == 'response_validation'
    assert 'unterminated string' in code['attempts'][0]['error']
    assert all(len(call['attempts']) == 1 for call in report['calls'] if call['stage'] != 'code')


def test_persistent_invalid_python_fails_after_three_attempts(tmp_path):
    llm = SyntheticLLM(code_failures=100)
    path = tmp_path / 'warmup.json'
    with pytest.raises(ModelServerError, match='coder/code'):
        warmup_servers(path, concurrency=5, prompt_chars=100, llm=llm,
                       coder_only=True, code_vote=True)
    report = json.loads(path.read_text(encoding='utf-8'))
    assert report['status'] == 'failed'
    assert llm.code_calls == 3


def test_request_failure_is_not_treated_as_bad_generation(tmp_path):
    llm = SyntheticLLM(unavailable=True)
    path = tmp_path / 'warmup.json'
    with pytest.raises(ModelServerError, match='CUDA OOM'):
        warmup_servers(path, concurrency=5, prompt_chars=100, llm=llm,
                       coder_only=True, code_vote=True)
    report = json.loads(path.read_text(encoding='utf-8'))
    assert all(len(call['attempts']) == 1 for call in report['calls'])
    assert all(call['failure_kind'] == 'request' for call in report['calls'])

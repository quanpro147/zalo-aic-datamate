"""Planner -> plan review -> bounded execution/repair -> review -> conditional CHASE."""
import json
import math
import time

from .llm import code_response, json_response, MockLLM, ModelServerError
from .prompts import TASKS, context_prompt, system_prompt
from .sop import classify, parse_time_expr
from .examples import examples_for
from .contracts import validate_review


def suspicious(result):
    value = (result or {}).get('answer')
    return value == 0 or value == [] or (isinstance(value, float) and not math.isfinite(value))


def salvage_review(stage, text):
    """Review bị cắt ở max_tokens: schema strict sinh trường quyết định trước, nên vẫn đọc được.

    Chỉ cứu các quyết định an toàn (fix / ok=false / choice); không bao giờ cứu verdict ok vì thiếu confidence.
    """
    import re
    issue = ['(review truncated) ' + text[-300:]]
    if stage == 'verify' and re.search(r'"verdict"\s*:\s*"fix"', text):
        return {'verdict': 'fix', 'issues': issue, 'confidence': 0.0}
    if stage == 'plan_verify':
        m = re.search(r'"ok"\s*:\s*(true|false)', text)
        if m: return {'ok': m[1] == 'true', 'issues': issue}
    if stage == 'select':
        m = re.search(r'"choice"\s*:\s*"(A|B|none)"', text)
        if m: return {'choice': m[1], 'issues': issue}
    return None


class Agent:
    def __init__(self, llm, profiler, sandbox, rulebook, calendar, max_retries=5, time_budget=180):
        self.llm, self.profiler, self.sandbox = llm, profiler, sandbox
        self.system = system_prompt(rulebook)
        self.calendar, self.max_attempts, self.time_budget = calendar, 1+max_retries, time_budget

    def solve(self, question):
        start = time.monotonic()
        log = {'question': question, 'events': [], 'backend': type(self.llm).__name__}
        final = {'type': 'abstain'}
        try:
            cls = classify(question['question'])
            log['classification'] = cls
            context = context_prompt(question, self.profiler.context(question['question']), cls,
                                     parse_time_expr(question['question'], question['as_of_date'], self.calendar))
            context += '\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'+json.dumps(examples_for(cls['tags']),ensure_ascii=False)
            log['context'] = context
            def call(stage, payload, role='coder'):
                left = self.time_budget - (time.monotonic()-start)
                if left <= 0: raise TimeoutError('Question time budget exhausted')
                event={'stage':stage,'role':role,'payload':payload}
                log['events'].append(event)
                call_start=time.monotonic()
                try:
                    text = self.llm.complete(role, self.system, context+'\n'+TASKS[stage]+'\n'+json.dumps(payload, ensure_ascii=False), stage=stage, timeout=left)
                    event['response']=text
                    event['llm_info']=getattr(self.llm,'last_call_info',lambda:None)()
                except Exception as exc:
                    event['error']=f'{type(exc).__name__}: {exc}'
                    raise
                finally:
                    event['seconds']=round(time.monotonic()-call_start,3)
                return text
            def review_call(stage,payload):
                for attempt in range(2):
                    text=call(stage,payload,'verifier')
                    try: return validate_review(stage,json_response(text))
                    except ValueError as exc:
                        rescued=salvage_review(stage,text)
                        if rescued is not None:
                            log['events'].append({'stage':stage+'_salvaged','review':rescued})
                            return rescued
                        if attempt: raise
                        payload={**payload,'format_error':str(exc),'previous_response':text,
                                 'repair_instruction':'Return ONLY the requested review schema. No final answer object.'}
            plan = call('plan', {})
            review = review_call('plan_verify', {'plan': plan})
            if review.get('ok') is not True:
                plan = call('plan', {'previous_plan': plan, 'corrections': review})
                review = review_call('plan_verify', {'plan': plan})
            # Plan vẫn bị bác: không abstain ngay (4B từng bác nhầm, hoặc đúng ra là unanswerable);
            # đưa issues sang coder như góp ý, kết quả vẫn phải qua result-verifier.
            feedback = {} if review.get('ok') is True else {'plan_review_issues': review.get('issues', [])}
            candidates, used = [], 0
            # Reserve an independent candidate slot on hard questions.
            cap_a = self.max_attempts - (1 if cls['difficulty']=='hard' else 0)
            while used < cap_a:
                code = code_response(call('code', {'plan': plan, 'feedback': feedback}))
                used += 1
                remaining = self.time_budget - (time.monotonic()-start)
                if remaining <= 0: raise TimeoutError('Question time budget exhausted')
                execution = self.sandbox.run(code, question['as_of_date'], timeout=min(20, remaining))
                log['events'].append({'stage': 'execute', 'attempt': used, 'code': code, **execution})
                if execution.get('error') or not execution.get('answer'):
                    if not execution.get('error'):
                        execution = {**execution, 'error': 'Code finished without calling answer(type, value) or '
                                     'unanswerable(reason). Output Python only, never a JSON answer object.'}
                    feedback = {'code': code, 'execution': execution}; continue
                verdict = review_call('verify', {'plan': plan, 'code': code, 'execution': execution})
                candidate = {'code': code, 'execution': execution, 'review': verdict}
                if verdict.get('verdict') == 'fix':
                    feedback = candidate; continue
                if verdict.get('verdict') != 'ok': raise ValueError('Invalid verifier verdict')
                candidates.append(candidate)
                break
            need_b = cls['difficulty']=='hard' or not candidates or suspicious(candidates[0]['execution']['answer'])
            if need_b and used < self.max_attempts:
                code = code_response(call('candidate_b', {'plan': plan, 'candidate_A': candidates[:1], 'feedback': feedback}))
                used += 1
                remaining = self.time_budget-(time.monotonic()-start)
                if remaining <= 0: raise TimeoutError('Question time budget exhausted')
                execution = self.sandbox.run(code, question['as_of_date'], timeout=min(20, remaining))
                log['events'].append({'stage': 'execute_B', 'attempt': used, 'code': code, **execution})
                if execution.get('answer') and not execution.get('error'):
                    verdict = review_call('verify', {'plan': plan, 'code': code, 'execution': execution})
                    if verdict.get('verdict') == 'ok': candidates.append({'code': code, 'execution': execution, 'review': verdict})
                if candidates:
                    # Always compare evidence when CHASE is triggered, even when values agree.
                    decision = review_call('select', {'A': candidates[0], 'B': candidates[1] if len(candidates)>1 else None})
                    choice = {'A': 0, 'B': 1}.get(decision.get('choice'), -1)
                    if 0 <= choice < len(candidates) and float(candidates[choice]['review'].get('confidence', 0)) > .5:
                        final = candidates[choice]['execution']['answer']
            elif candidates and not need_b and float(candidates[0]['review'].get('confidence', 0)) > .5:
                final = candidates[0]['execution']['answer']
            if isinstance(self.llm, MockLLM):
                final = {'type': 'abstain', 'reason': 'mock backend: no model inference'}
        except ModelServerError as exc:
            log['error']=str(exc)
            log['infrastructure_error']=True
        except Exception as exc:
            log['error'] = f'{type(exc).__name__}: {exc}'
        log.update(final=final, seconds=round(time.monotonic()-start, 3))
        return final, log

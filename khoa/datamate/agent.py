"""Planner -> plan review -> bounded execution/repair -> review -> conditional CHASE."""
import json
import math
import time

from .llm import code_response, json_response, MockLLM
from .prompts import TASKS, context_prompt, system_prompt
from .sop import classify, parse_time_expr
from .examples import examples_for


def suspicious(result):
    value = (result or {}).get('answer')
    return value == 0 or value == [] or (isinstance(value, float) and not math.isfinite(value))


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
            def call(stage, payload, role='coder'):
                left = self.time_budget - (time.monotonic()-start)
                if left <= 0: raise TimeoutError('Question time budget exhausted')
                text = self.llm.complete(role, self.system, context+'\n'+TASKS[stage]+'\n'+json.dumps(payload, ensure_ascii=False), stage=stage, timeout=left)
                log['events'].append({'stage': stage, 'response': text})
                return text
            plan = call('plan', {})
            review = json_response(call('plan_verify', {'plan': plan}, 'verifier'))
            if review.get('ok') is not True:
                plan = call('plan', {'previous_plan': plan, 'corrections': review})
                review = json_response(call('plan_verify', {'plan': plan}, 'verifier'))
                if review.get('ok') is not True: raise ValueError('Plan still rejected')
            candidates, feedback, used = [], {}, 0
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
                    feedback = {'code': code, 'execution': execution}; continue
                verdict = json_response(call('verify', {'plan': plan, 'code': code, 'execution': execution}, 'verifier'))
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
                    verdict = json_response(call('verify', {'plan': plan, 'code': code, 'execution': execution}, 'verifier'))
                    if verdict.get('verdict') == 'ok': candidates.append({'code': code, 'execution': execution, 'review': verdict})
                if candidates:
                    # Always compare evidence when CHASE is triggered, even when values agree.
                    decision = json_response(call('select', {'A': candidates[0], 'B': candidates[1] if len(candidates)>1 else None}, 'verifier'))
                    choice = {'A': 0, 'B': 1}.get(decision.get('choice'), -1)
                    if 0 <= choice < len(candidates) and float(candidates[choice]['review'].get('confidence', 0)) > .5:
                        final = candidates[choice]['execution']['answer']
            elif candidates and not need_b and float(candidates[0]['review'].get('confidence', 0)) > .5:
                final = candidates[0]['execution']['answer']
            if isinstance(self.llm, MockLLM):
                final = {'type': 'abstain', 'reason': 'mock backend: no model inference'}
        except Exception as exc:
            log['error'] = f'{type(exc).__name__}: {exc}'
        log.update(final=final, seconds=round(time.monotonic()-start, 3))
        return final, log

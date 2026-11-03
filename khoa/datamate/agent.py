"""Audited metrics with independent intents and bounded code fallback."""
import json
import math
import time

from .llm import code_response, json_response, MockLLM, ModelServerError
from .prompts import TASKS, context_prompt, system_prompt
from .sop import classify, parse_time_expr
from .examples import examples_for
from .contracts import validate_review
from .intent_rules import parse_intent_rules,supported_question
from .metrics import Intent,NotApplicable,run as metric_run,equivalent,explain
from .helpers import Periods


def suspicious(result):
    value = (result or {}).get('answer')
    return value == 0 or value == [] or (isinstance(value, float) and not math.isfinite(value))


def same_answer(a, b):
    """Compare computed outputs, ignoring only unanswerable explanations."""
    if not a or not b or a.get('type') != b.get('type'):
        return False
    if a['type'] == 'unanswerable':
        return True
    # Pure output comparison; b is an executed candidate, never a gold file.
    from evaluate import matches
    return matches(a,b)


def salvage_review(stage, text):
    """Incomplete reviews never become fix/ok or a selector decision."""
    return {'verdict': 'unreviewed', 'issues': ['Incomplete review'], 'confidence': 0.0} if stage == 'verify' else None


class Agent:
    def __init__(self, llm, profiler, sandbox, rulebook, calendar, max_retries=5, time_budget=300, views=None):
        self.llm, self.profiler, self.sandbox = llm, profiler, sandbox
        self.views = views
        self.rulebook = rulebook
        self.system = system_prompt(rulebook)
        self.calendar, self.max_attempts, self.time_budget = calendar, 1+max_retries, time_budget

    def _code_path(self, question, cls, call, log, start, independent_answer=None):
        used, repairs, feedback, candidates = 0, 0, {}, []
        def execute(stage, payload):
            nonlocal used
            code = code_response(call(stage, payload))
            used += 1
            left = self.time_budget - (time.monotonic()-start)
            if left <= 0:
                raise TimeoutError('Question time budget exhausted')
            execution = self.sandbox.run(code, question['as_of_date'], timeout=min(20, left))
            log['events'].append({'stage': 'execute_B' if stage == 'candidate_b' else 'execute',
                                  'attempt': used, 'code': code, **execution})
            if execution.get('error') or not execution.get('answer'):
                return {'code': code, 'execution': execution}
            review = self._review('verify', {'code': code, 'execution': execution}, call, log)
            return {'code': code, 'execution': execution, 'review': review}
        cap_a = self.max_attempts - (1 if cls['difficulty'] == 'hard' and independent_answer is None else 0)
        while used < max(1, cap_a):
            candidate = execute('code', {'feedback': feedback})
            review = candidate.get('review')
            if review is None:
                feedback = candidate
                continue
            if review['verdict'] == 'fix':
                feedback = candidate
                if repairs >= 2:
                    break
                repairs += 1
                continue
            candidates.append(candidate)
            break
        log.update(code_attempts=used, verifier_repairs=repairs)
        need_b = (cls['difficulty'] == 'hard' or not candidates or
                  candidates[0]['review']['verdict'] == 'unreviewed' or
                  suspicious(candidates[0]['execution']['answer']))
        if independent_answer is not None:
            log['code_candidates']=candidates
            if candidates:
                candidate=candidates[0]
                if candidate['review']['verdict']=='unreviewed':
                    return candidate['execution']['answer'] if same_answer(independent_answer,candidate['execution']['answer']) else {'type':'abstain'}
                if candidate['review']['confidence']>.5:
                    return candidate['execution']['answer']
            return {'type':'abstain'}
        if need_b and used < self.max_attempts:
            # Unreviewed outputs require an independently generated B, never repeated execution.
            candidate = execute('candidate_b', {'candidate_A': candidates[:1], 'feedback': feedback})
            if candidate.get('review', {}).get('verdict') in ('ok', 'unreviewed'):
                candidates.append(candidate)
            log['code_attempts'] = used
        log['code_candidates']=candidates
        if not candidates:
            return {'type': 'abstain'}
        if any(c['review']['verdict'] == 'unreviewed' for c in candidates):
            if len(candidates) == 2 and same_answer(candidates[0]['execution']['answer'], candidates[1]['execution']['answer']):
                log['corroboration'] = 'independent_code'
                return candidates[0]['execution']['answer']
            return {'type': 'abstain'}
        if need_b:
            decision = self._review('select', {'A': candidates[0], 'B': candidates[1] if len(candidates) > 1 else None}, call, log)
            index = {'A': 0, 'B': 1}.get(decision.get('choice'), -1)
        else:
            index = 0
        if 0 <= index < len(candidates) and candidates[index]['review']['confidence'] > .5:
            return candidates[index]['execution']['answer']
        return {'type': 'abstain'}

    def _review(self, stage, payload, call, log):
        error = 'Invalid review'
        for attempt in range(2):
            text = call(stage, payload, 'verifier')
            info = log['events'][-1].get('llm_info') or {}
            try:
                if info.get('finish_reason') == 'length':
                    raise ValueError('Review truncated at max_tokens')
                return validate_review(stage, json_response(text))
            except ValueError as exc:
                error = str(exc)
                payload = {**payload, 'format_error': error, 'previous_response': text,
                           'repair_instruction': 'Return ONLY the short requested review schema.'}
        result = {'verdict': 'unreviewed', 'issues': [error[:200]], 'confidence': 0.0} if stage == 'verify' else {'choice': 'none', 'issues': [error[:200]]}
        log['events'].append({'stage': stage+'_unreviewed', 'review': result})
        return result


    def _fast_path(self, question, cls, call, log, start):
        if self.views is None or not self.views.valid('orders') or not self.views.valid('lines'):
            log['fast_fallback'] = 'No audited sales views'
            return None
        if not supported_question(question['question']) or cls['category'] not in ('revenue','cancel','order_count','avg_order','qty_sold','top_k','customer_rank','general','staff','pharmacy'):
            log['fast_fallback']='Metric family not supported'
            return None
        rules_intent=parse_intent_rules(question['question'],question['as_of_date'],self.views,self.calendar)
        log['intent_rules']=rules_intent.to_dict() if rules_intent else None
        llm_intent=None
        try:
            response=call('intent',{'question':question['question'],'as_of_date':question['as_of_date']})
            info=log['events'][-1].get('llm_info') or {}
            if info.get('finish_reason')=='length':
                raise ValueError('Intent truncated')
            llm_intent=Intent.from_dict(json_response(response))
        except ModelServerError:
            raise
        except Exception as exc:
            log['intent_error']=f'{type(exc).__name__}: {exc}'
        log['intent_llm']=llm_intent.to_dict() if llm_intent else None
        if equivalent(rules_intent,llm_intent):
            intent=rules_intent
            log['intent_choice']='agreement'
        elif rules_intent is not None or llm_intent is not None:
            decision=self._review('intent_verify',{'rules':log['intent_rules'],'llm':log['intent_llm']},call,log)
            intent={'rules':rules_intent,'llm':llm_intent}.get(decision['choice'])
            log['intent_choice']=decision['choice']
        else:
            intent=None
        if intent is None:
            log['fast_fallback']='No selected valid intent'
            return None
        log['selected_intent']=intent.to_dict()
        try:
            answer=metric_run(intent,self.views,Periods(question['as_of_date'],self.calendar),self.rulebook)
        except Exception as exc:
            log['fast_fallback']=f'Metric error: {type(exc).__name__}: {exc}'
            return None
        if isinstance(answer,NotApplicable):
            log['fast_fallback']=answer.reason
            return None
        log.update(path='fast',fast_answer=answer,fast_evidence=explain(intent,self.views))
        need_code=cls['difficulty']=='hard' or suspicious(answer)
        if answer['type']=='percent' and intent.operation=='share':
            need_code |= not 0<=answer['answer']<=100
        if not need_code:
            return answer
        log['path']='fast+code'
        try:
            other=self._code_path(question,cls,call,log,start,independent_answer=answer)
            if other['type']=='abstain':
                return answer
            if same_answer(answer,other):
                log['corroboration']='fast_and_code'
                return answer
            fast_candidate={'intent':intent.to_dict(),'execution':{'answer':answer,'stdout':json.dumps(log['fast_evidence'],ensure_ascii=False)},
                            'review':{'verdict':'deterministic','issues':[]},'views_report':self.views.report}
            code_candidate=next((c for c in log.get('code_candidates',[]) if same_answer(c['execution']['answer'],other)),None)
            decision=self._review('select',{'A':fast_candidate,'B':code_candidate},call,log)
            log['fast_code_choice']=decision['choice']
            return other if decision['choice']=='B' else answer
        except ModelServerError:
            raise
        except Exception as exc:
            # A failed corroboration must not erase an already computed audited metric.
            log['code_corroboration_error']=f'{type(exc).__name__}: {exc}'
            return answer

    def solve(self, question):
        start = time.monotonic()
        log = {'question': question, 'events': [], 'backend': type(self.llm).__name__, 'path': 'code', 'intent_rules':None, 'intent_llm':None, 'views_report':self.views.report if self.views is not None else None}
        final = {'type': 'abstain'}
        try:
            cls = classify(question['question'])
            log['classification'] = cls
            context = context_prompt(question, self.profiler.context(question['question']), cls,
                                     parse_time_expr(question['question'], question['as_of_date'], self.calendar))
            context += '\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'+json.dumps(examples_for(cls['tags']), ensure_ascii=False)
            log['context'] = context
            fast_context=json.dumps({'question':question['question'],'as_of_date':question['as_of_date'],
                'time_hints':parse_time_expr(question['question'],question['as_of_date'],self.calendar),
                'semantic':self.views.context() if self.views is not None else None,
                'mentions':self.profiler.find_mentions(question['question'])},ensure_ascii=False,default=str)
            log['fast_context']=fast_context
            def call(stage, payload, role='coder'):
                left = self.time_budget - (time.monotonic()-start)
                if left <= 0:
                    raise TimeoutError('Question time budget exhausted')
                event = {'stage': stage, 'role': role, 'payload': payload}
                log['events'].append(event)
                begin = time.monotonic()
                try:
                    compact=stage in ('intent','intent_verify')
                    system='RUNTIME RULEBOOK:\n'+self.rulebook+'\nInterpret intent only; no final answer.' if compact else self.system
                    chosen_context=fast_context if compact else context
                    user_prompt=(TASKS[stage]+'\n'+chosen_context if stage=='intent' else chosen_context+'\n'+TASKS[stage])+'\n'+json.dumps(payload,ensure_ascii=False)
                    text = self.llm.complete(role, system, user_prompt, stage=stage, timeout=left)
                    event.update(response=text, llm_info=getattr(self.llm, 'last_call_info', lambda: None)())
                    return text
                except Exception as exc:
                    event['error'] = f'{type(exc).__name__}: {exc}'
                    raise
                finally:
                    event['seconds'] = round(time.monotonic()-begin, 3)
            final = self._fast_path(question,cls,call,log,start)
            if final is None:
                final = self._code_path(question, cls, call, log, start)
            if isinstance(self.llm, MockLLM):
                final = {'type': 'abstain', 'reason': 'mock backend: no model inference'}
        except ModelServerError as exc:
            log.update(error=str(exc), infrastructure_error=True)
        except Exception as exc:
            log['error'] = f'{type(exc).__name__}: {exc}'
        log.update(final=final, seconds=round(time.monotonic()-start, 3))
        return final, log

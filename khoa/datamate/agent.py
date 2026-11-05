"""Audited metrics with independent intents and bounded code fallback."""
import json
import math
import re
import time
import traceback
import requests
from collections import Counter

from .llm import code_response, json_response, MockLLM, LocalLLM, ModelServerError
from .prompts import TASKS, context_prompt, system_prompt
from .sop import classify, parse_time_expr
from .examples import examples_for
from .contracts import validate_review
from .intent_rules import parse_intent_rules,supported_question
from .metrics import Intent,NotApplicable,run as metric_run,equivalent,explain
from . import helpers
from .helpers import Periods
from .grounding import ground_intent
from .probes import validate_plan
from .verified_tools import static_tool_errors
from .tool_specs import ToolContractError, registry_manifest
from .compute_plan import validate_compute_plan, unavailable_plan, evidence_bundle, validate_claim_checks
from .verifier_context import VERIFIER_SYSTEM, VERIFIER_TASK, verifier_packet
from .sandbox import Sandbox
from .intent_guard import intent_errors
from .code_normalization import normalize_date_literals, normalize_runtime_imports, wrap_toplevel_return
from .business_manifest import manifest_for_question


FAST_CATEGORIES = {'revenue','cancel','order_count','avg_order','qty_sold','top_k','customer_rank','general','staff','pharmacy'}


def suspicious(result):
    value = (result or {}).get('answer')
    typ=(result or {}).get('type')
    return (typ in ('number','percent') and value==0) or value==[] or (typ=='table' and isinstance(value,dict) and value.get('rows')==[]) or (isinstance(value,float) and not math.isfinite(value))


def same_answer(a, b):
    """Compare computed outputs, ignoring only unanswerable explanations."""
    if not a or not b or a.get('type') != b.get('type'):
        return False
    if a['type'] == 'unanswerable':
        return True
    # Pure output comparison; b is an executed candidate, never a gold file.
    from evaluate import matches
    return matches(a,b)


def failed_stage(log):
    """Stage of the last model call/execution, i.e. where an unexpected exception surfaced."""
    events = log.get('events') or []
    return events[-1].get('stage') if events else None


def salvage_review(stage, text):
    """Incomplete reviews never become fix/ok or a selector decision."""
    return {'verdict': 'unreviewed', 'issues': ['Incomplete review'], 'confidence': 0.0} if stage == 'verify' else None


REPAIR_POLICIES=('verify','accept','fallback')


def repair_feedback(candidate):
    """What the coder needs to repair: its code, the failure/answer, short output and the review.

    The independent evidence and helper trace stay with the verifier; repeating them made
    repair prompts exceed the model context on large businesses.
    """
    execution=candidate.get('execution') or {}
    compact={key:execution[key] for key in ('answer','static_tool_check') if key in execution}
    if execution.get('error'): compact['error']=str(execution['error'])[-2000:]
    if execution.get('stdout'): compact['stdout']=str(execution['stdout'])[-1500:]
    failed=[item for item in execution.get('tool_audit') or [] if item.get('status')=='failed']
    if failed: compact['failed_tool_calls']=failed[-5:]
    out={'code':candidate.get('code'),'attempt':candidate.get('attempt'),'execution':compact}
    if candidate.get('review'): out['review']=candidate['review']
    return out


class Agent:
    def __init__(self, llm, profiler, sandbox, rulebook, calendar, max_retries=1, time_budget=300, views=None,
                 repair_policy='verify', first_code_thinking=False):
        # repair_policy: 'verify' (v7) reviews a repair before accepting it; 'accept' (pre-v7)
        # accepts an executed repair after the single verify; 'fallback' additionally keeps the
        # reviewed executed answer when the repair does not run (the verifier never blocks).
        if repair_policy not in REPAIR_POLICIES: raise ValueError('repair_policy must be one of '+', '.join(REPAIR_POLICIES))
        self.repair_policy, self.first_code_thinking = repair_policy, first_code_thinking
        self.llm, self.profiler, self.sandbox = llm, profiler, sandbox
        self.views = views
        self.rulebook = rulebook
        self.system = system_prompt(rulebook)
        self.calendar, self.max_attempts, self.time_budget = calendar, 1+max_retries, time_budget

    def _code_path(self, question, cls, call, log, start, independent_answer=None):
        """At most max_attempts code generations; the 4B verifier runs once per question.

        First answer -> verify: ok accepts, fix feeds one repair which is checked again.
        Runtime errors also consume an attempt; no answer after the last attempt means no result.
        """
        probe = self._probe(question, call, log, start)
        # One generic typed plan replaces the debt-only binder. It is advisory until
        # local validation succeeds, costs no code attempt, and is reused for repair/verify.
        try:
            response=call('plan',{'probe_observations':probe,
                'business_manifest':manifest_for_question(self.profiler.manifest,self.profiler.find_mentions(question['question'])),
                'primitive_registry':registry_manifest()})
            if (log['events'][-1].get('llm_info') or {}).get('finish_reason')=='length':
                raise ValueError('Compute plan truncated')
            compute_plan=validate_compute_plan(json_response(response),self.profiler.tables)
            log['compute_plan']={'status':'validated','plan':compute_plan}
        except ModelServerError:
            raise
        except Exception as exc:
            compute_plan=None
            log['compute_plan']=unavailable_plan(f'{type(exc).__name__}: {exc}')
        used, feedback, candidates, verified = 0, {}, [], False
        kept = None  # fallback policy: reviewed executed answer kept if no repair runs
        def generate(stage,payload):
            try:
                return call(stage,payload)
            except (requests.Timeout,TimeoutError) as exc:
                # A slow first attempt must leave a repair opportunity. The call
                # event already records the request error; no fabricated program runs.
                log.setdefault('generation_errors',[]).append({'stage':stage,'error':f'{type(exc).__name__}: {exc}',
                                                               'traceback':traceback.format_exc()[-4000:]})
                return None
        while used < self.max_attempts:
            execution=None
            response=generate('code', {'feedback': feedback, 'probe_observations': probe,
                                      'compute_plan':compute_plan or log['compute_plan'],
                                      'primitive_registry':registry_manifest()})
            try:
                if response is None: raise ValueError('Code generation timed out; use the remaining repair turn')
                code=code_response(response)
                code,normalizations=normalize_date_literals(code)
                code,imports=normalize_runtime_imports(code)
                code,wrapped=wrap_toplevel_return(code,set(helpers.__all__)|set(self.profiler.tables))
                normalizations=normalizations+imports+wrapped
                if normalizations:
                    log.setdefault('code_normalizations',[]).append({'attempt':used+1,'changes':normalizations})
            except ValueError as exc:
                code='# No executable Python extracted from model response'
                execution={'answer':None,'stdout':'','tool_audit':[],
                           'error':'Code extraction failed (code not executed): '+str(exc)}
            used += 1
            left = self.time_budget - (time.monotonic()-start)
            if left <= 0:
                if kept is not None:
                    log['code_fallback_kept']='time budget exhausted before the repair ran'
                    break
                raise TimeoutError('Question time budget exhausted')
            problems = static_tool_errors(code,self.profiler.tables) if execution is None else []
            if execution is not None:
                pass
            elif problems:
                # A misbound tool call can never pass its contract; report every problem without running.
                execution = {'answer': None, 'stdout': '', 'static_tool_check': 'failed',
                              'error': 'Static code contract errors (code not executed):\n' + '\n'.join(problems),
                             'tool_audit': [{'tool': 'static_check', 'status': 'failed', 'error': p[:500]} for p in problems]}
            else:
                run_kwargs={'timeout':min(20,left)}
                if isinstance(self.sandbox,Sandbox):
                    run_kwargs['evidence_hints']=parse_time_expr(question['question'],question['as_of_date'],self.calendar)
                execution = self.sandbox.run(code, question['as_of_date'], **run_kwargs)
            if execution.get('answer') is not None and not execution.get('error'):
                from evaluate import validate_prediction
                if not validate_prediction(execution['answer']):
                    log['invalid_prediction']=repr(execution['answer'])[:500]
                    execution={**execution,'answer':None,'error':'Invalid output type/value; return a schema-valid answer'}
            elif not execution.get('error'):
                execution={**execution,'error':'Program emitted no answer(); finish with answer(type,value) or unanswerable(reason)'}
            execution['evidence_bundle']=evidence_bundle(compute_plan,execution)
            log['events'].append({'stage': 'execute', 'attempt': used, 'generation_stage':'code',
                                  'code': code, **execution})
            candidate = {'code': code, 'execution': execution, 'attempt':used}
            if compute_plan is not None: candidate['compute_plan']=compute_plan
            if execution.get('error') or not execution.get('answer'):
                feedback = repair_feedback(candidate)
                continue
            if verified and self.repair_policy in ('accept','fallback'):
                # Pre-v7 policy: the single verification already happened; this repair addressed its issues.
                candidate['review'] = {'verdict': 'repaired', 'issues': [], 'confidence': None}
                candidates.append(candidate)
                break
            verified = True
            review = self._review('verify', {'code': code, 'execution': execution, 'probe_observations': probe,
                                              'compute_plan':compute_plan}, call, log, max_calls=1)
            candidate['review'] = review
            if review['verdict'] == 'ok' and review['confidence'] > .5:
                candidates.append(candidate)
                break
            if review['verdict'] == 'unreviewed':
                if self.repair_policy=='fallback':
                    # The verifier cannot block: an unusable review leaves the executed answer standing.
                    candidates.append(candidate)
                    break
                log['code_fallback'] = 'Verifier output unusable'
                break
            if self.repair_policy=='fallback': kept = candidate
            feedback = repair_feedback(candidate)
        if not candidates and kept is not None:
            kept['review']={**kept['review'],'kept_after':'repair did not produce an executed answer'}
            candidates.append(kept)
        log.update(code_attempts=used, code_candidates=candidates, verified=verified)
        if not candidates:
            log.setdefault('code_fallback', 'No result after code attempts')
            return {'type': 'abstain'}
        return candidates[0]['execution']['answer']

    def _probe(self, question, call, log, start):
        """One optional plan, <=3 checks, one killable local execution, no repair loop."""
        if not self.profiler.tables:
            log['probe']={'status':'skipped', 'reason':'No tables to inspect'}
            return log['probe']
        try:
            response=call('probe', {'max_checks':3, 'execution_timeout_seconds':5})
            info=log['events'][-1].get('llm_info') or {}
            if info.get('finish_reason')=='length':
                raise ValueError('Probe plan truncated')
            plan=validate_plan(json_response(response), self.profiler.tables)
            if not plan['checks']:
                log['probe']={'status':'skipped', 'reason':'Model requested no checks'}
                return log['probe']
            left=self.time_budget-(time.monotonic()-start)
            if left <= 0:
                raise TimeoutError('Question time budget exhausted')
            # Only a locally constructed dispatcher call runs here, never model-supplied code.
            code="answer('string', __import__('json').dumps(inspect_data("+repr(plan)+"), ensure_ascii=False, default=str))"
            execution=self.sandbox.run(code, question['as_of_date'], timeout=min(5,left))
            log['events'].append({'stage':'probe_execute', 'plan':plan, **execution})
            if execution.get('error') or not execution.get('answer'):
                raise ValueError(execution.get('error') or 'No probe result')
            report=json.loads(execution['answer']['answer'])
            if not isinstance(report, dict) or 'observations' not in report:
                raise ValueError('Invalid probe report')
            log['probe']={'status':'completed', **report}
        except ModelServerError:
            raise
        except Exception as exc:
            # Inspection failure is evidence of uncertainty; existing code fallback remains available.
            log['probe']={'status':'unavailable', 'error':f'{type(exc).__name__}: {exc}'}
        return log['probe']

    def _review(self, stage, payload, call, log, max_calls=2):
        error = 'Invalid review'
        for attempt in range(max_calls):
            try:
                text = call(stage, payload, 'verifier')
            except (requests.Timeout,TimeoutError) as exc:
                error=f'{type(exc).__name__}: review timed out'
                break
            info = log['events'][-1].get('llm_info') or {}
            try:
                if info.get('finish_reason') == 'length':
                    raise ValueError('Review truncated at max_tokens')
                value=validate_review(stage, json_response(text))
                if stage=='verify':
                    value=validate_claim_checks(value,payload.get('compute_plan'),payload.get('execution',{}),payload.get('code',''))
                if stage=='intent_verify' and value['choice']!='none' and payload.get(value['choice']) is None:
                    raise ValueError('Selector chose an unavailable candidate')
                return value
            except ValueError as exc:
                error = str(exc)
                payload = {**payload, 'format_error': error, 'previous_response': text,
                           'repair_instruction': 'Return ONLY the short requested review schema.'}
        result = {'verdict': 'unreviewed', 'issues': [error[:200]], 'confidence': 0.0} if stage == 'verify' else {'choice': 'none', 'issues': [error[:200]]}
        log['events'].append({'stage': stage+'_unreviewed', 'review': result})
        return result


    def _normalize(self, question, call, log):
        """Standard-Vietnamese rewrite, rejected if it drops any number from the original."""
        original=question['question']
        try:
            response=call('normalize',{'question':original})
            info=log['events'][-1].get('llm_info') or {}
            if info.get('finish_reason')=='length':
                raise ValueError('Normalization truncated')
            text=json_response(response)['question'].strip()
            if not text:
                raise ValueError('Empty normalization')
            before=Counter(re.findall(r'\d+',original)); after=Counter(re.findall(r'\d+',text))
            if before!=after:
                raise ValueError(f'Normalization dropped numbers or changed numeric multiplicity: {dict(before)} -> {dict(after)}')
        except ModelServerError:
            raise
        except Exception as exc:
            log['normalize_error']=f'{type(exc).__name__}: {exc}'
            return None
        log['normalized_question']=text
        return text if text!=original else None

    def _fast_path(self, question, cls, call, log, start):
        if self.views is None or not self.views.valid('orders') or not self.views.valid('lines'):
            log['fast_fallback'] = 'No audited sales views'
            return None
        if not supported_question(question['question']):
            log['fast_fallback']='Metric family not supported'
            return None
        # 9B rewrites slang/abbreviations/dialect into standard Vietnamese so the rules parser
        # sees more questions without new rules; the 9B intent below still reads the original.
        normalized=self._normalize(question,call,log)
        categories={cls['category']}|({classify(normalized)['category']} if normalized else set())
        if (normalized and not supported_question(normalized)) or not categories & FAST_CATEGORIES:
            log['fast_fallback']='Metric family not supported'
            return None
        rules_intent=parse_intent_rules(question['question'],question['as_of_date'],self.views,self.calendar)
        log['intent_rules_source']='original' if rules_intent else None
        if rules_intent is None and normalized:
            rules_intent=parse_intent_rules(normalized,question['as_of_date'],self.views,self.calendar)
            log['intent_rules_source']='normalized' if rules_intent else None
        log['intent_rules_raw']=rules_intent.to_dict() if rules_intent else None
        try:
            rules_intent=ground_intent(rules_intent,self.views,question['question'],question['as_of_date'],self.calendar)
        except ValueError as exc:
            log['intent_rules_error']=str(exc); rules_intent=None
        log['intent_rules']=rules_intent.to_dict() if rules_intent else None
        llm_intent=None
        try:
            response=call('intent',{'question':question['question'],'as_of_date':question['as_of_date']})
            info=log['events'][-1].get('llm_info') or {}
            if info.get('finish_reason')=='length':
                raise ValueError('Intent truncated')
            raw_intent=Intent.from_dict(json_response(response))
            log['intent_llm_raw']=raw_intent.to_dict()
            llm_intent=ground_intent(raw_intent,self.views,question['question'],question['as_of_date'],self.calendar)
        except ModelServerError:
            raise
        except Exception as exc:
            log['intent_error']=f'{type(exc).__name__}: {exc}'
        log['intent_llm']=llm_intent.to_dict() if llm_intent else None
        # Validate candidates before selection, rather than asking the selector to
        # rescue a representation that cannot express the requested computation.
        checked={}
        for label,candidate in [('rules',rules_intent),('llm',llm_intent)]:
            checked[label]=list(dict.fromkeys(error for text in dict.fromkeys([question['question'],normalized or question['question']])
                for error in intent_errors(candidate,text,question['as_of_date'],self.calendar)))
        log['intent_validation']=checked
        if checked['rules']: rules_intent=None
        if checked['llm']: llm_intent=None
        log['intent_rules']=rules_intent.to_dict() if rules_intent else None
        log['intent_llm']=llm_intent.to_dict() if llm_intent else None
        if equivalent(rules_intent,llm_intent):
            intent=rules_intent
            log['intent_choice']='agreement'
        elif rules_intent is not None or llm_intent is not None:
            decision=self._review('intent_verify',{'rules':log['intent_rules'],'llm':log['intent_llm'],
                                                 'local_rejections':checked},call,log)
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
        needs_confirmation=suspicious(answer)
        if answer['type']=='percent' and intent.operation=='share':
            needs_confirmation |= not 0<=answer['answer']<=100
        trusted_fast=equivalent(rules_intent,llm_intent) and not needs_confirmation
        log['fast_independent_intents_agree']=equivalent(rules_intent,llm_intent)
        need_code=cls['difficulty']=='hard' or needs_confirmation
        if not need_code:
            return answer
        log['path']='fast+code'
        try:
            other=self._code_path(question,cls,call,log,start,independent_answer=answer)
            if other['type']=='abstain':
                return {'type':'abstain','reason':'Suspicious metric has no independent confirmation'} if needs_confirmation else answer
            if same_answer(answer,other):
                log['corroboration']='fast_and_code'
                return answer
            # A selector's confidence is not evidence that audited arithmetic is wrong.
            # Preserve a non-suspicious metric only when both grounded intents agree;
            # otherwise disagreement remains unresolved.
            log['fast_code_choice']='fast' if trusted_fast else 'abstain'
            log['fast_code_conflict']={'fast':answer,'code':other}
            return answer if trusted_fast else {'type':'abstain','reason':'Independent methods disagree'}
        except ModelServerError:
            raise
        except Exception as exc:
            # A failed corroboration must not erase an already computed audited metric.
            log['code_corroboration_error']=f'{type(exc).__name__}: {exc}'
            log['code_corroboration_traceback']=traceback.format_exc()[-4000:]
            return {'type':'abstain','reason':'Suspicious metric has no independent confirmation'} if needs_confirmation else answer

    def solve(self, question):
        start = time.monotonic()
        log = {'question': question, 'events': [], 'backend': type(self.llm).__name__, 'path': 'code', 'intent_rules':None, 'intent_llm':None, 'views_report':self.views.report if self.views is not None else None}
        final, phase = {'type': 'abstain'}, 'context'
        try:
            cls = classify(question['question'])
            log['classification'] = cls
            context = context_prompt(question, self.profiler.context(question['question'], include_structure=False), cls,
                                     parse_time_expr(question['question'], question['as_of_date'], self.calendar))
            context += '\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'+json.dumps(examples_for(cls['tags']), ensure_ascii=False)
            log['context'] = context
            fast_context=json.dumps({'question':question['question'],'as_of_date':question['as_of_date'],
                'time_hints':parse_time_expr(question['question'],question['as_of_date'],self.calendar),
                'semantic':self.views.context() if self.views is not None else None,
                'mentions':self.profiler.find_mentions(question['question'])},ensure_ascii=False,default=str)
            log['fast_context']=fast_context
            structure_added=False
            def call(stage, payload, role='coder'):
                nonlocal context, structure_added
                if stage in ('probe','plan','code','verify') and not structure_added:
                    context+='\nMEASURED DATA STRUCTURE:\n'+json.dumps(self.profiler.structure_for(question['question']),ensure_ascii=False)
                    log['context']=context
                    structure_added=True
                left = self.time_budget - (time.monotonic()-start)
                if left <= 0:
                    raise TimeoutError('Question time budget exhausted')
                event = {'stage': stage, 'role': role, 'payload': payload}
                log['events'].append(event)
                begin = time.monotonic()
                try:
                    if stage=='code':
                        payload={**payload,'metric_rejections':log.get('intent_validation',{}),
                                 'fast_fallback':log.get('fast_fallback')}
                        event['payload']=payload
                    compact=stage in ('intent','intent_verify')
                    if stage=='normalize':
                        # Language-only task: no rulebook, schema or data context.
                        system='You rewrite Vietnamese shop-owner questions; you never answer them.'
                        user_prompt=TASKS[stage]+'\n'+json.dumps(payload,ensure_ascii=False)
                    elif stage=='verify':
                        packet=verifier_packet(question,cls,parse_time_expr(question['question'],question['as_of_date'],self.calendar),
                                               self.profiler,self.rulebook,payload)
                        system=VERIFIER_SYSTEM
                        user_prompt=VERIFIER_TASK+'\n'+json.dumps(packet,ensure_ascii=False,default=str,separators=(',',':'))
                        event['verifier_request']={'system':system,'prompt':user_prompt}
                        event['verifier_packet_info']={'characters':len(system)+len(user_prompt),
                            'rules':len(packet['runtime_rules']),'focused_tables':list(packet['focused_schema']),
                            'evidence_facts':len(packet['execution']['independent_evidence'].get('facts',[])),
                            'plan_claims':len((packet.get('evidence_bundle') or {}).get('claims',[]))}
                    else:
                        system='RUNTIME RULEBOOK:\n'+self.rulebook+'\nInterpret intent only; no final answer.' if compact else self.system
                        chosen_context=fast_context if compact else context
                        user_prompt=(TASKS[stage]+'\n'+chosen_context if stage=='intent' else chosen_context+'\n'+TASKS[stage])+'\n'+json.dumps(payload,ensure_ascii=False)
                    # Keep optional interpretation/inspection from consuming the
                    # entire question deadline. Repair retains a larger code budget.
                    caps={'normalize':15,'intent':25,'intent_verify':20,'probe':20,'plan':60,'verify':45}
                    thinking_code=bool(payload.get('feedback')) or self.first_code_thinking
                    cap=caps.get(stage,150 if thinking_code else 100)
                    options={}
                    if isinstance(self.llm,LocalLLM):
                        if stage=='code':
                            options={'thinking':thinking_code,
                                     'reasoning_budget':4096 if left>=150 else 2048}
                        elif stage=='verify': options={'reasoning_budget':512}
                    event['request_timeout']=min(left,cap)
                    text = self.llm.complete(role, system, user_prompt, stage=stage, timeout=min(left,cap),**options)
                    event.update(response=text, llm_info=getattr(self.llm, 'last_call_info', lambda: None)())
                    return text
                except Exception as exc:
                    event['error'] = f'{type(exc).__name__}: {exc}'
                    raise
                finally:
                    event['seconds'] = round(time.monotonic()-begin, 3)
            phase = 'fast'
            # None from the fast path means "not chosen"; it is never a prediction.
            fast = self._fast_path(question,cls,call,log,start)
            phase = 'code'
            final = fast if fast is not None else self._code_path(question, cls, call, log, start)
            if isinstance(self.llm, MockLLM):
                final = {'type': 'abstain', 'reason': 'mock backend: no model inference'}
        except ModelServerError as exc:
            log.update(error=str(exc), infrastructure_error=True)
        except Exception as exc:
            final = {'type': 'abstain', 'reason': 'Question failed; see log error'}
            log.update(error=f'{type(exc).__name__}: {exc}', error_phase=phase, error_stage=failed_stage(log),
                       traceback=traceback.format_exc()[-4000:])
        from evaluate import validate_prediction
        if not isinstance(final, dict) or not validate_prediction(final):
            log['invalid_prediction'] = repr(final)[:500]
            final = {'type': 'abstain', 'reason': 'Invalid prediction'}
        log.update(final=final, seconds=round(time.monotonic()-start, 3))
        return final, log

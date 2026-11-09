"""Audited metrics with independent intents and bounded code fallback."""
import ast
import json
import hashlib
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
from .shorthand import expand_shorthand


FAST_CATEGORIES = {'revenue','cancel','order_count','avg_order','qty_sold','top_k','customer_rank','general','staff','pharmacy'}


def suspicious(result):
    value = (result or {}).get('answer')
    typ=(result or {}).get('type')
    return (typ in ('number','percent') and value==0) or value==[] or (typ=='table' and isinstance(value,dict) and value.get('rows')==[]) or (isinstance(value,float) and not math.isfinite(value))


def zero_like(result):
    """0, an empty/all-zero list or a table without rows: on public1000 every such code-path
    answer not reviewed 'ok' was wrong (18/18), typically a filter that matched nothing."""
    value=(result or {}).get('answer'); typ=(result or {}).get('type')
    if typ in ('number','percent'): return value==0
    if typ=='list': return value==[] or (isinstance(value,list) and all(v==0 for v in value))
    if typ=='table' and isinstance(value,dict): return not value.get('rows')
    return False


FAST_DISAGREE=('release','code')


def same_answer(a, b):
    """Compare computed outputs, ignoring only unanswerable explanations."""
    if not a or not b or a.get('type') != b.get('type'):
        return False
    if a['type'] == 'unanswerable':
        return True
    # Pure output comparison; b is an executed candidate, never a gold file.
    from evaluate import matches
    return matches(a,b)


def cluster_vote_answers(votes):
    """Cluster executed answers without looking at gold; every input record is one vote."""
    clusters=[]
    for vote in votes:
        answer=vote.get('answer')
        if not answer or answer.get('type')=='abstain':
            continue
        cluster=next((item for item in clusters if same_answer(item['answer'],answer)),None)
        if cluster is None:
            cluster={'answer':answer,'votes':0,'members':[],'route_families':[]}
            clusters.append(cluster)
        cluster['votes']+=1
        cluster['members'].append(vote['member'])
        family=vote.get('route_family') or vote['member']
        if family not in cluster['route_families']: cluster['route_families'].append(family)
    return sorted(clusters,key=lambda item:(-item['votes'],str(item['members'][0])))


def decide_code_vote(clusters, min_votes=2, zero_min_votes=3, min_route_families=1):
    """Pure release policy so thresholds can be replayed from logs without a model run."""
    if not clusters:
        return {'decision':'abstain','reason':'no_executed_answers'}
    winner=clusters[0]
    required=zero_min_votes if zero_like(winner['answer']) else min_votes
    if winner['votes']<required:
        return {'decision':'abstain','reason':'insufficient_votes','required_votes':required}
    if len(clusters)>1 and winner['votes']<=clusters[1]['votes']:
        return {'decision':'abstain','reason':'tied_top_clusters','required_votes':required}
    families=winner.get('route_families') or winner.get('members') or []
    if len(set(families))<min_route_families:
        return {'decision':'abstain','reason':'insufficient_route_families','required_votes':required,
                'required_route_families':min_route_families}
    return {'decision':'release','reason':'unique_winning_cluster','required_votes':required,
            'required_route_families':min_route_families,'answer':winner['answer'],'members':winner['members']}


def apply_logged_vote_policy(log, voted):
    """Apply the online post-vote release policy using only audited log fields."""
    disagreement=log.get('fast_disagree') or {}
    candidates=disagreement.get('candidates') or {}
    if disagreement.get('mode')=='code_vote_no_verifier':
        if voted.get('type')=='abstain': return voted
        return next((candidate for candidate in candidates.values() if same_answer(voted,candidate)),
                    {'type':'abstain','reason':'Vote matches neither intent'})
    if candidates:
        if voted.get('type')=='abstain': return voted
        return next((candidate for candidate in candidates.values() if same_answer(voted,candidate)),
                    {'type':'abstain','reason':'Vote matches neither selected intent'})
    if log.get('path')!='fast+code' or not log.get('fast_answer'):
        return voted
    fast=log['fast_answer']; intent=log.get('selected_intent') or {}
    needs_confirmation=suspicious(fast) or (fast.get('type')=='percent' and intent.get('operation')=='share'
                                             and not 0<=fast.get('answer',float('inf'))<=100)
    strict=bool(log.get('code_vote_fast_strict',False))
    if voted.get('type')=='abstain':
        if strict or needs_confirmation: return {'type':'abstain','reason':'Fast answer lacks independent confirmation'}
        return fast
    if strict: return voted
    if same_answer(fast,voted): return fast
    return fast if log.get('fast_independent_intents_agree') and not needs_confirmation else {
        'type':'abstain','reason':'Independent methods disagree'}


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
    compact={key:execution[key] for key in ('answer','static_tool_check','recovery') if key in execution}
    preparation=execution.get('execution_preparation') or {}
    if preparation.get('warnings'):
        compact['preparation_warnings']=preparation['warnings'][-4:]
    if execution.get('error'): compact['error']=str(execution['error'])[-2000:]
    if execution.get('stdout'): compact['stdout']=str(execution['stdout'])[-1500:]
    failed=[item for item in execution.get('tool_audit') or [] if item.get('status')=='failed']
    if failed: compact['failed_tool_calls']=failed[-5:]
    out={'code':candidate.get('code'),'attempt':candidate.get('attempt'),'execution':compact}
    if candidate.get('review'): out['review']=candidate['review']
    return out


class Agent:
    def __init__(self, llm, profiler, sandbox, rulebook, calendar, max_retries=1, time_budget=300, views=None,
                 repair_policy='verify', first_code_thinking=False, fast_disagree='release', zero_guard=False,
                 code_vote=False, code_vote_k=4, code_vote_min=2, code_vote_zero_min=3,
                 code_vote_strategy='hybrid', code_vote_min_families=1, no_verifier=False,
                 code_vote_parallel=True, code_vote_repair_cap=90, code_vote_fast_strict=False, code_only=False,
                 intent_only=False):
        # repair_policy: 'verify' (v7) reviews a repair before accepting it; 'accept' (pre-v7)
        # accepts an executed repair after the single verify; 'fallback' additionally keeps the
        # reviewed executed answer when the repair does not run (the verifier never blocks).
        if repair_policy not in REPAIR_POLICIES: raise ValueError('repair_policy must be one of '+', '.join(REPAIR_POLICIES))
        self.repair_policy, self.first_code_thinking = repair_policy, first_code_thinking
        # fast_disagree: 'release' (v7/v8) releases the selector's intent when rule and LLM intents
        # differ; 'code' (M1) releases only an intent answer that code corroborates, else abstains.
        # zero_guard: a pure code-path 0/empty answer needs the verifier's 'ok'.
        if fast_disagree not in FAST_DISAGREE: raise ValueError('fast_disagree must be release or code')
        self.fast_disagree, self.zero_guard = fast_disagree, zero_guard
        if isinstance(code_vote_k,bool) or not isinstance(code_vote_k,int) or not 2<=code_vote_k<=8:
            raise ValueError('code_vote_k must be an integer in 2..8')
        if not 1<=code_vote_min<=code_vote_k or not 1<=code_vote_zero_min<=code_vote_k:
            raise ValueError('vote thresholds must be in 1..code_vote_k')
        if code_vote_strategy not in ('sampling','prompt','hybrid','routes','chase'):
            raise ValueError('code_vote_strategy must be sampling, prompt, hybrid, routes or chase')
        if isinstance(code_vote_min_families,bool) or not isinstance(code_vote_min_families,int) or not 1<=code_vote_min_families<=code_vote_k:
            raise ValueError('code_vote_min_families must be in 1..code_vote_k')
        if no_verifier and not code_vote:
            raise ValueError('no_verifier requires code_vote')
        self.code_vote, self.code_vote_k = code_vote, code_vote_k
        self.code_vote_min, self.code_vote_zero_min = code_vote_min, code_vote_zero_min
        self.code_vote_strategy, self.code_vote_min_families = code_vote_strategy, code_vote_min_families
        self.no_verifier = no_verifier
        # Route generations and repairs of one question are independent requests: issue them
        # concurrently (vLLM batches them) instead of serially consuming the question deadline.
        if not 10<=code_vote_repair_cap<=300: raise ValueError('code_vote_repair_cap must be in 10..300 seconds')
        self.code_vote_parallel, self.code_vote_repair_cap = code_vote_parallel, code_vote_repair_cap
        # fast_strict: a hard/suspicious fast answer needs a code-vote winner. Default keeps the
        # legacy fast release rule (only the measured code path changes under --code_vote).
        self.code_vote_fast_strict = code_vote_fast_strict
        self.code_only = code_only
        self.intent_only = intent_only
        self.llm, self.profiler, self.sandbox = llm, profiler, sandbox
        self.views = views
        self._operational_catalog = None
        self.rulebook = rulebook
        self.system = system_prompt(rulebook)
        self.calendar, self.max_attempts, self.time_budget = calendar, 1+max_retries, time_budget

    @staticmethod
    def _vote_strategies(mode):
        baseline=('baseline','baseline','Solve directly with a compact implementation. Use the supplied verified examples when relevant.',False)
        schema=('schema_data_first','pandas_schema','Solve independently with Pandas, not sql(). Establish exact tables, columns, keys, joins, dtypes and date coverage before arithmetic. Do not imitate illustrative examples.',False)
        metric=('metric_first','metric_first','Solve independently. First pin down metric, grain, filters, numerator/denominator, unit and comparison periods; then implement and sanity-check them.',True)
        alternative=('alternative','alternative','Produce an independent implementation. Explicitly guard against duplicated joins, wrong periods, wrong denominator, percent scaling and unit mistakes.',True)
        sql_plan=('sql_query_plan','sql_plan','Return the typed SQL request JSON. Plan scans, filters, joins and aggregation as SQL CTEs. Use DuckDB, exact quoted identifiers, runtime time hints and rules, correct line revenue and complement filters. The runtime executes and formats the result; do not emit Python.',False)
        decomposition=('decomposition','decomposition','Solve by decomposing the request into independently checked intermediate sets/totals. Reconcile row counts, join multiplicity, periods, numerator/denominator and units before answer(). Use P/time_hints rather than manual calendar arithmetic; use valid_orders/status_kind rather than a status whitelist; revenue comes from valid line totals, not invoice headers. Exclusion means remove known excluded rows, not require a catalogue match. Do not call sql().',False)
        chase_decompose=('chase_divide','decomposition','Decompose into subquestions; implement and print independently checkable intermediate sets, join counts and period totals before combining the final result. Explicitly check grain, date bounds, statuses, units and every requested filter. Do not call sql().',True)
        chase_plan=('chase_query_plan','sql_plan','Return the typed SQL request JSON. Reason through scan, filters, joins, grouping and projection inside SQL comments/CTEs. Quote exact identifiers and use the runtime rulebook and audited execution schema. No Python wrapper.',True)
        chase_example=('chase_example','pandas_schema','Before computing, create a tiny hypothetical example in comments only to check the requested operation, inclusive dates and units. It is not input data. Then solve on real tables using Pandas, print intermediate evidence and do not call sql().',True)
        if mode=='chase': return [chase_decompose,chase_plan,chase_example]
        if mode=='sampling': return [baseline]
        if mode=='routes': return [schema,sql_plan,decomposition]
        if mode=='prompt': return [baseline,schema,metric,alternative]
        return [baseline,metric]

    @staticmethod
    def _error_kind(execution):
        error=str((execution or {}).get('error') or '')
        if not error: return None
        if error.startswith('Code extraction failed'): return 'extraction'
        if error.startswith('Static code contract errors'): return 'static'
        if 'timed out' in error.lower() or 'timeout' in error.lower(): return 'timeout'
        if error.startswith('Invalid output') or error.startswith('Program emitted no answer'): return 'output'
        return 'runtime'

    def _execute_vote_program(self, response, question, start, log, member, route_family, attempt):
        execution=None
        typed_decline=False
        try:
            request=None
            if route_family=='sql_plan':
                try: request=json_response(response)
                except ValueError: pass
            if request is not None and ('query' in request or 'rounding' in request):
                from .sql_route import compile_request
                code=compile_request(request)
                typed_decline=request['type'] in ('abstain','unanswerable')
            else:
                code=code_response(response)
            code,normalizations=normalize_date_literals(code)
            code,imports=normalize_runtime_imports(code)
            code,wrapped=wrap_toplevel_return(code,set(helpers.__all__)|set(self.profiler.tables))
            normalizations=normalizations+imports+wrapped
            if normalizations:
                log.setdefault('code_normalizations',[]).append({'member':member,'attempt':attempt,'changes':normalizations})
        except ValueError as exc:
            code='# No executable Python extracted from model response'
            execution={'answer':None,'stdout':'','tool_audit':[],
                       'error':'Code extraction failed (code not executed): '+str(exc)}
        left=self.time_budget-(time.monotonic()-start)
        if execution is None and left<=0:
            execution={'answer':None,'stdout':'','tool_audit':[],'error':'Question time budget exhausted before execution'}
        problems=static_tool_errors(code,getattr(self,'_execution_table_names',self.profiler.tables)) if execution is None else []
        calls_sql=any(isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='sql'
                      for node in ast.walk(ast.parse(code))) if execution is None else False
        if execution is None and route_family=='sql_plan' and not calls_sql and not typed_decline:
            problems.append('SQL route must call sql(query) for its core computation; use result = sql("SELECT ... FROM \\\"table\\\"")')
        if execution is None and route_family in ('pandas_schema','decomposition') and calls_sql:
            problems.append(f'{route_family} route must remain independent of sql(query)')
        if execution is None and problems:
            execution={'answer':None,'stdout':'','static_tool_check':'failed',
                       'error':'Static code contract errors (code not executed):\n'+'\n'.join(problems),
                       'tool_audit':[{'tool':'static_check','status':'failed','error':p[:500]} for p in problems]}
        elif execution is None:
            run_kwargs={'timeout':min(20,max(.1,left))}
            if isinstance(self.sandbox,Sandbox):
                run_kwargs['evidence_hints']=parse_time_expr(question['question'],question['as_of_date'],self.calendar)
            try:
                execution=self.sandbox.run(code,question['as_of_date'],**run_kwargs)
            except ModelServerError:
                raise
            except Exception as exc:
                execution={'answer':None,'stdout':'','tool_audit':[],
                    'error':f'Sandbox execution failed: {type(exc).__name__}: {exc}',
                    'recovery':'This slot failed; use schema/contract feedback to repair within the remaining slot budget.'}
        if execution.get('answer') is not None and not execution.get('error'):
            from evaluate import validate_prediction
            if not validate_prediction(execution['answer']):
                execution={**execution,'answer':None,'error':'Invalid output type/value; return a schema-valid answer'}
        elif not execution.get('error'):
            execution={**execution,'error':'Program emitted no answer(); finish with answer(type,value) or unanswerable(reason)'}
        event={'stage':'execute','generation_stage':'code_vote','member':member,'attempt':attempt,'code':code,**execution}
        log['events'].append(event)
        return {'code':code,'code_hash':hashlib.sha256(code.encode()).hexdigest(),
                'answer':execution.get('answer') if not execution.get('error') else None,
                'error_kind':self._error_kind(execution),'execution':execution,'attempt':attempt}

    def _map_vote_jobs(self, fn, items):
        """Run independent per-slot jobs; results keep input order. Exceptions propagate."""
        items=list(items)
        if not self.code_vote_parallel or len(items)<2:
            return [fn(item) for item in items]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(items)) as pool:
            return list(pool.map(fn,items))

    def _code_vote_path(self, question, cls, call, log, start, independent_votes=None):
        """Generate slots, repair failed slots within the configured budget, then vote."""
        probe=self._probe(question,call,log,start)
        strategies=self._vote_strategies(self.code_vote_strategy)
        if self.code_vote_strategy=='sampling':
            allocation=[self.code_vote_k]
        elif self.code_vote_strategy in ('prompt','routes','chase'):
            allocation=[1 if i<self.code_vote_k else 0 for i in range(len(strategies))]
            for i in range(self.code_vote_k-len(strategies)):
                allocation[i%len(strategies)]+=1
        else:
            allocation=[self.code_vote_k//2+self.code_vote_k%2,self.code_vote_k//2]
        seed_base=int(hashlib.sha256((question['question']+'\n'+question['as_of_date']).encode()).hexdigest()[:8],16)
        jobs=[]; member_index=0
        for strategy_index,(strategy,count) in enumerate(zip(strategies,allocation)):
            if count<=0: continue
            jobs.append((strategy_index,strategy,count,member_index)); member_index+=count

        def generate(job):
            strategy_index,(name,route_family,instruction,thinking),count,first_member=job
            responses=[]; status='generation'
            if self.time_budget-(time.monotonic()-start)<=0:
                status='time_budget'
            else:
                payload={'feedback':{},'probe_observations':probe,'primitive_registry':registry_manifest(),
                         'vote_strategy':name,'route_family':route_family,'strategy_instruction':instruction}
                if self.code_vote_strategy=='chase':
                    # Plan within each generator response. Separate 25s plan requests
                    # starved interpretation and failed on 132/174 calls in the G4 audit.
                    payload['planning_mode']='inline_comments_or_ctes'
                try:
                    responses=call('code',payload,n=count,sampling={'temperature':.7,'top_p':.95,
                                   'seed':(seed_base+strategy_index*1009)%(2**31),'thinking':thinking})
                    if count==1: responses=[responses]
                except (requests.RequestException,TimeoutError,ValueError) as exc:
                    log.setdefault('generation_errors',[]).append({'stage':'code_vote','strategy':name,
                        'error':f'{type(exc).__name__}: {exc}'})
                    responses=[]
            batch=[]
            for sample_index in range(count):
                member=f'code_{first_member+sample_index}'
                program={'member':member,'strategy':name,'route_family':route_family,'strategy_index':strategy_index,
                         'sample':sample_index,'attempts':[]}
                program['_plan']=payload.get('independent_plan') if status!='time_budget' else None
                if sample_index>=len(responses):
                    attempt=1 if status=='generation' else 0
                    program.update(answer=None,error_kind=status,attempt=attempt,code_hash=None)
                    program['_instruction']=instruction
                    if attempt:
                        program['attempts'].append({'attempt':1,'code_hash':None,'answer':None,'error_kind':'generation'})
                        program['_final']={'code':'','attempt':1,'answer':None,'execution':{'error':'Initial model request timed out'}}
                    batch.append(program); continue
                first=self._execute_vote_program(responses[sample_index],question,start,log,member,route_family,1)
                program['attempts'].append({k:first.get(k) for k in ('attempt','code_hash','answer','error_kind')})
                program['_final']=first; program['_instruction']=instruction
                program.update({k:first.get(k) for k in ('attempt','code_hash','answer','error_kind')})
                batch.append(program)
            return batch

        programs=[program for batch in self._map_vote_jobs(generate,jobs) for program in batch]
        while len(programs)<self.code_vote_k:
            member=f'code_{len(programs)}'
            programs.append({'member':member,'strategy':'not_started','sample':None,'attempts':[],
                             'route_family':'not_started','strategy_index':len(strategies),'attempt':0,'code_hash':None,
                             'answer':None,'error_kind':'time_budget'})
        # All initial slots are generated before any repair, so one bad strategy cannot consume
        # the deadline before the other independent strategy receives a first attempt.
        # Repairs of different slots run concurrently, each capped so a slow thinking repair cannot
        # starve the others or the vote itself.
        def repair(program):
            left=self.time_budget-(time.monotonic()-start)
            if left<=1:
                return
            first=program['_final']; attempt=program['attempt']+1
            feedback=repair_feedback({'code':first['code'],'attempt':first['attempt'],'execution':first['execution']})
            try:
                repaired=call('code',{'feedback':feedback,'probe_observations':probe,
                    'primitive_registry':registry_manifest(),'vote_strategy':program['strategy'],
                    'route_family':program['route_family'],
                    'independent_plan':program.get('_plan'),
                    'strategy_instruction':program['_instruction']},
                    sampling={'thinking':True,'cap':max(1.0,min(self.code_vote_repair_cap,left-1))})
                final=self._execute_vote_program(repaired,question,start,log,program['member'],program['route_family'],attempt)
                program['attempts'].append({k:final.get(k) for k in ('attempt','code_hash','answer','error_kind')})
                program['_final']=final
                program.update({k:final.get(k) for k in ('attempt','code_hash','answer','error_kind')})
            except (requests.RequestException,TimeoutError,ValueError) as exc:
                log.setdefault('generation_errors',[]).append({'stage':'code_vote_repair','member':program['member'],
                    'error':f'{type(exc).__name__}: {exc}'})
                program['attempts'].append({'attempt':attempt,'code_hash':None,'answer':None,'error_kind':'generation'})
                program['attempt']=attempt
                program['error_kind']='generation'

        for _ in range(min(2,self.max_attempts-1)):
            failed=[p for p in programs if p.get('_final') is not None and p.get('answer') is None
                    and p.get('attempt',0)<self.max_attempts]
            self._map_vote_jobs(repair,failed)
        for program in programs:
            program.pop('_final',None); program.pop('_instruction',None); program.pop('_plan',None)
        # Prefixes K=2..N used by offline calibration should remain strategy-balanced.
        programs.sort(key=lambda p:(p['sample'] is None,p.get('sample') or 0,p.get('strategy_index',99)))
        for order,program in enumerate(programs): program['vote_order']=order
        votes=[{'member':p['member'],'route_family':p.get('route_family'),'answer':p.get('answer')}
               for p in programs if p.get('answer')]
        for item in independent_votes or []:
            if item.get('answer'): votes.append({'member':item['member'],'route_family':item.get('route_family'),'answer':item['answer']})
        clusters=cluster_vote_answers(votes)
        decision=decide_code_vote(clusters,self.code_vote_min,self.code_vote_zero_min,self.code_vote_min_families)
        log['code_vote']={'k':self.code_vote_k,'strategy':self.code_vote_strategy,
            'min_votes':self.code_vote_min,'zero_min_votes':self.code_vote_zero_min,
            'min_route_families':self.code_vote_min_families,
            'programs':programs,'external_votes':independent_votes or [],'clusters':clusters,**decision}
        if self.code_vote_strategy=='chase' and not self.no_verifier and len(clusters)>=2:
            # Observe a pairwise 4B judge without allowing it to override the measured vote.
            # A cluster representative must be an executed code slot; no gold is provided.
            representatives=[]
            for cluster in clusters:
                member=next((m for m in cluster['members'] if m.startswith('code_')),None)
                event=next((e for e in reversed(log['events']) if e.get('stage')=='execute'
                            and e.get('member')==member and e.get('answer')),None)
                if event:
                    representatives.append({'answer':cluster['answer'],'votes':cluster['votes'],
                        'member':member,'code':event.get('code','')[:4500],
                        'stdout':event.get('stdout','')[-1200:]})
                if len(representatives)==2: break
            if len(representatives)==2:
                try:
                    result=json_response(call('select',{'A':representatives[0],'B':representatives[1]},role='verifier',
                                              sampling={'cap':25}))
                    log['code_vote']['selector_shadow']=validate_review('select',result)
                    log['code_vote']['selector_candidates']=representatives
                except (ValueError,requests.RequestException,TimeoutError) as exc:
                    log['code_vote']['selector_shadow_error']=f'{type(exc).__name__}: {exc}'
        log['code_attempts']=sum(len(p['attempts']) for p in programs)
        log['verified']=False
        if decision['decision']=='release': return decision['answer']
        log['code_fallback']='Code vote: '+decision['reason']
        return {'type':'abstain','reason':'Independent programs did not agree'}

    def _code_path(self, question, cls, call, log, start, independent_answer=None):
        """At most max_attempts code generations; the 4B verifier runs once per question.

        First answer -> verify: ok accepts, fix feeds one repair which is checked again.
        Runtime errors also consume an attempt; no answer after the last attempt means no result.
        """
        if self.code_vote:
            external=[] if independent_answer is None else [{'member':'fast','route_family':'metric','answer':independent_answer}]
            return self._code_vote_path(question,cls,call,log,start,external)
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
            problems = static_tool_errors(code,getattr(self,'_execution_table_names',self.profiler.tables)) if execution is None else []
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
        answer=candidates[0]['execution']['answer']
        if (self.zero_guard and independent_answer is None and zero_like(answer)
                and (candidates[0].get('review') or {}).get('verdict')!='ok'):
            log['code_fallback']='Zero/empty answer without verifier ok'
            log['zero_guard_answer']=answer
            return {'type':'abstain'}
        return answer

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

    def _arbitrate_disagreement(self, question, cls, call, log, start, rules_intent, llm_intent, selected):
        """M1: rule and LLM intents differ (on public1000 such releases were ~50% wrong).

        Both intents' metric answers are computed; equal answers are released. Otherwise
        independent code decides: an intent answer equal to the code answer is released,
        anything else abstains. The log keeps every candidate for offline policy variants.
        """
        periods=Periods(question['as_of_date'],self.calendar)
        candidates={}
        for label,candidate in (('rules',rules_intent),('llm',llm_intent)):
            if candidate is None: continue
            try: result=metric_run(candidate,self.views,periods,self.rulebook)
            except Exception as exc:
                log.setdefault('fast_disagree_errors',{})[label]=f'{type(exc).__name__}: {exc}'; continue
            if not isinstance(result,NotApplicable): candidates[label]=result
        record={'selected':selected,'candidates':candidates}
        log['fast_disagree']=record
        values=list(candidates.values())
        if len(values)==2 and same_answer(values[0],values[1]) and not suspicious(values[0]):
            record['resolution']='same_answer'
            return values[0]
        log['path']='fast+code'
        try:
            other=self._code_path(question,cls,call,log,start,independent_answer=selected)
        except ModelServerError:
            raise
        except Exception as exc:
            log['code_corroboration_error']=f'{type(exc).__name__}: {exc}'
            other={'type':'abstain'}
        record['code']=other
        if other.get('type')=='abstain':
            record['resolution']='no_code'
            return {'type':'abstain','reason':'Intents disagree; no code answer'}
        for label in ('rules','llm'):
            if label in candidates and same_answer(candidates[label],other):
                record['resolution']='corroborated_'+label
                log['corroboration']='fast_and_code'
                return candidates[label]
        record['resolution']='code_conflict'
        return {'type':'abstain','reason':'Intents disagree; code matches neither'}

    def _vote_intent_disagreement(self, question, cls, call, log, start, rules_intent, llm_intent):
        """9B-only mode: metric interpretations become labeled votes, never a 4B selection."""
        periods=Periods(question['as_of_date'],self.calendar)
        candidates={}; external=[]
        for label,intent in (('rules',rules_intent),('llm',llm_intent)):
            if intent is None: continue
            try: answer=metric_run(intent,self.views,periods,self.rulebook)
            except Exception as exc:
                log.setdefault('fast_disagree_errors',{})[label]=f'{type(exc).__name__}: {exc}'
                continue
            if isinstance(answer,NotApplicable): continue
            candidates[label]=answer
            external.append({'member':'intent_'+label,'route_family':'metric_'+label,'answer':answer})
        record={'selected':None,'candidates':candidates,'mode':'code_vote_no_verifier'}
        log['fast_disagree']=record
        log['path']='fast+code'
        voted=self._code_vote_path(question,cls,call,log,start,external)
        record['code_vote_result']=voted
        if voted.get('type')=='abstain':
            record['resolution']='no_winning_cluster'
            return voted
        for label,answer in candidates.items():
            if same_answer(answer,voted):
                record['resolution']='corroborated_'+label
                log['corroboration']='intent_and_code_vote'
                return answer
        record['resolution']='winning_cluster_matches_no_intent'
        return {'type':'abstain','reason':'Winning code cluster matches neither valid intent'}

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
        intent_payload={'question':question['question'],'as_of_date':question['as_of_date']}
        response=''
        for intent_attempt in range(2):
            try:
                response=call('intent',intent_payload)
                info=log['events'][-1].get('llm_info') or {}
                if info.get('finish_reason')=='length':
                    raise ValueError('Intent truncated')
                raw_intent=Intent.from_dict(json_response(response))
                log['intent_llm_raw']=raw_intent.to_dict()
                llm_intent=ground_intent(raw_intent,self.views,question['question'],question['as_of_date'],self.calendar)
                if intent_attempt:
                    log['intent_repair'].update(status='parsed')
                    log.pop('intent_error',None)
                break
            except ModelServerError:
                raise
            except Exception as exc:
                error=f'{type(exc).__name__}: {exc}'
                log['intent_error']=error
                # One bounded retry only for parse/grounding failures and only
                # while ample time remains for the normal fallback. Never delete
                # a non-empty entity/filter or replace the rule candidate.
                if intent_attempt:
                    log['intent_repair'].update(status='failed',final_error=error)
                    break
                if not isinstance(exc,ValueError) or time.monotonic()-start>self.time_budget-60:
                    break
                intent_payload={**intent_payload,'previous_intent':str(response)[:4000],
                                'validation_error':error,
                                'instruction':'Correct the intent JSON; retain every supported requested condition. Do not invent filters.'}
                log['intent_repair']={'attempted':True,'status':'retrying','initial_error':error}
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
        if self.intent_only:
            # Collection does not decide an answer or call code.  Keep both
            # candidates and validation evidence; gold is consulted offline.
            log['intent_collection_status']='observed'
            return None
        intents_agree=equivalent(rules_intent,llm_intent)
        if not intents_agree and self.no_verifier and (rules_intent is not None or llm_intent is not None):
            log['intent_choice']='code_vote'
            return self._vote_intent_disagreement(question,cls,call,log,start,rules_intent,llm_intent)
        if intents_agree:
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
        if self.fast_disagree=='code' and not equivalent(rules_intent,llm_intent):
            return self._arbitrate_disagreement(question,cls,call,log,start,rules_intent,llm_intent,answer)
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
                if self.code_vote and self.code_vote_fast_strict:
                    return {'type':'abstain','reason':'Fast answer did not receive an independent vote'}
                return {'type':'abstain','reason':'Suspicious metric has no independent confirmation'} if needs_confirmation else answer
            if self.code_vote and self.code_vote_fast_strict:
                # The fast result already participated as one labeled external vote.  Return the
                # unique winning cluster; do not apply the legacy post-vote fast preference again.
                if same_answer(answer,other): log['corroboration']='fast_and_code_vote'
                else: log['fast_code_conflict']={'fast':answer,'code_vote_winner':other}
                return other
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
        log = {'question': question, 'events': [], 'backend': type(self.llm).__name__, 'path': 'code',
               'code_vote_fast_strict':self.code_vote_fast_strict,
               'intent_rules':None, 'intent_llm':None,
               'views_report':self.views.report if self.views is not None else None}
        expanded=expand_shorthand(question['question'])
        if expanded!=question['question']:
            # Unambiguous shorthand (đh, cất hàng...) is expanded before any parser or model sees it.
            log['question_expanded']=expanded
            question={**question,'question':expanded}
        final, phase = {'type': 'abstain'}, 'context'
        try:
            cls = classify(question['question'])
            log['classification'] = cls
            context_no_examples = context_prompt(question, self.profiler.context(question['question'], include_structure=False), cls,
                                                 parse_time_expr(question['question'], question['as_of_date'], self.calendar))
            execution_catalog={}
            if (self.views is not None and all(self.views.valid(x) for x in ('orders','lines','order_identity'))
                    and not {'dm_orders','dm_lines','dm_sales'}&set(self.profiler.tables)):
                from .metrics import _facts
                facts=_facts(self.views)
                execution_catalog={'dm_orders':list(self.views.orders.columns)+['is_valid_sale'],
                    'dm_lines':list(self.views.lines.columns),
                    'dm_sales':list(facts.columns)+['is_valid_sale']+(['is_prescription'] if self.views.valid('prescription') else [])}
                context_no_examples+='\nAUDITED EXECUTION SQL/PANDAS TABLES:\n'+json.dumps(execution_catalog,ensure_ascii=False)
                context_no_examples+='\nSource flat sales tables restore continuation fields before execution. dm_sales joins lines to orders many:1; is_valid_sale excludes entire cancelled/returned orders. For exclusions keep nonmatching products; is_prescription is a boolean when listed.'
            if self._operational_catalog is None:
                from .operational_metrics import execution_views
                from .general_metrics import execution_views as general_views
                frames={};bindings={}
                for label,provider in (('operational',execution_views),('general',general_views)):
                    try:
                        prepared,details=provider(self.profiler.tables,self.views,self.profiler.meta.get('readme',''))
                        frames.update({name:frame for name,frame in prepared.items() if name not in self.profiler.tables})
                        bindings[label]=details
                    except Exception as exc:
                        bindings[label]={'status':'unavailable','error':f'{type(exc).__name__}: {exc}',
                            'fallback':'Inspect the raw source tables; do not infer absence or zero from a failed canonical binding.'}
                self._operational_catalog={'tables':{name:list(frame.columns) for name,frame in frames.items()},
                                           'bindings':bindings}
            if self._operational_catalog['tables']:
                context_no_examples+='\nAUDITED OPERATIONAL EXECUTION TABLES:\n'+json.dumps(self._operational_catalog,ensure_ascii=False)
                context_no_examples+='\nAvailable in tables[name] and SQL. dm_delivery_events is already distinct (order_id,delivery_sequence); filter delivery_date, COUNT(*) counts trips, not orders or item rows. dm_debt_invoices has original invoice total and canonical customer/status/payment/channel. dm_debt_receipts is one dated receipt per row. For snapshots filter invoices AND receipts through cutoff, aggregate receipts by order_id before LEFT JOIN, clip each invoice balance at zero, then group customer_key. Debt excludes cancellation/COD/marketplace but retains returns. Do not use is_valid_sale for debt. For cashflow payment_date must be strictly later than order_date. Never use final paid/balance fields for historical debt.'
                context_no_examples+='\nOnly when listed: dm_purchase_headers contains non-cancelled unique documents with header amount; dm_purchase_lines has sold purchase unit, qty, unit_price, line_amount (do not confuse it with header totals). dm_expenses includes every expense category. dm_inventory qty_base is at snapshot_date, not any other date. dm_lots qty_base is remaining stock with actual returns restored; cost_base is the original lot purchase cost per BASE unit. Filter qty_base>0 for expiry/valuation, expiry_date>=AS_OF for unexpired lots; expiry windows are inclusive through AS_OF+N days. Never multiply an original purchased lot quantity by cost when remaining quantity is requested. If bindings are unavailable inspect raw sources; do not assume absence or zero.'
            self._execution_table_names=set(self.profiler.tables)|set(execution_catalog)|set(self._operational_catalog['tables'])
            if isinstance(self.sandbox,Sandbox) and self.sandbox.execution_schema:
                self._execution_table_names=set(self.sandbox.execution_schema)
                actual={'table_names':list(self.sandbox.execution_schema),
                        'canonical_columns':{name:columns for name,columns in self.sandbox.execution_schema.items() if name.startswith('dm_')}}
                context_no_examples+='\nACTUAL SANDBOX TABLES (available at execution; takes precedence over proposed aliases; raw columns use focused schema above):\n'+json.dumps(actual,ensure_ascii=False)
                if self.sandbox.execution_report.get('warnings'):
                    context_no_examples+='\nEXECUTION PREPARATION WARNINGS:\n'+json.dumps(self.sandbox.execution_report['warnings'],ensure_ascii=False)
            context = context_no_examples+'\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'+json.dumps(examples_for(cls['tags']), ensure_ascii=False)
            log['context'] = context
            fast_context=json.dumps({'question':question['question'],'as_of_date':question['as_of_date'],
                'time_hints':parse_time_expr(question['question'],question['as_of_date'],self.calendar),
                'semantic':self.views.context() if self.views is not None else None,
                'mentions':self.profiler.find_mentions(question['question'])},ensure_ascii=False,default=str)
            log['fast_context']=fast_context
            structure_added=False
            def call(stage, payload, role='coder', n=1, sampling=None):
                nonlocal context, context_no_examples, structure_added
                if stage in ('probe','plan','code','verify') and not structure_added:
                    structure='\nMEASURED DATA STRUCTURE:\n'+json.dumps(self.profiler.structure_for(question['question']),ensure_ascii=False)
                    context+=structure
                    context_no_examples+=structure
                    log['context']=context
                    structure_added=True
                left = self.time_budget - (time.monotonic()-start)
                if left <= 0:
                    raise TimeoutError('Question time budget exhausted')
                event = {'stage': stage, 'role': role, 'payload': payload}
                if n>1: event['sample_count']=n
                if sampling: event['sampling']=sampling
                log['events'].append(event)
                begin = time.monotonic()
                try:
                    request_stage=stage
                    if stage=='code':
                        payload={**payload,'metric_rejections':log.get('intent_validation',{}),
                                 'fast_fallback':log.get('fast_fallback')}
                        event['payload']=payload
                    compact=stage in ('intent','intent_verify')
                    if stage=='normalize':
                        # Language-only task: no rulebook, schema or data context.
                        system='You rewrite Vietnamese shop-owner questions; you never answer them.'
                        user_prompt=TASKS[stage]+'\n'+json.dumps(payload,ensure_ascii=False)
                    elif stage=='select':
                        system='You audit candidate programs against the runtime rulebook. Return the requested JSON only.\n'+self.rulebook
                        user_prompt=TASKS[stage]+'\n'+json.dumps({'question':question['question'],
                            'as_of_date':question['as_of_date'],'readme':self.profiler.meta.get('readme','')[:6000],
                            'candidates':payload},ensure_ascii=False,default=str)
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
                        no_examples=stage=='code' and payload.get('route_family') in ('pandas_schema','sql_plan','decomposition')
                        chosen_context=fast_context if compact else context_no_examples if no_examples else context
                        task=TASKS[stage]
                        if stage=='code' and payload.get('route_family')=='sql_plan':
                            from .sql_route import SQL_TASK
                            request_stage='sql'
                            # No Python API/examples in the SQL generator's instructions.
                            system='RUNTIME RULEBOOK:\n'+self.rulebook+'\nYou generate DuckDB SELECT queries over supplied runtime tables.'
                            task=SQL_TASK
                            chosen_context=context_no_examples
                        if stage=='code' and payload.get('strategy_instruction'):
                            task+='\nINDEPENDENT STRATEGY: '+payload['strategy_instruction']
                        wire_payload=({k:v for k,v in payload.items() if k!='primitive_registry'}
                                      if request_stage=='sql' else payload)
                        user_prompt=(task+'\n'+chosen_context if stage=='intent' else chosen_context+'\n'+task)+'\n'+json.dumps(wire_payload,ensure_ascii=False)
                    # Keep optional interpretation/inspection from consuming the
                    # entire question deadline. Repair retains a larger code budget.
                    caps={'normalize':15,'intent':25,'intent_verify':20,'probe':20,'plan':60,'chase_plan':25,'select':25,'verify':45}
                    thinking_code=bool(payload.get('feedback')) or self.first_code_thinking
                    if sampling and 'thinking' in sampling: thinking_code=bool(sampling['thinking'])
                    cap=caps.get(stage,150 if thinking_code else 100)
                    if sampling and sampling.get('cap') is not None: cap=min(cap,float(sampling['cap']))
                    options={}
                    if isinstance(self.llm,LocalLLM):
                        if stage=='code':
                            options={'thinking':thinking_code,
                                     'reasoning_budget':4096 if min(left,cap)>=150 else 2048}
                        elif stage=='verify': options={'reasoning_budget':512}
                    if sampling:
                        options.update({k:v for k,v in sampling.items() if k in ('temperature','top_p','seed')})
                    event['request_timeout']=min(left,cap)
                    event['request_stage']=request_stage
                    if n>1:
                        if not hasattr(self.llm,'complete_n'):
                            fallback_options={k:v for k,v in options.items() if k in ('thinking','reasoning_budget')}
                            text=[self.llm.complete(role,system,user_prompt,stage=request_stage,timeout=min(left,cap),**fallback_options) for _ in range(n)]
                        else:
                            text=self.llm.complete_n(role,system,user_prompt,n,stage=request_stage,timeout=min(left,cap),**options)
                        event.update(response=text,llm_info=getattr(self.llm,'last_call_infos',lambda:None)())
                    else:
                        # A one-choice route still needs its configured seed/temperature. Repairs
                        # omit sampling keys and remain deterministic through complete().
                        sampled=hasattr(self.llm,'complete_n') and any(k in options for k in ('temperature','top_p','seed'))
                        if sampled:
                            text=self.llm.complete_n(role,system,user_prompt,1,stage=request_stage,
                                                     timeout=min(left,cap),**options)[0]
                            infos=getattr(self.llm,'last_call_infos',lambda:None)()
                            event.update(response=text,llm_info=infos[0] if infos else None)
                        else:
                            single_options={k:v for k,v in options.items() if k in ('thinking','reasoning_budget')}
                            text=self.llm.complete(role, system, user_prompt, stage=request_stage, timeout=min(left,cap),**single_options)
                            event.update(response=text, llm_info=getattr(self.llm, 'last_call_info', lambda: None)())
                    return text
                except Exception as exc:
                    event['error'] = f'{type(exc).__name__}: {exc}'
                    if isinstance(self.llm,LocalLLM):
                        event['llm_info']=self.llm.last_call_info()
                    raise
                finally:
                    event['seconds'] = round(time.monotonic()-begin, 3)
            phase = 'fast'
            # New metric families normally require code corroboration.  A small subset may
            # bypass generation only when its evidence carries a versioned deterministic
            # contract (exact entity, audited canonical views and full rule/coverage checks).
            from .candidate_metrics import propose_all
            extension,declines=None,[]
            if self.intent_only:
                log['path']='intent_only'
                self._fast_path(question,cls,call,log,start)
                log.setdefault('intent_collection_status','not_applicable')
                fast={'type':'abstain','reason':'Intent collection only; not a prediction'}
            elif self.code_only:
                extension,declines=None,[]
                log['code_only']=True
            else:
                extension,declines=propose_all(question,self.views,self.profiler.tables,self.rulebook,self.calendar,
                                              self.profiler.meta.get('readme',''))
            if declines:log['metric_rejections']=declines
            if self.intent_only:
                pass
            elif extension is not None and extension[1].get('release_direct'):
                candidate,evidence=extension
                log.update(path='extended_fast',fast_answer=candidate,extended_fast=evidence,
                           fast_independent_intents_agree=True,
                           corroboration='deterministic_metric_contract')
                fast=candidate
            elif extension is not None and self.code_vote:
                candidate,evidence=extension
                log.update(path='fast+code',fast_answer=candidate,extended_fast=evidence,
                           fast_disagree={'selected':candidate,'candidates':{'extended':candidate},'mode':'extended_corroboration'})
                voted=self._code_path(question,cls,call,log,start,independent_answer=candidate)
                fast=candidate if voted.get('type')!='abstain' and same_answer(candidate,voted) else {
                    'type':'abstain','reason':'Extended metric lacks code-vote corroboration'}
            else:
                # None from the fast path means "not chosen"; it is never a prediction.
                fast = None if self.code_only else self._fast_path(question,cls,call,log,start)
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

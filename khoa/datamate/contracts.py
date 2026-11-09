"""Stage-specific strict contracts; local validation also enforces length limits."""
ISSUES = {'type': 'array', 'items': {'type': 'string', 'maxLength': 200}, 'maxItems': 2}
from .probes import PROBE_SCHEMA
from .debt_binding import BIND_SCHEMA
from .compute_plan import COMPUTE_PLAN_SCHEMA
from .sql_route import SQL_SCHEMA
CLAIM_CHECK={'type':'object','properties':{
    'step_id':{'type':'string','maxLength':20},
    'status':{'type':'string','enum':['supported','contradicted','unverified']},
    'evidence_refs':{'type':'array','items':{'type':'string','maxLength':40},'maxItems':8},
    'issue':{'type':['string','null'],'maxLength':200},
},'required':['step_id','status','evidence_refs','issue'],'additionalProperties':False}
SCHEMAS = {
    'sql': SQL_SCHEMA,
    'chase_plan': {'type':'object','properties':{
        'steps':{'type':'array','items':{'type':'string'},'maxItems':6},
        'checks':{'type':'array','items':{'type':'string'},'maxItems':4},
        'example':{'type':'string'}},
        'required':['steps','checks','example'],'additionalProperties':False},
    'bind': BIND_SCHEMA,
    'plan': COMPUTE_PLAN_SCHEMA,
    'probe': PROBE_SCHEMA,
    'verify': {'type': 'object', 'properties': {
        'issues': ISSUES, 'verdict': {'type': 'string', 'enum': ['ok', 'fix']},
        'confidence': {'type': 'number', 'minimum': 0, 'maximum': 1},
        'claim_checks':{'type':'array','items':CLAIM_CHECK,'maxItems':12}},
        'required': ['issues', 'verdict', 'confidence'], 'additionalProperties': False},
    'select': {'type': 'object', 'properties': {
        'choice': {'type': 'string', 'enum': ['A', 'B', 'none']}, 'issues': ISSUES},
        'required': ['choice', 'issues'], 'additionalProperties': False},
}


def contract_instruction(stage):
    if stage=='sql':
        return 'Return ONLY JSON with query,type,rounding,reason. query is one DuckDB SELECT/WITH query. No Python or computed answer.'
    if stage=='chase_plan':
        return 'Return the requested JSON plan only. Use runtime schema and rulebook. Never output a final answer or executable code.'
    if stage=='bind':
        return 'Return ONLY the debt binding JSON schema, no Python/SQL or numeric answer. Use only IDs from reference_catalog. Choose tool=none when runtime evidence or requested reduction is unsupported; filler fields are ignored for a decline. This replaces the first code attempt.'
    if stage=='probe':
        return 'Return only the requested read-only probe plan JSON. At most three checks, or checks: [] if evidence is sufficient. No Python, SQL, answer or filesystem actions.'
    if stage=='plan':
        return ('Return only compute-plan/1 JSON. Use exact runtime table/column names. Every step has a testable claim; '
                'checked_tool steps name a primitive from primitive_registry. A plan is a hypothesis, never a numeric answer or code.')
    if stage=='normalize':
        return 'Return only {"question": "<rewritten question>"}. Rewrite, never answer or explain.'
    if stage=='intent':
        return 'Interpret the question as an Intent JSON only; do not compute an answer. Choose metric=unsupported when ANY operation, ranking basis, filter or denominator cannot be represented exactly. Do not approximate it with revenue. Other required fields may use schema-valid filler for unsupported. Preserve all dates and ordered outputs.'
    if stage in SCHEMAS:
        return ('CURRENT ROLE: audit only. Return exactly the requested review JSON schema. '
                'Do not return type/answer or Python. At most 2 issues, each one sentence, '
                'at most 200 characters. No extended discussion.')
    if stage in ('code', 'candidate_b'):
        return ('CURRENT ROLE: write executable Python using real tables; never recreate sample DataFrames. '
                'Begin with # PLAN: and at most 6 comment lines. Use P.* for dates and valid_orders/'
                'count_orders for status/order rules. Print compact evidence, call answer() or unanswerable().')
    return ''


def validate_review(stage, value):
    allowed=set(SCHEMAS[stage].get('properties',{})); required=set(SCHEMAS[stage]['required'])
    if not isinstance(value, dict) or not required.issubset(value) or not set(value).issubset(allowed):
        raise ValueError(f'{stage}: invalid fields')
    issues = value['issues']
    if not isinstance(issues, list) or len(issues) > 2 or any(not isinstance(x, str) or len(x) > 200 for x in issues):
        raise ValueError('At most 2 issues, each a string <=200 characters')
    if stage == 'verify':
        confidence = value['confidence']
        if value['verdict'] not in ('ok', 'fix') or isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise ValueError('Invalid verifier verdict/confidence')
        if value['verdict']=='ok' and issues:
            raise ValueError('ok cannot contain unresolved material issues')
        checks=value.get('claim_checks',[])
        if not isinstance(checks,list) or len(checks)>12:
            raise ValueError('Invalid claim checks')
        for check in checks:
            if (not isinstance(check,dict) or set(check)!=set(CLAIM_CHECK['required']) or
                    check['status'] not in ('supported','contradicted','unverified') or
                    not isinstance(check['evidence_refs'],list) or len(check['evidence_refs'])>8 or
                    any(not isinstance(x,str) or len(x)>40 for x in check['evidence_refs']) or
                    (check['issue'] is not None and (not isinstance(check['issue'],str) or len(check['issue'])>200))):
                raise ValueError('Invalid claim check entry')
    elif value['choice'] not in (('rules','llm','none') if stage=='intent_verify' else ('A','B','none')):
        raise ValueError('Invalid selector choice')
    if stage=='intent_verify':
        for candidate in ('rules','llm'):
            problems=value[candidate+'_issues']
            if not isinstance(problems,list) or len(problems)>2 or any(not isinstance(p,str) or len(p)>200 for p in problems):
                raise ValueError('Invalid candidate-specific issues')
        if value['choice']!='none' and value[value['choice']+'_issues']:
            raise ValueError('Selector chose a candidate with unresolved material issues')
    return value

from .metrics import METRICS,OPERATIONS,FILTERS,Intent

PERIOD_SCHEMA={'type':'object','properties':{'start':{'type':'string'},'end':{'type':'string'}},
               'required':['start','end'],'additionalProperties':False}
FILTER_SCHEMA={'type':'object','properties':{name:{'type':'string'} for name in FILTERS},'additionalProperties':False}
# These are API values, not business-specific data labels.
FILTER_SCHEMA['properties']['shift']={'type':'string','enum':['morning','afternoon']}
SCHEMAS['intent']={
    'type':'object','properties':{
        'metric':{'type':'string','enum':list(METRICS)},'period':PERIOD_SCHEMA,
        'compare_to':{'anyOf':[PERIOD_SCHEMA,{'type':'null'}]},
        'filters':FILTER_SCHEMA,'k':{'type':'integer','minimum':1,'maximum':100},
        'rank_by':{'type':'string','enum':['quantity','revenue','orders']},
        'unit':{'anyOf':[{'type':'string'},{'type':'null'}]},
        'output_type':{'type':'string','enum':['number','percent','string','date','boolean','list','table']},
        'operation':{'type':'string','enum':list(OPERATIONS)},
        'periods':{'type':'array','items':PERIOD_SCHEMA},
        'threshold':{'anyOf':[{'type':'number'},{'type':'null'}]},
        'threshold_op':{'type':'string','enum':['ge','gt','le','lt','eq']},
        'splits':{'type':'array','items':FILTER_SCHEMA},
        'compare_filters':FILTER_SCHEMA,
    },'required':list(Intent.__dataclass_fields__),'additionalProperties':False}
SCHEMAS['intent_verify']={
    'type':'object','properties':{'rules_issues':ISSUES,'llm_issues':ISSUES,
                                'choice':{'type':'string','enum':['rules','llm','none']},'issues':ISSUES},
    'required':['rules_issues','llm_issues','choice','issues'],'additionalProperties':False}
SCHEMAS['normalize']={
    'type':'object','properties':{'question':{'type':'string','maxLength':500}},
    'required':['question'],'additionalProperties':False}

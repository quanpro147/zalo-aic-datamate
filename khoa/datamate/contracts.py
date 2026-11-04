"""Stage-specific strict contracts; local validation also enforces length limits."""
ISSUES = {'type': 'array', 'items': {'type': 'string', 'maxLength': 200}, 'maxItems': 2}
from .probes import PROBE_SCHEMA
from .debt_binding import BIND_SCHEMA
SCHEMAS = {
    'bind': BIND_SCHEMA,
    'probe': PROBE_SCHEMA,
    'verify': {'type': 'object', 'properties': {
        'verdict': {'type': 'string', 'enum': ['ok', 'fix']},
        'issues': ISSUES, 'confidence': {'type': 'number', 'minimum': 0, 'maximum': 1}},
        'required': ['verdict', 'issues', 'confidence'], 'additionalProperties': False},
    'select': {'type': 'object', 'properties': {
        'choice': {'type': 'string', 'enum': ['A', 'B', 'none']}, 'issues': ISSUES},
        'required': ['choice', 'issues'], 'additionalProperties': False},
}


def contract_instruction(stage):
    if stage=='bind':
        return 'Return ONLY the debt binding JSON schema, no Python/SQL or numeric answer. Use only IDs from reference_catalog. Choose tool=none when runtime evidence or requested reduction is unsupported; filler fields are ignored for a decline. This replaces the first code attempt.'
    if stage=='probe':
        return 'Return only the requested read-only probe plan JSON. At most three checks, or checks: [] if evidence is sufficient. No Python, SQL, answer or filesystem actions.'
    if stage=='normalize':
        return 'Return only {"question": "<rewritten question>"}. Rewrite, never answer or explain.'
    if stage=='intent':
        return 'Interpret the question as an Intent JSON only; do not compute or output an answer. Use concrete dates from time_hints and canonical entity values. Omit unused filters, use null for unused comparison/unit/threshold.'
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
    if not isinstance(value, dict) or set(value) != set(SCHEMAS[stage]['required']):
        raise ValueError(f'{stage}: invalid fields')
    issues = value['issues']
    if not isinstance(issues, list) or len(issues) > 2 or any(not isinstance(x, str) or len(x) > 200 for x in issues):
        raise ValueError('At most 2 issues, each a string <=200 characters')
    if stage == 'verify':
        confidence = value['confidence']
        if value['verdict'] not in ('ok', 'fix') or isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise ValueError('Invalid verifier verdict/confidence')
    elif value['choice'] not in (('rules','llm','none') if stage=='intent_verify' else ('A','B','none')):
        raise ValueError('Invalid selector choice')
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
    },'required':list(Intent.__dataclass_fields__),'additionalProperties':False}
SCHEMAS['intent_verify']={
    'type':'object','properties':{'choice':{'type':'string','enum':['rules','llm','none']},'issues':ISSUES},
    'required':['choice','issues'],'additionalProperties':False}
SCHEMAS['normalize']={
    'type':'object','properties':{'question':{'type':'string','maxLength':500}},
    'required':['question'],'additionalProperties':False}

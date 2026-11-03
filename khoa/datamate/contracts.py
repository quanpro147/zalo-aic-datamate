"""Stage-specific output contracts, separate from final answer formatting."""

ISSUES={'type':'array','items':{'type':'string'},'maxItems':3}
SCHEMAS={
    'plan_verify':{'type':'object','properties':{'ok':{'type':'boolean'},'issues':ISSUES},
                   'required':['ok','issues'],'additionalProperties':False},
    'verify':{'type':'object','properties':{'verdict':{'type':'string','enum':['ok','fix']},
               'issues':ISSUES,'confidence':{'type':'number','minimum':0,'maximum':1}},
               'required':['verdict','issues','confidence'],'additionalProperties':False},
    'select':{'type':'object','properties':{'choice':{'type':'string','enum':['A','B','none']},'issues':ISSUES},
              'required':['choice','issues'],'additionalProperties':False},
}


def contract_instruction(stage):
    if stage in SCHEMAS:
        return ('CURRENT ROLE: audit only. Return exactly the requested review JSON schema. '
                'Do not return a final answer object with type/answer. Do not write Python. '
                'Use at most 3 short, concrete issues; do not debate alternatives. '
                'An unanswerable result is reviewed with the same verdict/confidence fields.')
    if stage in ('code','candidate_b'):
        return ('CURRENT ROLE: write executable Python using existing tables. Never recreate DataFrames '
                'from profile sample rows. Do not output a JSON answer in place of code. '
                'Call answer(...) or unanswerable(...). Keep comments short; print compact evidence.')
    return ''


def validate_review(stage, value):
    required=SCHEMAS[stage]['required']
    if set(value)!=set(required): raise ValueError(f'{stage}: expected fields {required}, got {list(value)}')
    if not isinstance(value['issues'],list) or not all(isinstance(x,str) for x in value['issues']):
        raise ValueError('Review issues must be a list of strings')
    if stage=='plan_verify' and not isinstance(value['ok'],bool): raise ValueError('Plan ok must be boolean')
    if stage=='verify':
        confidence=value['confidence']
        if value['verdict'] not in ('ok','fix') or isinstance(confidence,bool) or not isinstance(confidence,(int,float)) or not 0<=confidence<=1:
            raise ValueError('Invalid verifier verdict/confidence')
    if stage=='select' and value['choice'] not in ('A','B','none'): raise ValueError('Invalid selector choice')
    return value

"""Question-specific typed computation plans validated against a business manifest."""
from __future__ import annotations

from .tool_specs import TOOL_SPECS, ToolContractError


PLAN_VERSION='compute-plan/1'
VALUE={'type':['string','number','boolean','null']}
INPUT={'type':'object','properties':{
    'alias':{'type':'string','pattern':'^[A-Za-z][A-Za-z0-9_]{0,31}$'},
    'table':{'type':'string','minLength':1,'maxLength':160},
    'grain':{'type':'array','items':{'type':'string','minLength':1,'maxLength':160},'maxItems':8},
},'required':['alias','table','grain'],'additionalProperties':False}
FILTER={'type':'object','properties':{
    'input':{'type':'string'},'column':{'type':'string'},
    'op':{'type':'string','enum':['eq','ne','in','not_in','gt','ge','lt','le','between','contains']},
    'values':{'type':'array','items':VALUE,'minItems':1,'maxItems':40},
    'basis':{'type':'string','maxLength':240},
},'required':['input','column','op','values','basis'],'additionalProperties':False}
JOIN={'type':'object','properties':{
    'left':{'type':'string'},'right':{'type':'string'},
    'left_on':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':8},
    'right_on':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':8},
    'cardinality':{'type':'string','enum':['1:1','m:1','1:m','unknown']},
    'require_left_coverage':{'type':'boolean'},
},'required':['left','right','left_on','right_on','cardinality','require_left_coverage'],'additionalProperties':False}
STEP={'type':'object','properties':{
    'id':{'type':'string','pattern':'^S[1-9][0-9]?$'},
    'op':{'type':'string','enum':['filter','join','derive','group','aggregate','sort','limit','checked_tool','format']},
    'inputs':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':6},
    'output':{'type':'string','pattern':'^[A-Za-z][A-Za-z0-9_]{0,31}$'},
    'columns':{'type':'array','items':{'type':'string'},'maxItems':12},
    'primitive':{'type':['string','null']},
    'claim':{'type':'string','minLength':1,'maxLength':240},
},'required':['id','op','inputs','output','columns','primitive','claim'],'additionalProperties':False}
COMPUTE_PLAN_SCHEMA={'type':'object','properties':{
    'version':{'type':'string','enum':[PLAN_VERSION]},
    'objective':{'type':'string','minLength':1,'maxLength':300},
    'inputs':{'type':'array','items':INPUT,'minItems':1,'maxItems':8},
    'filters':{'type':'array','items':FILTER,'maxItems':12},
    'joins':{'type':'array','items':JOIN,'maxItems':8},
    'steps':{'type':'array','items':STEP,'minItems':1,'maxItems':12},
    'output':{'type':'object','properties':{
        'type':{'type':'string','enum':['number','percent','string','date','boolean','list','table','unanswerable']},
        'source':{'type':'string'},
    },'required':['type','source'],'additionalProperties':False},
    'uncertainties':{'type':'array','items':{'type':'string','maxLength':240},'maxItems':4},
},'required':['version','objective','inputs','filters','joins','steps','output','uncertainties'],
   'additionalProperties':False}


def validate_compute_plan(plan, tables):
    """Strict local validation; a valid plan is not proof its interpretation is correct."""
    required=set(COMPUTE_PLAN_SCHEMA['required'])
    if not isinstance(plan,dict) or set(plan)!=required or plan.get('version')!=PLAN_VERSION:
        raise ToolContractError('Invalid compute plan fields/version')
    if (not isinstance(plan.get('objective'),str) or not plan['objective'].strip() or
            not isinstance(plan.get('inputs'),list) or not 1<=len(plan['inputs'])<=8 or
            not isinstance(plan.get('filters'),list) or len(plan['filters'])>12 or
            not isinstance(plan.get('joins'),list) or len(plan['joins'])>8 or
            not isinstance(plan.get('steps'),list) or not 1<=len(plan['steps'])<=12 or
            not isinstance(plan.get('uncertainties'),list) or len(plan['uncertainties'])>4 or
            not isinstance(plan.get('output'),dict) or set(plan['output'])!={'type','source'}):
        raise ToolContractError('Invalid compute plan container types/limits')
    aliases={}; errors=[]
    for item in plan.get('inputs',[]):
        if not isinstance(item,dict) or set(item)!=set(INPUT['required']): errors.append('invalid input entry'); continue
        alias,table=item.get('alias'),item.get('table')
        if alias in aliases: errors.append('duplicate input alias '+repr(alias))
        if table not in tables: errors.append('unknown table '+repr(table)); continue
        aliases[alias]=table
        missing=[c for c in item.get('grain',[]) if c not in tables[table].columns]
        if missing: errors.append(f'unknown grain columns for {alias}: {missing}')
    for item in plan.get('filters',[]):
        if not isinstance(item,dict) or set(item)!=set(FILTER['required']):
            errors.append('invalid filter entry'); continue
        alias=item.get('input') if isinstance(item,dict) else None; table=aliases.get(alias)
        if table is None: errors.append('filter has unknown input '+repr(alias))
        elif item.get('column') not in tables[table].columns: errors.append('filter has unknown column '+repr(item.get('column')))
        values=item.get('values',[]) if isinstance(item,dict) else []
        if item.get('op')=='between' and len(values)!=2: errors.append('between filter requires two values')
        if item.get('op') not in ('in','not_in','between') and len(values)!=1: errors.append('scalar filter requires one value')
    for join in plan.get('joins',[]):
        if not isinstance(join,dict) or set(join)!=set(JOIN['required']):
            errors.append('invalid join entry'); continue
        left,right=aliases.get(join.get('left')),aliases.get(join.get('right'))
        if left is None or right is None: errors.append('join has unknown input'); continue
        lo,ro=join.get('left_on',[]),join.get('right_on',[])
        if not lo or len(lo)!=len(ro): errors.append('join key lengths differ')
        if any(c not in tables[left].columns for c in lo): errors.append('join has unknown left column')
        if any(c not in tables[right].columns for c in ro): errors.append('join has unknown right column')
    available=set(aliases); step_ids=set()
    for step in plan.get('steps',[]):
        if not isinstance(step,dict) or set(step)!=set(STEP['required']): errors.append('invalid step entry'); continue
        if step['id'] in step_ids: errors.append('duplicate step ID '+step['id'])
        missing=[x for x in step['inputs'] if x not in available]
        if missing: errors.append(f"{step['id']} references unavailable inputs {missing}")
        primitive=step.get('primitive')
        if step['op']=='checked_tool' and primitive not in TOOL_SPECS: errors.append('unknown checked primitive '+repr(primitive))
        if step['op']!='checked_tool' and primitive is not None: errors.append('primitive only allowed for checked_tool steps')
        step_ids.add(step['id']); available.add(step['output'])
    if plan.get('output',{}).get('source') not in available:
        errors.append('output source is unavailable')
    if plan['output'].get('type') not in ('number','percent','string','date','boolean','list','table','unanswerable'):
        errors.append('invalid output type')
    if errors: raise ToolContractError('; '.join(dict.fromkeys(errors)))
    return plan


def unavailable_plan(reason):
    return {'status':'unavailable','version':PLAN_VERSION,'reason':str(reason)[:500]}


def evidence_bundle(plan, execution):
    """Bind plan claims to concrete runtime evidence for the verifier."""
    if not isinstance(plan,dict) or plan.get('version')!=PLAN_VERSION:
        return unavailable_plan('No validated structured plan')
    audits=execution.get('tool_audit',[]) or []
    facts=(execution.get('independent_evidence') or {}).get('facts',[]) or []
    traces=execution.get('helper_trace',[]) or []
    claims=[]
    for step in plan.get('steps',[]):
        primitive=step.get('primitive')
        matched=[{'index':i,'tool':a.get('tool'),'primitive_id':a.get('primitive_id'),
                  'version':a.get('primitive_version'),'status':a.get('status')}
                 for i,a in enumerate(audits) if primitive and a.get('tool')==primitive]
        claims.append({'step_id':step['id'],'claim':step['claim'],'op':step['op'],
                       'primitive':primitive,'tool_audit_refs':matched,
                       'status':'supported' if matched and all(x['status']=='passed' for x in matched)
                                else ('unchecked' if not primitive else 'missing_or_failed')})
    return {'status':'available','plan_version':PLAN_VERSION,'objective':plan['objective'],
            'output_claim':plan['output'],'claims':claims,
            'cpu_fact_ids':[f.get('id') for f in facts if f.get('id')],
            'helper_trace_count':len(traces),'tool_audit_count':len(audits),
            'uncertainties':plan.get('uncertainties',[]),
            'warning':'Supported means the named runtime contract passed; it does not prove the plan matches user intent.'}


def validate_claim_checks(review, plan, execution, code):
    """Require one evidence-grounded verifier assessment per typed plan step."""
    if not isinstance(plan,dict) or plan.get('version')!=PLAN_VERSION:
        return review
    checks=review.get('claim_checks')
    expected=[s['id'] for s in plan['steps']]
    if not isinstance(checks,list) or [c.get('step_id') for c in checks if isinstance(c,dict)]!=expected:
        raise ValueError('Verifier must check every compute-plan step once and in order')
    evidence=execution.get('independent_evidence') or {}
    allowed={f.get('id') for f in evidence.get('facts',[]) if f.get('id')}
    allowed|={f'T{i}' for i in range(1,len(execution.get('tool_audit',[]) or [])+1)}
    allowed|={f'H{i}' for i in range(1,len(execution.get('helper_trace',[]) or [])+1)}
    allowed|={f'L{i}' for i in range(1,len(str(code).splitlines())+1)}
    for check in checks:
        unknown=[ref for ref in check['evidence_refs'] if ref not in allowed]
        if unknown: raise ValueError('Verifier cited unknown evidence refs '+repr(unknown))
        if check['status']=='contradicted' and (not check['evidence_refs'] or not check['issue']):
            raise ValueError('Contradicted claim needs concrete evidence and an issue')
        if check['status']=='supported' and not check['evidence_refs']:
            raise ValueError('Supported claim needs concrete evidence refs')
    if any(c['status']=='contradicted' for c in checks) and review['verdict']!='fix':
        raise ValueError('A contradicted plan claim requires verdict fix')
    return review

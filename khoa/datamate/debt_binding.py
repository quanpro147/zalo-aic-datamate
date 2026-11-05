"""Bounded debt-only dispatch. References prove provenance, not semantic truth."""
import json
from itertools import combinations

import pandas as pd

from .data_context import key_stats, join_stats
from .tool_specs import ToolContractError, bind_call, binding_fields, object_schema, normalize, RULE, DATE


VALUE={'type':['string','number','boolean','null']}
REFERENCE_ID={'type':'string','pattern':'^[RMQ][0-9]{3}$'}
FILTER_OPS=('eq','ne','in','not_in','gt','ge','lt','le','date_between')
FILTER=object_schema({'input':{'type':'string','enum':['headers','payments']},
    'column':{'type':'string','minLength':1,'maxLength':160},
    'op':{'type':'string','enum':list(FILTER_OPS)},
    'values':{'type':'array','items':VALUE,'minItems':1,'maxItems':40}, 'reference':REFERENCE_ID})
REDUCE=object_schema({'op':{'type':'string','enum':['sum','count_positive','group_sum']},
    'group_by':{'type':['string','null']}, 'label':{'type':['string','null']}, 'positive_only':{'type':'boolean'}})
FIELDS=binding_fields('debt')
PARAM_PROPERTIES=dict(FIELDS['params']['properties'])
PARAM_PROPERTIES['rule']=REFERENCE_ID
WIRE_PARAMS=object_schema(PARAM_PROPERTIES)
BIND_SCHEMA=object_schema({'tool':{'type':'string','enum':['debt','none']},
    'inputs':{'anyOf':[FIELDS['inputs'],{'type':'null'}]},
    'params':{'anyOf':[WIRE_PARAMS,{'type':'null'}]},
    'filters':{'type':'array','items':FILTER,'maxItems':8},
    # vLLM's guided-decoding grammar does not implement JSON Schema uniqueItems.
    # Distinctness remains enforced by validate_binding() after decoding.
    'evidence':{'anyOf':[{'type':'array','items':REFERENCE_ID,'maxItems':8},{'type':'null'}]},
    'reduce':{'anyOf':[REDUCE,{'type':'null'}]},
    'output_type':{'type':'string','enum':['number','table']},
    'reason':{'type':'string','maxLength':300}})


def eligibility(tables, classification, meta=None):
    """Invite a binding only for measured header/journal candidates; no table-name routing."""
    if 'debt' not in classification.get('tags',[]) and classification.get('category')!='debt':
        return {'status':'not_eligible','reason':'Not a debt question'}
    candidates=[]
    def usable(df):
        dates=[c for c in df if pd.api.types.is_datetime64_any_dtype(df[c])]
        amounts=[c for c in df if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
        return dates,amounts
    keys={}
    for name,df in tables.items():
        cols=sorted(c for c in df if not pd.api.types.is_datetime64_any_dtype(df[c]))[:12]
        singles=[key_stats(df,[c]) for c in cols]
        unique=[s['columns'] for s in singles if s['unique_nonnull']]
        if not unique:
            unique=[list(pair) for pair in combinations(cols[:8],2) if key_stats(df,pair)['unique_nonnull']][:3]
        keys[name]=(cols,unique)
    for hn,h in tables.items():
        dates,amounts=usable(h)
        singles=[k[0] for k in keys[hn][1] if len(k)==1]
        if not dates or not amounts or not singles: continue
        for pn,p in tables.items():
            if pn==hn: continue
            pdays,pamount=usable(p)
            if not pdays or not pamount or not keys[pn][1]: continue
            for hk in singles:
                for pk in keys[pn][0]:
                    stats=join_stats(p,h,[pk],[hk])
                    if stats['matched_left_rows'] and not stats['unmatched_left_nonnull_rows'] and not stats['left_null_rows']:
                        candidates.append({'headers':hn,'payments':pn,'order_key':hk,'payment_order':pk,
                            'header_dates':dates[:3],'header_amounts':amounts[:4],
                            'payment_dates':pdays[:3],'payment_amounts':pamount[:4]})
                        if len(candidates)==8:
                            return {'status':'eligible','candidates':candidates,'note':'Structural hypotheses only; semantics need runtime evidence.'}
    return {'status':'eligible','candidates':candidates,'note':'Structural hypotheses only; semantics need runtime evidence.'} if candidates else {
        'status':'not_eligible','reason':'No measured unique-header / dated-payment candidates'}


def reference_catalog(rulebook, readme, question):
    """Stable local IDs for exact runtime lines; IDs are provenance, not semantic truth."""
    result={}
    for prefix,source,text in [('R','rulebook',rulebook),('M','readme',readme),('Q','question',question)]:
        lines=[line.strip() for line in str(text or '').splitlines() if line.strip()]
        if prefix=='Q' and not lines and question: lines=[str(question).strip()]
        for index,line in enumerate(lines,1):
            result[f'{prefix}{index:03d}']={'source':source,'text':line}
    return result


def _reference(ref, catalog, errors, label, *, domain=False):
    item=catalog.get(ref) if isinstance(ref,str) else None
    if item is None:
        errors.append(label+': unknown reference ID '+repr(ref)); return None
    if domain and item['source']=='question':
        errors.append(label+': domain policy must reference rulebook/readme, not question'); return None
    text=item['text']
    if domain:
        try: return normalize(RULE,text,{},text)
        except (ValueError,TypeError) as exc:
            errors.append(label+': '+str(exc)); return None
    return text


def validate_binding(plan, tables, rulebook, readme, question, as_of):
    """Collect errors before execution; do not require a filter value to occur in the data."""
    errors=[]
    required=set(BIND_SCHEMA['required'])
    if not isinstance(plan,dict) or set(plan)!=required:
        raise ToolContractError('Invalid binding fields')
    # A decline is a decision, not a malformed dispatch. Ignore filler fields emitted by the
    # constrained decoder so an unsupported debt question still keeps its ordinary code turn.
    if plan['tool']=='none': return None
    if plan['tool']!='debt': raise ToolContractError('Only debt dispatch is enabled')
    catalog=reference_catalog(rulebook,readme,question)
    inputs=plan['inputs']; params=plan['params']; frames={}
    if not isinstance(inputs,dict) or set(inputs)!={'headers','payments'}:
        errors.append('inputs must map headers and payments to table names')
    else:
        for name,table in inputs.items():
            if not isinstance(table,str) or table not in tables: errors.append('Unknown input table '+str(table))
            else: frames[name]=tables[table]
        if inputs['headers']==inputs['payments']: errors.append('Headers and payments must be separate tables')
    bound=None
    if not isinstance(params,dict) or set(params)!=set(FIELDS['params']['required']): errors.append('params must have exactly the debt scalar fields')
    else:
        resolved=dict(params)
        resolved['rule']=_reference(params.get('rule'),catalog,errors,'params.rule',domain=True)
        if resolved['rule'] is not None:
            try: bound=bind_call('debt',[],{**frames,**resolved},runtime_text=rulebook+'\n'+readme)
            except ToolContractError as exc: errors.append(str(exc))
    evidence=plan['evidence']
    if evidence is not None:
        if not isinstance(evidence,list) or len(evidence)>8 or len(evidence)!=len(set(evidence)):
            errors.append('evidence must be null or up to eight distinct reference IDs')
        else:
            for ref in evidence: _reference(ref,catalog,errors,'evidence')
    filters=plan['filters']
    if not isinstance(filters,list) or len(filters)>8: errors.append('At most eight structured filters')
    else:
        for f in filters:
            if not isinstance(f,dict) or set(f)!=set(FILTER['required']):
                errors.append('Invalid filter fields'); continue
            frame=frames.get(f['input']) if isinstance(f['input'],str) else None
            if frame is None or not isinstance(f['column'],str) or f['column'] not in frame:
                errors.append('Unknown filter input/column')
            op,values=f['op'],f['values']
            if op not in FILTER_OPS: errors.append('Unknown filter operation')
            if not isinstance(values,list) or not 1<=len(values)<=40 or any(type(v) not in (str,int,float,bool,type(None)) for v in values):
                errors.append('Invalid filter values')
            elif op=='date_between' and len(values)!=2: errors.append('date_between requires two dates')
            elif op not in ('in','not_in','date_between') and len(values)!=1: errors.append('Scalar filter requires one value')
            _reference(f['reference'],catalog,errors,'filter')
    reduction=plan['reduce']
    if not isinstance(reduction,dict) or set(reduction)!=set(REDUCE['required']): errors.append('Unsupported reduction')
    else:
        op=reduction['op']
        if op not in ('sum','count_positive','group_sum') or type(reduction['positive_only']) is not bool:
            errors.append('Unsupported reduction operation/policy')
        h=frames.get('headers')
        if op=='group_sum':
            for key in ('group_by','label'):
                col=reduction[key]
                if h is None or not isinstance(col,str) or col not in h: errors.append('Unknown reduction '+key)
            if plan['output_type']!='table': errors.append('group_sum requires table output')
            if reduction['label']=='balance': errors.append('Display label conflicts with computed balance column')
        elif reduction['group_by'] is not None or reduction['label'] is not None or plan['output_type']!='number':
            errors.append('Scalar reductions require null group/label and number output')
    if not isinstance(plan['reason'],str) or len(plan['reason'])>300: errors.append('Invalid binding reason')
    if bound:
        try:
            if bound['cutoff']>pd.Timestamp(as_of).normalize(): errors.append('Debt cutoff exceeds as_of')
        except (ValueError,TypeError): errors.append('Invalid as_of date')
    if errors: raise ToolContractError('\n'.join(errors))
    return bound


def _filter(df, spec):
    column,op,values=spec['column'],spec['op'],spec['values']; series=df[column]
    if op=='date_between':
        days=pd.to_datetime(series,errors='raise').dt.normalize()
        start,end=[normalize(DATE,v,{}) for v in values]
        if pd.isna(start) or pd.isna(end) or start.tz or end.tz or start>end:
            raise ToolContractError('Invalid filter date interval')
        mask=(days>=start)&(days<=end)
    elif op in ('in','not_in'):
        mask=series.isin(values)
        if op=='not_in': mask=~mask
    else:
        value=values[0]
        operations={'eq':series.eq,'ne':series.ne,'gt':series.gt,'ge':series.ge,'lt':series.lt,'le':series.le}
        mask=operations[op](value)
    return df.loc[mask.fillna(False)].copy()


def dispatch(tables, plan, tools, as_of, rulebook, readme, question):
    """Called inside a fresh sandbox. No BOUND frame crosses process/attempt boundaries."""
    bound=validate_binding(plan,tables,rulebook,readme,question,as_of)
    if bound is None: raise ToolContractError('Binding declined')
    for name in ('headers','payments'): bound[name]=bound[name].copy()
    filter_audit=[]
    for spec in plan['filters']:
        name=spec['input']; before=len(bound[name]); bound[name]=_filter(bound[name],spec)
        filter_audit.append({'input':name,'column':spec['column'],'op':spec['op'],
                             'rows_before':before,'rows_after':len(bound[name]),'reference':spec['reference']})
    result=tools.debt(**bound)
    tools.audit[-1].update(binding={'inputs':plan['inputs'],'params':plan['params'],'evidence':plan['evidence']},filters=filter_audit)
    reduction=plan['reduce']
    selected=result.loc[result['_balance'].gt(0)] if reduction['positive_only'] else result
    op=reduction['op']
    if op=='sum': value=float(selected['_balance'].sum())
    elif op=='count_positive': value=int(selected['_balance'].gt(0).sum())
    else:
        key,label=reduction['group_by'],reduction['label']
        if selected[[key,label]].isna().any().any(): raise ToolContractError('Missing group identity/label')
        pairs=selected[list(dict.fromkeys([key,label]))].drop_duplicates()
        if pairs[key].duplicated().any() or pairs[label].duplicated().any(): raise ToolContractError('Ambiguous group identity/label')
        values=selected.groupby(key,sort=False)['_balance'].sum().rename('balance').reset_index()
        if key!=label: values=values.merge(pairs,on=key,validate='1:1')
        values=values.sort_values(label,key=lambda s:s.astype(str))
        value={'columns':[label,'balance'],'rows':values[[label,'balance']].values.tolist()}
    tools.audit.append({'tool':'debt_reduce','status':'passed','op':op,'rows':len(selected),
                        'positive_only':reduction['positive_only']})
    return {'type':plan['output_type'],'answer':value}


def execution_code(plan, question):
    # repr only serializes a locally validated JSON object; no model-provided source is executed.
    return "_bound_answer = dispatch_debt("+repr(plan)+", "+repr(question)+")\nanswer(_bound_answer['type'], _bound_answer['answer'])"


def decline(reason):
    return {'tool':'none','inputs':None,'params':None,'filters':[],'evidence':None,
            'reduce':None,'output_type':'number','reason':reason}

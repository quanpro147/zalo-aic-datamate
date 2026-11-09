"""Small declarative registry shared by prompts, static checks and runtime binding."""
from dataclasses import dataclass
import inspect
import re

import pandas as pd


class ToolContractError(ValueError):
    pass


MISSING = object()
UNKNOWN = object()


@dataclass(frozen=True)
class Param:
    kind: str
    frame: str | None = None
    choices: tuple = ()
    minimum: int = 1
    maximum: int = 8
    default: object = MISSING
    also_frames: tuple = ()


@dataclass(frozen=True)
class ToolSpec:
    params: dict
    positional: tuple
    example: str
    equal_lengths: tuple = ()
    version: str = '1.0.0'
    guarantees: tuple = ()

    def signature(self):
        return inspect.Signature([inspect.Parameter(name,
            inspect.Parameter.POSITIONAL_OR_KEYWORD if name in self.positional else inspect.Parameter.KEYWORD_ONLY,
            default=inspect.Parameter.empty if param.default is MISSING else param.default) for name,param in self.params.items()])


F = lambda: Param('frame')
C = lambda frame: Param('column', frame=frame)
CS = lambda frame, minimum=1, also=(): Param('columns', frame=frame, minimum=minimum, also_frames=also)
DATE = Param('date')
RULE = Param('rule')
TOOL_SPECS = {
    'select_period': ToolSpec({'rows':F(), 'date_col':C('rows'), 'start':DATE, 'end':DATE}, ('rows',),
        "tools.select_period(rows, date_col='created_at', start='2026-01-01', end=AS_OF)",
        version='1.0.0', guarantees=('valid_dates','inclusive_calendar_interval','reported_row_selection')),
    'distinct_count': ToolSpec({'rows':F(), 'key':CS('rows')}, ('rows',),
        "tools.distinct_count(rows, key=['order_id'])", version='1.0.0',
        guarantees=('nonnull_explicit_grain','distinct_tuple_count')),
    'safe_sum': ToolSpec({'rows':F(), 'column':C('rows')}, ('rows',),
        "tools.safe_sum(rows, column='amount')", version='1.0.0',
        guarantees=('finite_complete_numeric_input','audited_sum')),
    'group_sum': ToolSpec({'rows':F(), 'group_by':CS('rows'), 'column':C('rows')}, ('rows',),
        "tools.group_sum(rows, group_by=['customer_id'], column='amount')", version='1.0.0',
        guarantees=('nonnull_explicit_group_grain','finite_complete_numeric_input','sum_reconciliation')),
    'merge': ToolSpec({'left':F(), 'right':F(), 'left_on':CS('left'), 'right_on':CS('right'),
        'validate':Param('policy',choices=('1:1','m:1','1:m')),
        'require_left_coverage':Param('bool',default=True)}, ('left','right'),
        "tools.merge(details, catalog, left_on=['item_code'], right_on=['sku'], validate='m:1')",
        equal_lengths=(('left_on','right_on'),), version='1.1.0',
        guarantees=('explicit_non_many_to_many_cardinality','null_key_rejection','optional_left_coverage')),
    'debt': ToolSpec({'headers':F(), 'payments':F(), 'order_key':C('headers'), 'order_date':C('headers'),
        'total':C('headers'), 'payment_order':C('payments'), 'payment_key':CS('payments'),
        'payment_date':C('payments'), 'amount':C('payments'), 'cutoff':DATE,
        'negative_balance':Param('policy',choices=('keep','clip_zero')), 'rule':RULE}, ('headers','payments'),
        "tools.debt(headers, receipts, order_key='invoice_code', order_date='issued', total='gross', "
        "payment_order='invoice_ref', payment_key=['receipt_code'], payment_date='received', amount='paid', "
        "cutoff=AS_OF, negative_balance='keep', rule=runtime_rule_quote)", version='1.1.0',
        guarantees=('unique_header_grain','unique_payment_grain','inclusive_cutoff','ledger_reconciliation')),
    'lot_balance': ToolSpec({'opening':F(), 'movements':F(), 'grain':CS('opening',2,('movements',)),
        'opening_qty':C('opening'), 'movement_qty':C('movements'), 'movement_date':C('movements'),
        'movement_key':CS('movements'), 'opening_as_of':DATE, 'cutoff':DATE, 'rule':RULE,
        'missing_opening':Param('policy',choices=('reject','zero'),default='reject')}, ('opening','movements'),
        "tools.lot_balance(snapshot, moves, grain=['item','lot'], opening_qty='qty', movement_qty='signed_qty', "
        "movement_date='day', movement_key=['move_id'], opening_as_of='2026-01-01', cutoff=AS_OF, rule=runtime_rule_quote)",
        version='1.0.0', guarantees=('composite_lot_grain','unique_movements','inclusive_cutoff','quantity_reconciliation')),
    'count_events': ToolSpec({'rows':F(), 'event_key':CS('rows'), 'date_col':C('rows'),
        'start':DATE, 'end':DATE, 'rule':RULE}, ('rows',),
        "tools.count_events(details, event_key=['shipment_code'], date_col='delivered', "
        "start='2026-01-01', end=AS_OF, rule=runtime_rule_quote)", version='1.0.0',
        guarantees=('explicit_event_grain','one_date_per_event','inclusive_interval','distinct_event_count')),
}


REGISTRY_VERSION='verified-primitives/1'


def registry_manifest(names=None):
    """Stable machine-readable catalogue shared by planner, code prompt and verifier."""
    result={}
    for name in names or TOOL_SPECS:
        spec=TOOL_SPECS[name]
        result[name]={'primitive_id':f'{name}@{spec.version}','version':spec.version,
                      'signature':tool_signature(name),'guarantees':list(spec.guarantees),
                      'example':spec.example}
    return {'registry_version':REGISTRY_VERSION,'primitives':result,
            'warning':'Guarantees hold only after a passed runtime audit; they do not establish business semantics.'}


def tool_signature(name):
    return 'tools.'+name+str(TOOL_SPECS[name].signature())


def normalize(param, value, values, runtime_text=None):
    kind=param.kind
    if kind=='frame':
        if not isinstance(value,pd.DataFrame): raise ValueError('must be a DataFrame')
    elif kind in ('column','columns'):
        cols=[value] if isinstance(value,str) else list(value) if isinstance(value,(list,tuple)) else None
        if not cols or any(not isinstance(c,str) or not c.strip() for c in cols):
            raise ValueError('must be a column name or a list of column names')
        low,high=(1,1) if kind=='column' else (param.minimum,param.maximum)
        if not low<=len(cols)<=high or len(set(cols))!=len(cols):
            raise ValueError(f'needs {low}..{high} distinct column names')
        for frame_name in (param.frame,*param.also_frames):
            frame=values.get(frame_name)
            if isinstance(frame,pd.DataFrame):
                absent=[c for c in cols if c not in frame.columns]
                if absent: raise ValueError('unknown columns in '+frame_name+': '+str(absent))
        value=cols[0] if kind=='column' else cols
    elif kind=='date':
        if isinstance(value,(bool,int,float)) or value is None: raise ValueError('needs a calendar date')
        value=pd.Timestamp(value)
        if pd.isna(value) or value.tz is not None: raise ValueError('invalid or timezone-aware date')
        value=value.normalize()
    elif kind=='policy':
        if not isinstance(value,str) or value not in param.choices: raise ValueError('must be one of '+str(param.choices))
    elif kind=='bool':
        if type(value) is not bool: raise ValueError('must be boolean')
    elif kind=='rule':
        if not isinstance(value,str): raise ValueError('must copy a runtime rule quote')
        squash=lambda s: re.sub(r'\s+',' ',s).strip()
        value=squash(value).strip('\"\'`“”‘’ ')
        if len(value)<12 or (runtime_text is not None and value not in squash(runtime_text)):
            raise ValueError('must copy at least 12 consecutive characters verbatim from runtime RULEBOOK/README')
    else:
        raise ValueError('unknown parameter kind '+kind)
    return value


def bind_call(name, args, kwargs, *, partial=False, has_star=False, runtime_text=None):
    """Collect independent errors; unknown AST expressions are deferred to runtime."""
    if name not in TOOL_SPECS:
        from . import helpers
        hint=' Use helpers.'+name+' (or the existing global '+name+') instead.' if name in helpers.__all__ else ''
        raise ToolContractError('tools.'+name+' does not exist; available: '+', '.join(TOOL_SPECS)+'.'+hint)
    spec=TOOL_SPECS[name]; errors=[]; values={}
    if len(args)>len(spec.positional): errors.append(f'at most {len(spec.positional)} positional arguments')
    for key,value in zip(spec.positional,args): values[key]=value
    unknown=[k for k in kwargs if k not in spec.params]
    if unknown: errors.append('unknown arguments '+', '.join(unknown)+'; filter statuses/channels/entities on DataFrames before the call')
    duplicate=set(values)&set(kwargs)
    if duplicate: errors.append('multiple values for '+', '.join(sorted(duplicate)))
    values.update({k:v for k,v in kwargs.items() if k in spec.params})
    missing=[k for k,v in spec.params.items() if k not in values and v.default is MISSING]
    if missing and not has_star: errors.append('missing required arguments '+', '.join(missing))
    for key,param in spec.params.items():
        if key not in values:
            if not partial and param.default is not MISSING: values[key]=param.default
            continue
        if values[key] is UNKNOWN: continue
        try: values[key]=normalize(param,values[key],values,runtime_text)
        except (ValueError,TypeError,OverflowError) as exc: errors.append(key+' '+str(exc))
    for left,right in spec.equal_lengths:
        a,b=values.get(left),values.get(right)
        if isinstance(a,list) and isinstance(b,list) and len(a)!=len(b):
            errors.append(left+' and '+right+' need the same number of columns')
    if errors: raise ToolContractError('; '.join(errors)+'. Exact signature: '+tool_signature(name))
    return values


def parameter_schema(param):
    if param.kind in ('column','date'): return {'type':'string','minLength':1,'maxLength':160}
    if param.kind=='columns': return {'type':'array','items':{'type':'string','minLength':1,'maxLength':160},
                                     'minItems':param.minimum,'maxItems':param.maximum}
    if param.kind=='policy': return {'type':'string','enum':list(param.choices)}
    if param.kind=='bool': return {'type':'boolean'}
    if param.kind=='rule': return {'type':'string','minLength':12,'maxLength':2000}
    return {'type':'string','minLength':1,'maxLength':160}  # frame represented by a table name on the wire


def object_schema(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


def binding_fields(name):
    spec=TOOL_SPECS[name]
    return {'inputs':object_schema({k:parameter_schema(p) for k,p in spec.params.items() if p.kind=='frame'}),
            'params':object_schema({k:parameter_schema(p) for k,p in spec.params.items() if p.kind!='frame'})}


def prompt_specs(names=None):
    return '\n'.join(f"Primitive {n}@{TOOL_SPECS[n].version}; guarantees: {', '.join(TOOL_SPECS[n].guarantees) or 'contract only'}\n"+
                     tool_signature(n)+'\nSynthetic call pattern (replace variables with runtime data): '+TOOL_SPECS[n].example
                     for n in (names or TOOL_SPECS))

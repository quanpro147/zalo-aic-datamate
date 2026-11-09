"""Validate named entities and calendar periods against runtime inputs only."""
from dataclasses import replace
import re
import pandas as pd
from .cleaning import key_text
from .helpers import Periods


def _unique(value, index, kind):
    matches=index.get(key_text(value),set())
    if len(matches)!=1:
        raise ValueError(f'{kind}: unknown or ambiguous runtime entity')
    return next(iter(matches))


def _pairs(frame, code, name):
    result=[]
    if code not in frame or name not in frame: return result
    for raw_code,raw_name in frame[[code,name]].drop_duplicates().itertuples(index=False,name=None):
        canonical=raw_code if pd.notna(raw_code) and str(raw_code).strip() else raw_name
        result.extend([(raw_code,canonical),(raw_name,canonical)])
    return result


def _calendar(intent, question, as_of, calendar):
    from .intent_rules import normalized
    from .sop import parse_time_expr
    q=key_text(normalized(question))
    if not re.search(r'\btet\b',q): return
    if calendar is None or calendar.empty:
        raise ValueError('Named lunar period needs runtime calendar')
    if re.search(r'\btruoc tet\b',q):
        # before-holiday comparisons have different semantics; no silent date coercion.
        return
    hints=[h for h in parse_time_expr(normalized(question),as_of,calendar)['periods']
           if re.search(r'\btet\b',key_text(h['expression']))]
    if not hints: raise ValueError('Unresolved runtime holiday')
    expected={k:hints[0][k] for k in ('start','end')}
    if intent.period!=expected:
        raise ValueError('Holiday period contradicts runtime calendar')
    if intent.compare_to is not None:
        if len(hints)>=2:
            previous={k:hints[1][k] for k in ('start','end')}
        elif re.search(r'nam truoc|nam ngoai|cung ky',q):
            p=Periods(as_of,calendar).tet(pd.Timestamp(expected['end']).year-1)
            previous={'start':str(p.start.date()),'end':str(p.end.date())}
        else:
            raise ValueError('Unresolved holiday comparison')
        if intent.compare_to!=previous:
            raise ValueError('Holiday comparison contradicts runtime calendar')


def ground_intent(intent, views, question, as_of, calendar):
    """Resolve only unique names/codes. Reject ambiguity; never manufacture a zero."""
    if intent is None: return None
    needed=any(set(x)&{'staff','product','customer'} for x in [intent.filters,intent.compare_filters]+intent.splits)
    if needed and not hasattr(views,'_grounding_indices'):
        staff=[(x,x) for x in views.orders.get('staff',pd.Series(dtype=str)).dropna().unique()]
        for code,name in views.staff_names.items(): staff.extend([(code,code),(name,code)])
        products=_pairs(views.products,'code','name')+_pairs(views.lines,'product_code','product_name')
        if 'aliases' in views.products:
            for code,aliases in zip(views.products['code'],views.products['aliases']):
                if isinstance(aliases,list): products.extend((alias,code) for alias in aliases)
        customers=_pairs(views.customers,'code','name')+_pairs(views.orders,'customer_code','customer_name')
        directories={'staff':staff,'product':products,'customer':customers}
        indices={kind:{} for kind in directories}
        for kind,pairs in directories.items():
            for alias,canonical in pairs:
                if pd.isna(alias) or pd.isna(canonical) or not str(alias).strip() or not str(canonical).strip(): continue
                indices[kind].setdefault(key_text(str(alias)),set()).add(str(canonical))
        views._grounding_indices=indices
    directories=getattr(views,'_grounding_indices',{})
    def resolve(filters):
        out=dict(filters)
        if out.get('shift'):
            shifts={'morning':'morning','ca sang':'morning','sang':'morning','afternoon':'afternoon','ca chieu':'afternoon','chieu':'afternoon'}
            value=shifts.get(key_text(out['shift']))
            if value is None: raise ValueError('Unsupported runtime shift')
            out['shift']=value
        for key,pairs in directories.items():
            if out.get(key): out[key]=_unique(out[key],pairs,key)
        return out
    result=replace(intent,filters=resolve(intent.filters),compare_filters=resolve(intent.compare_filters),splits=[resolve(x) for x in intent.splits])
    _calendar(result,question,as_of,calendar)
    return result

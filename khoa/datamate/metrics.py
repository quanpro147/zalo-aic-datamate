"""Deterministic sales metrics on audited views; unsupported rules fall back."""
from dataclasses import dataclass, field, asdict
import json
import math
import pandas as pd
from .helpers import Period, round_money, round2, pct, pct_change, coverage, valid_orders, rank_desc, shift_mask
from .cleaning import key_text, person_key
from .rule_variants import check_rules
from .semantic import channel_kind

METRICS = ('unsupported','revenue','order_count','cancel_count','cancel_rate','avg_order','qty_sold',
           'top_products','top_customers','top_staff','best_day','best_month','best_hour',
           'days_over','orders_over','customers_over','products_over')
OPERATIONS = ('total','share','growth','difference','trend','list')
FILTERS = ('product','group','customer','customer_group','staff','shift','channel','pay_method',
           'status','size','gender','prescription','active_ingredient','missing','weekday')


@dataclass
class NotApplicable:
    reason: str


@dataclass
class Intent:
    metric: str
    period: dict
    compare_to: dict = None
    filters: dict = field(default_factory=dict)
    k: int = 1
    rank_by: str = 'quantity'
    unit: str = None
    output_type: str = 'number'
    operation: str = 'total'
    periods: list = field(default_factory=list)
    threshold: float = None
    threshold_op: str = 'ge'
    splits: list = field(default_factory=list)
    compare_filters: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value,dict):
            raise ValueError('Intent must be an object')
        unknown = set(value)-set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError('Unknown intent fields: '+str(sorted(unknown)))
        # Empty optional filter values carry no comparison semantics.  Remove
        # only blank strings/None; non-empty or malformed values remain subject
        # to the ordinary validation and must never be silently discarded.
        value=dict(value)
        # Only remove an empty comparison object for a non-comparison intent.
        # An empty base filter or a missing comparison value could represent an
        # unresolved condition, so preserve those for validation/fallback.
        comparison=value.get('compare_filters')
        if (value.get('operation','total') not in ('growth','difference') and
                value.get('compare_to') is None and isinstance(comparison,dict) and not set(comparison)-set(FILTERS) and
                all(v is None or (isinstance(v,str) and not v.strip()) for v in comparison.values())):
            value['compare_filters']={}
        intent=cls(**value)
        if intent.metric not in METRICS or intent.operation not in OPERATIONS:
            raise ValueError('Unsupported metric/operation')
        if intent.rank_by not in ('quantity','revenue','orders') or intent.unit is not None and not isinstance(intent.unit,str):
            raise ValueError('Invalid ranking/unit')
        if not isinstance(intent.periods,list):
            raise ValueError('Periods must be a list')
        if intent.output_type not in ('number','percent','string','date','boolean','list','table'):
            raise ValueError('Invalid intent output type')
        if not isinstance(intent.filters,dict) or set(intent.filters)-set(FILTERS):
            raise ValueError('Invalid intent filters')
        if any(not isinstance(x,str) for x in intent.filters.values()):
            raise ValueError('Filter values must be strings')
        if intent.filters.get('status') not in (None,'all'):
            raise ValueError('Status subset is unsupported; use a dedicated metric or code')
        if intent.filters.get('missing') not in (None,'address','gender','group','customer_group','staff','channel','pay_kind','order_ts','prescription','active_ingredient'):
            raise ValueError('Unknown source role')
        if intent.filters.get('prescription') not in (None,'yes','no'):
            raise ValueError('Prescription must be yes/no')
        if intent.filters.get('weekday') is not None and intent.filters['weekday'] not in tuple(map(str,range(7))):
            raise ValueError('Weekday must be 0..6')
        for period in [intent.period,intent.compare_to]+intent.periods:
            if period is None:
                continue
            if not isinstance(period,dict) or set(period) != {'start','end'}:
                raise ValueError('Concrete start/end dates required')
            p=Period(period['start'],period['end'])
            if pd.isna(p.start) or pd.isna(p.end) or p.end<p.start:
                raise ValueError('Invalid period bounds')
        if not intent.period:
            raise ValueError('Period required')
        if isinstance(intent.k,bool) or not isinstance(intent.k,int) or not 1<=intent.k<=100:
            raise ValueError('Invalid ranking k')
        if intent.threshold is not None and (isinstance(intent.threshold,bool) or not isinstance(intent.threshold,(int,float)) or not math.isfinite(intent.threshold)):
            raise ValueError('Invalid threshold')
        if not isinstance(intent.splits,list) or any(not isinstance(x,dict) or set(x)-set(FILTERS) or any(not isinstance(v,str) for v in x.values()) for x in intent.splits):
            raise ValueError('Invalid split filters')
        if intent.splits and (intent.operation!='list' or len(intent.splits)!=len(intent.periods)):
            raise ValueError('Each split needs exactly one period in a list operation')
        if not isinstance(intent.compare_filters,dict) or set(intent.compare_filters)-set(FILTERS) or any(not isinstance(v,str) for v in intent.compare_filters.values()):
            raise ValueError('Invalid comparison filters')
        if intent.compare_filters and (intent.operation not in ('growth','difference') or not intent.compare_to):
            raise ValueError('Comparison filters require a comparison period/operation')
        for split in [intent.compare_filters]+intent.splits:
            # Apply the same value contracts to every branch, not just base filters.
            if split.get('status') not in (None,'all'):
                raise ValueError('Status subset is unsupported in split filters')
            if split.get('missing') not in (None,'address','gender','group','customer_group','staff','channel','pay_kind','order_ts','prescription','active_ingredient'):
                raise ValueError('Unknown source role in split filters')
            if split.get('prescription') not in (None,'yes','no'):
                raise ValueError('Prescription must be yes/no in split filters')
            if split.get('weekday') is not None and split['weekday'] not in tuple(map(str,range(7))):
                raise ValueError('Weekday must be 0..6 in split filters')
        if intent.operation=='list' and not intent.periods:
            raise ValueError('A list operation requires explicit ordered periods')
        if intent.operation=='share' and not intent.filters:
            raise ValueError('Share requires an explicit supported numerator subset')
        if intent.threshold_op not in ('ge','gt','le','lt','eq'):
            raise ValueError('Invalid threshold operator')
        return intent


def equivalent(a,b):
    import unicodedata
    def unit_key(value):
        if value is None: return None
        text=unicodedata.normalize('NFD',str(value).casefold().replace('đ','d'))
        return ''.join(c for c in text if unicodedata.category(c)!='Mn').strip()
    def canonical(value):
        data=value.to_dict()
        if data['metric']!='qty_sold': data['unit']=None
        else: data['unit']=unit_key(data.get('unit'))
        if not data['metric'].startswith('top_') and not data['metric'].startswith('best_'):
            data['rank_by']=None;data['k']=1
        return data
    return a is not None and b is not None and canonical(a)==canonical(b)


def _answer(typ,value=None,reason=None):
    result={'type':typ}
    if typ!='unanswerable':
        result['answer']=value
    else:
        result['answer']=None
        result['reason']=reason or 'Required source data is absent'
    from evaluate import validate_prediction
    return result if validate_prediction(result) else NotApplicable('Incompatible metric/output type')


def _period(value):
    return Period(value['start'],value['end'])


def _facts(views):
    if not hasattr(views,'_metric_facts'):
        cols=['order_id','order_date','order_ts','status_kind','customer_key','customer_name',
              'customer_code','customer_group','gender','address','staff','channel','pay_kind']
        views._metric_facts=views.lines.merge(views.orders[cols],on='order_id',how='inner',validate='many_to_one')
        views._metric_valid_ids=set(valid_orders(views.orders,'order_id',status_col='status_kind')['order_id'])
    return views._metric_facts


def _threshold(series,intent):
    if intent.threshold is None:
        raise ValueError('Threshold required')
    return getattr(series,intent.threshold_op)(intent.threshold)


def _filtered(orders,facts,intent,period=None,apply_filters=True):
    p=_period(period or intent.period)
    o=orders.loc[p.mask(orders['order_date'])].copy()
    f=facts.loc[p.mask(facts['order_date'])].copy()
    if not apply_filters:
        return o,f
    def select(col,value,normalizer=key_text):
        nonlocal o,f
        o=o.loc[o[col].map(normalizer).eq(normalizer(value))]
        f=f.loc[f[col].map(normalizer).eq(normalizer(value))]
    filters=intent.filters
    for field_name,col in [('customer_group','customer_group'),('staff','staff'),('channel','channel'),('pay_method','pay_kind')]:
        if filters.get(field_name):
            select(col,filters[field_name],channel_kind if field_name=='channel' else key_text)
    if filters.get('customer'):
        value=filters['customer']
        mask=o['customer_code'].eq(value) | o['customer_name'].map(person_key).eq(person_key(value))
        o=o.loc[mask];f=f.loc[f['order_id'].isin(o['order_id'])]
    if filters.get('shift'):
        shift=filters['shift']
        if shift not in ('morning','afternoon'):
            raise ValueError('Unknown shift')
        start,end=(6,14) if shift=='morning' else (14,22)
        o=o.loc[shift_mask(o['order_ts'],start,end)]
        f=f.loc[f['order_id'].isin(o['order_id'])]
    if filters.get('gender'):
        select('gender',filters['gender'])
    if filters.get('prescription'):
        yes=f['prescription'].astype(str).str.lower().isin(['true','1','1.0','co','yes'])
        f=f.loc[yes if filters['prescription']=='yes' else ~yes];o=o.loc[o['order_id'].isin(f['order_id'])]
    if filters.get('active_ingredient'):
        f=f.loc[f['active_ingredient'].map(key_text).eq(key_text(filters['active_ingredient']))];o=o.loc[o['order_id'].isin(f['order_id'])]
    if filters.get('weekday'):
        day=int(filters['weekday'])
        o=o.loc[o['order_date'].dt.weekday.eq(day)]
        f=f.loc[f['order_id'].isin(o['order_id'])]
    for field_name,col in [('product','product_name'),('group','group')]:
        if filters.get(field_name):
            value=filters[field_name]
            mask=f[col].map(key_text).eq(key_text(value))
            if field_name=='product':
                mask |= f['product_code'].astype(str).eq(value)
            f=f.loc[mask];o=o.loc[o['order_id'].isin(f['order_id'])]
    if filters.get('size'):
        size=filters['size'].lower()
        f=f.loc[f['product_name'].astype(str).str.lower().str.endswith('('+size+')')]
        o=o.loc[o['order_id'].isin(f['order_id'])]
    return o,f


def _value(intent,views,period=None,ignore_filters=False):
    facts=_facts(views)
    o,f=_filtered(views.orders,facts,intent,period,not ignore_filters)
    metric=intent.metric
    if metric in ('cancel_count','cancel_rate'):
        count=int(o['status_kind'].eq('huy').sum())
        return count if metric=='cancel_count' else pct(count,len(o))
    if intent.filters.get('status')!='all':
        o=o.loc[o['order_id'].isin(views._metric_valid_ids)]
        f=f.loc[f['order_id'].isin(o['order_id'])]
    if intent.unit and metric=='qty_sold' and not intent.filters.get('product'):
        f=f.loc[f['base_unit'].map(key_text).eq(key_text(intent.unit))]
    if metric=='revenue':
        return round_money(f['line_amount'].sum())
    if metric=='order_count':
        return int(o['order_id'].nunique())
    if metric=='avg_order':
        return round_money(f['line_amount'].sum()/o['order_id'].nunique()) if len(o) else None
    if metric=='qty_sold':
        quantity=float(f['qty_base'].sum())
        if intent.unit and intent.filters.get('product') and len(f):
            units=set(f['base_unit'].map(key_text))
            if key_text(intent.unit) not in units:
                from .general_metrics import unit_factor
                factors={unit_factor(views,code,intent.unit) for code in f['product_code'].unique()}
                if len(factors)!=1:
                    raise ValueError('No unambiguous requested-unit conversion')
                quantity/=next(iter(factors))
        return round2(quantity)
    if metric in ('orders_over','days_over'):
        group='order_id' if metric=='orders_over' else 'order_date'
        totals=f.groupby(group)['line_amount'].sum()
        if metric=='days_over':
            totals=totals.reindex(_period(period or intent.period).dates(),fill_value=0)
        return int(_threshold(totals,intent).sum())
    if metric in ('customers_over','products_over'):
        group='customer_key' if metric=='customers_over' else 'product_code'
        f=f.loc[f[group].ne('')]
        counts=f.groupby(group)['order_id'].nunique()
        return pct(int(_threshold(counts,intent).sum()),len(counts)) if intent.output_type=='percent' else int(_threshold(counts,intent).sum())
    if metric in ('top_products','top_customers','top_staff'):
        if metric=='top_products':
            f=f.loc[~f['product_name'].map(key_text).eq('phi phuc vu')]
            group,name='product_code','product_name'
        elif metric=='top_customers':
            f=f.loc[f['customer_key'].ne('')]
            group,name='customer_key','customer_name'
        else:
            group,name='staff','staff'
            f=f.loc[f['staff'].fillna('').astype(str).ne('')]
        if intent.rank_by=='orders':
            result=f.groupby(group)['order_id'].nunique().rename('_value').reset_index()
        else:
            amount='qty_base' if intent.rank_by=='quantity' and metric=='top_products' else 'line_amount'
            result=f.groupby(group)[amount].sum().rename('_value').reset_index()
        if name==group:
            result['_name']=result[group]
        else:
            names=f.drop_duplicates(group).set_index(group)[name]
            result['_name']=result[group].map(names)
        result=rank_desc(result,'_value',group)
        values=result['_name'].head(intent.k).tolist()
        if intent.output_type=='table':
            return {'columns':['doi_tuong','so_do'],'rows':[[row['_name'],float(row['_value'])] for _,row in result.head(intent.k).iterrows()]}
        return values if intent.output_type=='list' else values[0] if values else None
    if metric in ('best_day','best_month','best_hour'):
        if metric=='best_month' and intent.periods:
            months={p['start'][:7] for p in intent.periods}
            f=f.loc[f['order_date'].dt.strftime('%Y-%m').isin(months)]
        group=f['order_date'].dt.strftime('%Y-%m-%d') if metric=='best_day' else f['order_date'].dt.strftime('%Y-%m') if metric=='best_month' else f['order_ts'].dt.hour
        frame=f.assign(_group=group)
        result=(frame.groupby('_group')['order_id'].nunique() if intent.rank_by=='orders'
                else frame.groupby('_group')['line_amount'].sum()).rename('_value').reset_index()
        result=rank_desc(result,'_value','_group')
        value=result['_group'].iloc[0] if len(result) else None
        return int(value) if metric=='best_hour' and value is not None else value
    raise ValueError('Unsupported metric')


def run(intent,views,P,rules):
    try:
        intent=Intent.from_dict(intent.to_dict() if isinstance(intent,Intent) else intent)
    except (ValueError,TypeError,KeyError) as exc:
        return NotApplicable(str(exc))
    if intent.metric=='unsupported':
        return NotApplicable('Intent explicitly declines the metric library')
    ok,reason=check_rules(rules,intent)
    if not ok:
        return NotApplicable(reason)
    for role in ('orders','lines'):
        if not views.valid(role):
            return NotApplicable('Semantic audit failed: '+role)
    if not views.report.get('roles',{}).get('product_components',{'ok':True})['ok']:
        if intent.metric in ('qty_sold','top_products','products_over') or any(
                set(f)&{'product','group','size'} for f in [intent.filters,intent.compare_filters]+intent.splits):
            return NotApplicable('Item-level metrics require decomposition of composite source cells')
    required={'staff':'staff','channel':'channel','pay_method':'pay_kind','customer':'customers',
              'customer_group':'customer_group','group':'group','gender':'gender','shift':'order_ts','prescription':'prescription',
              'active_ingredient':'active_ingredient','missing':intent.filters.get('missing')}
    if intent.metric in ('order_count','cancel_count','cancel_rate','avg_order','orders_over','customers_over','products_over') or intent.metric.startswith('top_') and intent.rank_by=='orders':
        required['__identity']='order_identity'
    if intent.metric in ('top_customers','customers_over'):
        required['__customer']='customers'
    if intent.metric=='top_staff':
        required['__staff']='staff'
    if intent.metric=='best_hour':
        required['__time']='order_ts'
    for key,role in required.items():
        if (key.startswith('__') or intent.filters.get(key) or intent.compare_filters.get(key) or any(split.get(key) for split in intent.splits)) and not views.valid(role):
            # A failed mapping/audit is not proof that the original source lacks data.
            # Only an explicit source absence established by the builder can conclude that.
            if views.report.get('roles',{}).get(role,{}).get('source_state')=='absent':
                return _answer('unanswerable',reason='Data does not record required role: '+str(role))
            return NotApplicable('Required source role is not audited: '+str(role))
    if intent.filters.get('missing'):
        return NotApplicable('Requested extra attribute is present but not implemented')
    if (intent.metric in ('qty_sold','top_products') and intent.rank_by=='quantity') and not views.valid('qty'):
        if 'qty' in views.report.get('mapping',{}).get('lines',{}).get('columns',{}):
            return NotApplicable('Quantity source exists but did not pass semantic audit')
        return _answer('unanswerable',reason='No reliable quantity/base unit data')
    periods=intent.periods if intent.operation in ('list','trend') else [intent.period]+([intent.compare_to] if intent.compare_to else [])
    for period in periods:
        if coverage(_period(period),views.orders,'order_date')=='none':
            return _answer('unanswerable',reason='Period lies entirely outside source date coverage')
    try:
        if intent.operation in ('list','trend'):
            if not intent.periods:
                return NotApplicable('Multiple periods required')
            if intent.splits:
                values=[_value(Intent.from_dict({**intent.to_dict(),'filters':{**intent.filters,**filters}}),views,p) for p,filters in zip(intent.periods,intent.splits)]
            else:
                values=[_value(intent,views,p) for p in intent.periods]
            if any(v is None for v in values):
                return _answer('unanswerable',reason='Undefined period value')
            value=all(b>a for a,b in zip(values,values[1:])) if intent.operation=='trend' else values
        else:
            value=_value(intent,views)
            if intent.operation=='share':
                denominator=_value(intent,views,ignore_filters=True)
                value=pct(value,denominator)
            if intent.operation in ('growth','difference'):
                if not intent.compare_to:
                    return NotApplicable('Comparison period required')
                # Opposing shift comparison keeps the same calendar period.
                other=intent
                if intent.compare_filters:
                    other=Intent.from_dict({**intent.to_dict(),'filters':{**intent.filters,**intent.compare_filters}})
                elif intent.filters.get('shift') and intent.compare_to==intent.period:
                    other=Intent.from_dict({**intent.to_dict(),'filters':{**intent.filters,'shift':
                        'morning' if intent.filters['shift']=='afternoon' else 'afternoon'}})
                previous=_value(other,views,intent.compare_to)
                value=pct_change(value,previous) if intent.operation=='growth' else value-previous
        if value is None or isinstance(value,float) and not math.isfinite(value):
            return _answer('unanswerable',reason='Undefined denominator or empty ranking')
        return _answer(intent.output_type,value)
    except (ValueError,KeyError,TypeError,ZeroDivisionError) as exc:
        return NotApplicable(str(exc))

def explain(intent,views):
    """Compact execution evidence for logs/selector; no reference answers."""
    try:
        facts=_facts(views)
        orders,lines=_filtered(views.orders,facts,intent)
        valid=orders.loc[orders['order_id'].isin(views._metric_valid_ids)]
        selected=lines.loc[lines['order_id'].isin(valid['order_id'])]
        return {'metric':intent.metric,'operation':intent.operation,'period':intent.period,
                'compare_to':intent.compare_to,'filters':intent.filters,
                'orders_all_statuses':int(orders['order_id'].nunique()),
                'orders_valid':int(valid['order_id'].nunique()),'lines_valid':len(selected),
                'revenue_valid':round_money(selected['line_amount'].sum()),
                'quantity_base_valid':round2(selected['qty_base'].sum())}
    except Exception as exc:
        return {'metric':intent.metric,'period':intent.period,'evidence_error':str(exc)}

"""Compose audited sales measures over ordered periods/subsets, without an LLM."""
import re
import pandas as pd

from .cleaning import key_text
from .intent_rules import parse_intent_rules,normalized
from .intent_guard import intent_errors
from .grounding import ground_intent
from .metrics import run,NotApplicable,Intent
from .helpers import Periods
from .sop import parse_time_expr
from .extended_metrics import InsufficientEvidence


def _align_comparison_periods(intent,text,hints,as_of):
    """Repair only comparison periods whose direction is explicit in language."""
    if intent.operation not in ('growth','difference') or not intent.compare_to:
        return intent
    text=key_text(normalized(text))
    data=intent.to_dict();explicit=[h for h in hints if re.search(r'\d',h['expression'])]
    if re.search(r'^so (?:voi|vs)\b.+\bthi\b',text) and len(explicit)>=2:
        data['period']={k:explicit[-1][k] for k in ('start','end')}
        data['compare_to']={k:explicit[0][k] for k in ('start','end')}
    if re.search(r'\bcung ky (?:nam (?:truoc|roi|ngoai)|nam ngoai)\b|\bcung thang nam (?:truoc|roi|ngoai)\b|\bso (?:voi|vs) thang \d{1,2} nam ngoai\b',text):
        if explicit:
            data['period']={k:explicit[-1][k] for k in ('start','end')}
        start=pd.Timestamp(data['period']['start']);end=pd.Timestamp(data['period']['end'])
        data['compare_to']={'start':str((start-pd.DateOffset(years=1)).date()),
                            'end':str((end-pd.DateOffset(years=1)).date())}
    mtd=bool(re.search(r'\b(?:tu dau|tu mung 1|tu ngay 1|thang nay).*(?:hom nay|hnay|toi gio|toi het hom nay)\b',text))
    if mtd and re.search(r'\bcung ky thang (?:truoc|roi)\b',text):
        asof=pd.Timestamp(as_of).normalize();prior_end=asof-pd.DateOffset(months=1)
        data['period']={'start':str(asof.replace(day=1).date()),'end':str(asof.date())}
        data['compare_to']={'start':str(prior_end.replace(day=1).date()),'end':str(prior_end.date())}
    return Intent.from_dict(data)


def propose(question,views,tables,rulebook,calendar,readme=''):
    if views is None or not views.valid('orders') or not views.valid('lines'):return None
    intent=parse_intent_rules(question['question'],question['as_of_date'],views,calendar)
    if intent is None:return None
    text=key_text(normalized(question['question']))
    hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
    residual=normalized(question['question'])
    for hint in hints:residual=residual.replace(hint['expression'],' ')
    residual=key_text(residual)
    plain_count=(intent.metric=='order_count' and intent.operation=='total' and not intent.filters and len(hints)==1
        and bool(re.fullmatch(r'(?:(?:cua hang|quan|tiem|shop) )?(?:(?:ban|nhan) (?:duoc|dc) |co )?'
            r'(?:tong (?:cong )?)?(?:bao nhieu|bao nhiu|may|so) (?:don hang|don|bill)(?: (?:vay|a|nhi|nhe|ha|z))?',residual)))
    eligible=(intent.operation in ('list','trend','growth','difference') or intent.metric=='cancel_rate'
              or intent.filters.get('prescription') or plain_count)
    if not eligible or intent.metric not in ('revenue','order_count','cancel_count','cancel_rate','avg_order'):return None
    filters=[intent.filters,intent.compare_filters]+intent.splits
    if any(set(f)-{'shift','pay_method','channel','prescription'} for f in filters):return None
    scope=re.sub(r'\b(?:cac )?mat hang con lai\b','',text) if intent.filters.get('prescription')=='no' else text
    if re.search(r'mat hang|san pham|nhan vien|\bnv\b|\bkhach\b|\bnhom\b|\bsize\b|\bmon\b',scope):return None
    if re.search(r'tung ngay|moi ngay|theo ngay|tung tuan|moi tuan|theo tuan|tung quy|moi quy|trung vi|do lech|du bao|uoc tinh|luy ke',text):return None
    if 'thuoc' in text and not any(f.get('prescription') for f in filters):return None
    intent=ground_intent(intent,views,question['question'],question['as_of_date'],calendar)
    intent=_align_comparison_periods(intent,text,hints,question['as_of_date'])
    defects=intent_errors(intent,question['question'],question['as_of_date'],calendar)
    if defects:raise InsufficientEvidence('; '.join(defects))
    roles=views.report.get('roles',{})
    if not views.valid('order_identity') or roles['orders'].get('date_parse_rate')!=1 or roles['orders'].get('status_coverage')!=1:
        raise InsufficientEvidence('Composed sales require complete order identity/date/status audits')
    if roles['lines'].get('join_rate')!=1 or roles['lines'].get('amount_parse_rate')!=1:
        raise InsufficientEvidence('Composed sales require complete line join/amount audits')
    periods=intent.periods if intent.operation in ('list','trend') else [intent.period]+([intent.compare_to] if intent.compare_to else [])
    if any(pd.Timestamp(p['end'])>pd.Timestamp(question['as_of_date']) for p in periods):
        raise InsufficientEvidence('Composed sales period extends beyond as-of')
    answer=run(intent,views,Periods(question['as_of_date'],calendar),rulebook)
    if isinstance(answer,NotApplicable):raise InsufficientEvidence(answer.reason)
    if answer['type']=='unanswerable':return None
    return answer,{'metric':'sales_'+intent.metric+'_'+intent.operation,'intent':intent.to_dict(),
        'release_direct':True,'contract':'audited_sales_composition_v1'}

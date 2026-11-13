"""Check the metric library's representational limits, using runtime text only.

This is a rejection contract, not an answer generator. Unsupported questions keep
the general Python/SQL path. No business, question IDs or expected answers live here.
"""
import re
import pandas as pd

from .cleaning import key_text
from .sop import parse_time_expr


def intent_errors(intent, question, as_of, calendar=None):
    from .intent_rules import normalized, supported_question
    if intent is None:
        return ['No supported intent']
    if intent.metric=='unsupported':
        return ['Model explicitly selected unsupported']
    q=key_text(normalized(question))
    errors=[]
    if not supported_question(question):
        errors.append('Requested business operation is outside the metric library')
    if re.search(r'(?:doanh thu|tien ban).*(?:\bva\b|kem).*(?:so don|so luong)|(?:so don|so luong).*(?:\bva\b|kem).*doanh thu',q):
        errors.append('Multiple distinct measures require a general code solution')
    filters=[intent.filters,intent.compare_filters]+intent.splits
    if any(str(v).startswith('__requested_') for f in filters for v in f.values()):
        errors.append('An explicit filter is unresolved')
    if intent.operation=='share' and not intent.filters:
        errors.append('Share has no numerator subset')
    if re.search(r'bo .+ ra|khong tinh .+|chi trong .+|tong (?:doanh thu |dthu )?(?:may|thuoc|nhom)',q) and intent.operation=='share':
        errors.append('Restricted denominator cannot be represented by whole-shop share')
    hints=parse_time_expr(normalized(question),as_of,calendar)['periods']
    periods=[{k:h[k] for k in ('start','end')} for h in hints]
    explicit=[h for h in hints if re.search(r'\d',h['expression'])]
    if (len(explicit)==1 and intent.operation in ('growth','difference') and
            re.search(r'so voi|so vs',q) and re.search(r'thang truoc|tuan truoc|ky truoc',q)):
        if intent.period!={k:explicit[0][k] for k in ('start','end')}:
            errors.append('Comparison anchor must be the explicit period, not the as-of relative hint')
    list_request=bool(re.search(r'lan luot|theo thu tu|tung thang|moi thang',q))
    if list_request:
        if intent.operation!='list' or intent.output_type!='list':
            errors.append('Requested ordered outputs are not represented as a list')
        elif len(periods)>1 and not intent.splits and not re.search(r'\btu\b.+\b(?:den|toi)\b',q):
            if intent.periods!=periods:
                errors.append('Period count, years or textual order contradict the explicit list')
    # Only compare unambiguous single explicit periods. Relative/range/Tet clauses
    # are interpreted separately, and no generic current-month default is invented.
    if len(periods)==1 and re.search(r'\d',hints[0]['expression']) and intent.operation not in ('list','trend'):
        if not re.search(r'\btet\b|tu dau|den het|tinh den|toi nay',q) and intent.period!=periods[0]:
            errors.append('Selected dates contradict the explicit question period')
    if re.search(r'\bsize\s*[ml]\b',q) and not any(f.get('size') for f in filters):
        errors.append('Explicit size filter was dropped')
    if re.search(r'\bca (?:sang|chieu)\b',q) and not any(f.get('shift') for f in filters):
        errors.append('Explicit shift filter was dropped')
    if re.search(r'\btru (?:thuoc )?ke don ra\b',q) and intent.filters.get('prescription')!='no':
        errors.append('Prescription exclusion must retain the non-prescription complement')
    if re.search(r'\bnhom\b',q) and not any(f.get('group') or f.get('customer_group') for f in filters):
        errors.append('Explicit group condition was dropped')
    if intent.metric=='qty_sold' and re.search(r'phan tram|ti le|ty le|%',q) and intent.output_type=='number':
        errors.append('Question requests a percentage, not a scalar quantity')
    if intent.metric in ('qty_sold','revenue','order_count','top_products') and re.search(r'\bnhap (?:ve|vao|hang|zia)\b|\bso nhap\b',q):
        errors.append('Purchase/import quantity cannot be answered by a sales metric')
    if intent.operation in ('growth','difference') and intent.compare_to:
        current={k:intent.period[k] for k in ('start','end')}
        previous={k:intent.compare_to[k] for k in ('start','end')}
        # "So voi A thi B" names the baseline first and the target second.
        if re.search(r'^so (?:voi|vs)\b.+\bthi\b',q) and len(explicit)>=2:
            target={k:explicit[-1][k] for k in ('start','end')}
            baseline={k:explicit[0][k] for k in ('start','end')}
            if current!=target or previous!=baseline:
                errors.append('Explicit comparison target/baseline direction is reversed')
        if re.search(r'\bcung ky (?:nam (?:truoc|roi|ngoai)|nam ngoai)\b|\bcung thang nam (?:truoc|roi|ngoai)\b|\bso (?:voi|vs) thang \d{1,2} nam ngoai\b',q):
            start=pd.Timestamp(current['start']);end=pd.Timestamp(current['end'])
            expected={'start':str((start-pd.DateOffset(years=1)).date()),
                      'end':str((end-pd.DateOffset(years=1)).date())}
            if previous!=expected:
                errors.append('Same-period-last-year baseline is not aligned by year')
        mtd=bool(re.search(r'\b(?:tu dau|tu mung 1|tu ngay 1|thang nay).*(?:hom nay|hnay|toi gio|toi het hom nay)\b',q))
        same_previous=bool(re.search(r'\bcung ky thang (?:truoc|roi)\b',q))
        if mtd and same_previous:
            asof=pd.Timestamp(as_of).normalize();prior_end=asof-pd.DateOffset(months=1)
            expected_current={'start':str(asof.replace(day=1).date()),'end':str(asof.date())}
            expected_previous={'start':str(prior_end.replace(day=1).date()),'end':str(prior_end.date())}
            if current!=expected_current or previous!=expected_previous:
                errors.append('Month-to-date comparison is not aligned to the same prior-month days')
    return errors

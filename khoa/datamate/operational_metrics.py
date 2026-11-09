"""Conservative operational candidates with explicit source/grain checks.

Only completely bound, recognized requests may use deterministic contracts. No
labels or IDs from any evaluation split are read by this module.
"""
import re
import pandas as pd

from .cleaning import col_key,key_text,person_key
from .helpers import Period,round_money
from .semantic import _mapping,_ids
from .extended_metrics import InsufficientEvidence,_known_rules,_dates,_numbers
from .intent_rules import normalized
from .sop import parse_time_expr


def _column(frame,names):
    cols={col_key(c):c for c in frame.columns}
    return next((cols[name] for name in names if name in cols),None)


def debt_ledger(tables,views,readme=''):
    """Bind a unique order header and dated receipt journal; never use final 'paid' fields."""
    if views is None or not views.valid('orders') or not views.valid('order_identity'):
        raise InsufficientEvidence('Debt requires audited order headers')
    order_source=views.report['mapping']['orders']
    frame=tables[order_source['table']]; mapping=order_source['columns']
    key=mapping.get('order_id'); date=mapping.get('order_date')
    total=_column(frame,('tong thanh toan','tong sau giam gia','tong bill','tong don','phai thu','tong tien'))
    if not key or not date or not total: raise InsufficientEvidence('Invoice grand total/date/key not bound')
    ids=_ids(frame[key])
    if ids.eq('').any() or ids.duplicated().any(): raise InsufficientEvidence('Debt requires one unique header per invoice')
    if not mapping.get('pay_kind'): raise InsufficientEvidence('Debt payment classification missing')
    headers=pd.DataFrame({'order_id':ids,'order_date':_dates(frame,date),'total':frame[total]})
    attrs=views.orders.set_index('order_id')
    for c in ('status_kind','pay_kind','channel','customer_key','customer_name'):
        headers[c]=headers['order_id'].map(attrs[c])
    if headers['status_kind'].isna().any(): raise InsufficientEvidence('Header identity does not cover debt source')
    headers=_numbers(headers,['total'])
    if headers['total'].lt(0).any(): raise InsufficientEvidence('Negative invoice total needs explicit policy')
    candidates=[]
    for name,payments in tables.items():
        label=key_text(name).replace(' ','')
        if not any(token in label for token in ('thanhtoan','soquy','phieuthu','receipts','payments')): continue
        pm=_mapping(payments,readme)
        day=pm.get('payment_ts') or _column(payments,('ngay gio thu','thoi gian thu','ngay thu','ngay thanh toan','ngay tt'))
        amount=pm.get('payment_amount')
        if not day or not amount: continue
        references=[]
        for c in payments:
            if not re.search(r'\b(?:ma|so|id|bill|order)\b',col_key(c)): continue
            values=_ids(payments[c])
            if len(values) and values.ne('').all() and values.isin(set(ids)).all(): references.append(c)
        if len(references)!=1: continue
        # "Mã giao dịch" can mean invoice FK while "Mã GD" is the receipt ID.
        # Bind the FK by referential integrity before selecting a distinct receipt key.
        receipt=_column(payments.drop(columns=references),
            ('ma phieu thu','ma phieu','phieu thu','ma gd','ma giao dich','so ct'))
        if not receipt: continue
        payment_ids=_ids(payments[receipt])
        if payment_ids.eq('').any() or payment_ids.duplicated().any(): continue
        rows=pd.DataFrame({'order_id':_ids(payments[references[0]]),'payment_date':_dates(payments,day),
                           'amount':payments[amount]})
        rows=_numbers(rows,['amount'])
        if rows['amount'].lt(0).any(): raise InsufficientEvidence('Receipt refunds require separate policy')
        candidates.append((name,rows))
    if len(candidates)!=1: raise InsufficientEvidence('Dated receipt ledger is not uniquely bound')
    name,payments=candidates[0]
    if payments['payment_date'].lt(payments['order_id'].map(headers.set_index('order_id')['order_date'])).any():
        raise InsufficientEvidence('Receipt predates its invoice')
    paid_column=_column(frame,('khach da tra','da thu','da thanh toan','khach tra','thanh toan','da tra'))
    reconciled=False
    if paid_column:
        paid=pd.to_numeric(frame[paid_column],errors='coerce')
        journal_paid=headers['order_id'].map(payments.groupby('order_id')['amount'].sum()).fillna(0)
        reconciled=bool(paid.notna().all() and paid.ge(0).all() and (paid-journal_paid).abs().le(.01).all())
        if not reconciled: raise InsufficientEvidence('Receipt journal does not reconcile to invoice paid totals')
    return headers,payments,{'header_table':order_source['table'],'receipt_table':name,'grand_total_column':total,
                            'journal_reconciled':reconciled,'paid_check_column':paid_column}


def delivery_events(tables):
    """One row per (invoice, delivery sequence), never one row per shipped item."""
    candidates=[]
    for name,frame in tables.items():
        if not re.search(r'giao|delivery|shipment',key_text(name)): continue
        order=_column(frame,('ma don hang','ma bill','order id'))
        trip=_column(frame,('lan giao','luot giao','dot giao','shipment id'))
        date=_column(frame,('ngay giao hang','ngay cho','ngay giao','delivery date'))
        if order and trip and date: candidates.append((name,frame,order,trip,date))
    if len(candidates)!=1: raise InsufficientEvidence('Delivery source/grain not unique')
    name,frame,order,trip,date=candidates[0]
    keys=frame[[order,trip]].map(lambda x: '' if pd.isna(x) else str(x).strip())
    if keys.eq('').any().any(): raise InsufficientEvidence('Delivery event keys missing')
    grain=pd.DataFrame({'order_id':_ids(frame[order]),'delivery_sequence':_ids(frame[trip]),
                        'delivery_date':_dates(frame,date)})
    if grain.groupby(['order_id','delivery_sequence'])['delivery_date'].nunique().gt(1).any():
        raise InsufficientEvidence('Delivery event spans multiple dates')
    return grain.drop_duplicates().reset_index(drop=True),{'source':name,'grain':[order,trip],'date_column':date}


def execution_views(tables,views,readme=''):
    """Expose the same audited bindings to generated SQL and Pandas, with no answers."""
    result={}; report={}
    for kind in ('debt','delivery'):
        try:
            if kind=='debt':
                headers,receipts,evidence=debt_ledger(tables,views,readme)
                result.update(dm_debt_invoices=headers,dm_debt_receipts=receipts)
            else:
                events,evidence=delivery_events(tables)
                result['dm_delivery_events']=events
            report[kind]=evidence
        except (InsufficientEvidence,KeyError,TypeError,ValueError) as exc:
            report[kind]={'unavailable':str(exc)}
    collisions=set(result)&set(tables)
    if collisions:
        return {},{'unavailable':'Operational alias collides with source table'}
    return result,report


def outstanding(headers,payments,cutoff):
    cutoff=pd.Timestamp(cutoff).normalize()
    h=headers.loc[headers['order_date'].le(cutoff) & headers['status_kind'].ne('huy') &
        headers['pay_kind'].ne('cod') & ~headers['channel'].map(key_text).str.contains(
            r'shopee|lazada|tiki|tiktok|marketplace|san tmdt',regex=True)].copy()
    paid=payments.loc[payments['payment_date'].le(cutoff)].groupby('order_id')['amount'].sum()
    h['balance']=(h['total']-h['order_id'].map(paid).fillna(0)).clip(lower=0)
    return h


def propose(question,views,tables,rulebook,calendar,readme=''):
    text=key_text(normalized(question['question']))
    # Restrict these common debt/delivery typos to this recognizer, never mutate
    # entity values or the source tables used for binding.
    for typo,word in {'nhiu':'nhieu','nowj':'no','ddeens':'den','ddax':'da','chiuj':'chiu'}.items():
        text=re.sub(r'\b'+typo+r'\b',word,text)
    hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
    if re.search(r'\b(?:dot|luot) (?:giao|hang)\b',text) and re.search(r'\b(?:giao|cho)\b',text):
        # Generic "giao ... cho khách" is not a named customer filter.
        scope=re.sub(r'cho khach(?: hang)?(?=\s*(?:nhi|nhe|ha|a|vay|z)?[?.!,]*$)','',text)
        if re.search(r'nhan vien|khach|nhom|san pham|mat hang|khu vuc|chua giao|bien so|nguoi giao|tung ngay|moi ngay|\b(?:rieng|chi|tai|o)\b',scope): return None
        _known_rules(rulebook,('giao nhieu dot',))
        if len(hints)!=1: raise InsufficientEvidence('Delivery requires one period')
        period=Period(hints[0]['start'],hints[0]['end'])
        if period.end>pd.Timestamp(question['as_of_date']): raise InsufficientEvidence('Future delivery period')
        events,evidence=delivery_events(tables)
        days=events['delivery_date']
        if days.empty or period.end<days.min() or period.start>days.max():
            raise InsufficientEvidence('Delivery period outside data coverage')
        value=int(period.mask(days).sum())
        return {'type':'number','answer':value},{'metric':'delivery_events',**evidence,
            'contract':'delivery_event_count_v1','release_direct':True,
            'period':{'start':str(period.start.date()),'end':str(period.end.date())}}
    if not re.search(r'cong no|con no|khach.*no.*(?:nhieu|lon) nhat|khach tra no|thu no|mua chiu|ghi no them',text):
        return None
    if re.search(r'\b(?:nhom|nu|nam gioi|nhan vien|chi nhanh|kenh|tien mat|chuyen khoan|qua han|dien thoai|dia chi|email|rieng|chi|tai)\b',text):
        return None  # Unsupported explicit subsets must not become a whole-shop total/top.
    _known_rules(rulebook,('don duoc tinh vao no','no mot don tai ngay x','no theo khach',
                          'don cod don ban qua san tmdt','xac dinh khach'))
    headers,payments,evidence=debt_ledger(tables,views,readme)
    if re.search(r'khach tra no|thu no|tra bot no|mua chiu them|ghi no them',text):
        _known_rules(rulebook,('no them tra no thu no trong ky',))
        if len(hints)!=1: raise InsufficientEvidence('Debt cashflow requires one period')
        period=Period(hints[0]['start'],hints[0]['end'])
        if period.end>pd.Timestamp(question['as_of_date']): raise InsufficientEvidence('Future debt cashflow period')
        selected=headers.loc[headers['status_kind'].ne('huy') & headers['pay_kind'].eq('ghi_no') &
            ~headers['channel'].map(key_text).str.contains(r'shopee|lazada|tiki|tiktok|marketplace|san tmdt',regex=True)].copy()
        customer=re.search(r'khach (?:hang )?(.+?) (?:mua chiu|ghi no) them',text)
        named_keys=set()
        for key,name in selected[['customer_key','customer_name']].drop_duplicates().itertuples(index=False,name=None):
            label=person_key(name)
            if key and label and ' '+label+' ' in ' '+person_key(text)+' ':named_keys.add(key)
        if customer:
            match=selected.loc[selected['customer_name'].map(person_key).eq(person_key(customer[1]))]
            keys=set(match['customer_key'])-{''}
            if len(keys)!=1: raise InsufficientEvidence('Debt cashflow customer not uniquely bound')
            selected=selected.loc[selected['customer_key'].isin(keys)]
        elif named_keys:
            if len(named_keys)!=1:raise InsufficientEvidence('Debt cashflow customer is ambiguous')
            selected=selected.loc[selected['customer_key'].isin(named_keys)]
        elif re.search(r'khach (?!tra no|hang|mua chiu|tra bot)',text): return None
        elif not re.search(r'cua hang|shop|quan|tiem|khach tra no|thu no',text):return None
        journal=payments.loc[payments['order_id'].isin(selected['order_id'])].copy()
        journal['order_date']=journal['order_id'].map(selected.set_index('order_id')['order_date'])
        repaid=journal.loc[period.mask(journal['payment_date']) & journal['payment_date'].gt(journal['order_date']),'amount'].sum()
        if re.search(r'mua chiu them|no them',text):
            placed=selected.loc[period.mask(selected['order_date'])]
            same_day=journal.loc[journal['payment_date'].eq(journal['order_date'])].groupby('order_id')['amount'].sum()
            added=(placed['total']-placed['order_id'].map(same_day).fillna(0)).clip(lower=0).sum()
            asks_repaid=re.search(r'tra no|tra bot no|tra duoc|tra dc|tra bot|thu no',text)
            if not asks_repaid:
                return {'type':'number','answer':round_money(added)},{'metric':'debt_added',**evidence,
                    'contract':'dated_debt_added_v1','release_direct':evidence['journal_reconciled']}
            values=[round_money(added),round_money(repaid)]
            order_text=re.split(r'\b(?:hai so|2 so|theo thu tu)\b',text)[-1] if re.search(r'\b(?:hai so|2 so|theo thu tu)\b',text) else text
            first_added=re.search(r'mua chiu them|no them',order_text)
            first_paid=re.search(r'tra no|tra bot no|tra duoc|tra dc|tra bot|thu no|\btra\b',order_text)
            if first_added and first_paid and first_paid.start()<first_added.start():values.reverse()
            return {'type':'list','answer':values},{'metric':'debt_cashflow_pair',**evidence,
                'contract':'dated_debt_cashflow_v1','release_direct':evidence['journal_reconciled']}
        return {'type':'number','answer':round_money(repaid)},{'metric':'debt_repayments',**evidence,
            'contract':'dated_debt_repayments_v1','release_direct':evidence['journal_reconciled']}
    # Narrow whole-shop top-k request; named customers, age constraints and repayment
    # questions keep the general SQL/Pandas path instead of silently losing a filter.
    match=re.search(r'\b(\d{1,2})\s*khach\b',text)
    if match and not re.search(r'(?:no|cong no).*(?:nhieu|lon) nhat',text): return None
    age=re.search(r'\b(qua|tren|hon|tu) (\d+) ngay\b',text)
    count=bool(re.search(r'bao nhieu khach|so khach|may khach',text))
    total=bool(re.search(r'tong|tong cong|bao nhieu tien|bao nhieu tinh den',text))
    if not match and not (count or total):return None
    if re.search(r'qua han|khach (?:ten|ma)|no them|tra bot|tra no|\b(?:sdt|dia chi|dien thoai)\b',text):return None
    generic=re.sub(r'\bkhach hang\b','khach',text)
    if not match and re.search(r'\bkhach (?!con (?:cong )?no|cong no|dang no|no\b)',generic):return None
    if len(hints)!=1 or hints[0]['start']!=hints[0]['end']:
        raise InsufficientEvidence('Debt snapshot requires one exact cutoff')
    cutoff=pd.Timestamp(hints[0]['end'])
    if cutoff>pd.Timestamp(question['as_of_date']): raise InsufficientEvidence('Future debt cutoff')
    if cutoff<headers['order_date'].min(): raise InsufficientEvidence('Debt cutoff predates invoice source')
    chosen=outstanding(headers,payments,cutoff)
    if age:
        _known_rules(rulebook,('tuoi no',))
        days=(cutoff-chosen['order_date']).dt.days
        chosen=chosen.loc[days.ge(int(age[2])) if age[1]=='tu' else days.gt(int(age[2]))]
    if not match:
        value=int(chosen.loc[chosen['balance'].gt(0)&chosen['customer_key'].fillna('').ne(''),'customer_key'].nunique()) if count else round_money(chosen['balance'].sum())
        return {'type':'number','answer':value},{'metric':'debt_customer_count' if count else 'debt_total',**evidence,
            'cutoff':str(cutoff.date()),'contract':'dated_debt_aggregate_v1','release_direct':evidence['journal_reconciled']}
    known=chosen.loc[chosen['customer_key'].fillna('').ne('') & chosen['balance'].gt(0)]
    if known['customer_name'].fillna('').map(person_key).eq('').any():
        raise InsufficientEvidence('Positive customer debt lacks a display name')
    labels=known.groupby('customer_key')['customer_name'].nunique()
    if labels.gt(1).any(): raise InsufficientEvidence('Customer debt names ambiguous')
    grouped=known.groupby('customer_key',as_index=False).agg(balance=('balance','sum'),name=('customer_name','first'))
    grouped=grouped.sort_values(['balance','customer_key'],ascending=[False,True],kind='stable').head(int(match[1]))
    result={'columns':['khach_hang','so_tien_no'],'rows':[[row['name'],round_money(row['balance'])] for _,row in grouped.iterrows()]}
    return {'type':'table','answer':result},{'metric':'customer_debt_top',**evidence,'cutoff':str(cutoff.date()),
        'contract':'customer_debt_snapshot_v1','release_direct':evidence['journal_reconciled']}

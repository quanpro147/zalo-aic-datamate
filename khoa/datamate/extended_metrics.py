"""Conservative, evidence-bearing primitives for new retail metric families.

No data source or business-specific rule is inferred by these functions. Callers must
bind a canonical frame and prove the rulebook, periods, units and source completeness.
"""
from dataclasses import dataclass
import re
import numpy as np
import pandas as pd
from .cleaning import key_text
from .helpers import Period, round_money, pct_change
from .rule_variants import _rows, NORMALIZED, COMMON


class InsufficientEvidence(ValueError):
    pass


@dataclass(frozen=True)
class MetricResult:
    value: object
    evidence: dict


def asks_top_gross_profit(text):
    """Recognize an entity ranking request rather than a shop-wide total."""
    text=key_text(text)
    entity=bool(re.search(r'\b(?:mat hang|san pham|sp|hang|mon)\b',text))
    profit=bool(re.search(r'\b(?:lai gop|loi nhuan gop)\b',text))
    superlative=bool(re.search(r'\b(?:cao|nhieu|lon|loi)\s+(?:nhat|nhut)\b|\btop\b|\bdan dau\b',text))
    return entity and profit and superlative


def _columns(frame, columns):
    missing=set(columns)-set(frame.columns)
    if missing: raise InsufficientEvidence('Missing columns: '+', '.join(sorted(missing)))


def _numbers(frame, columns):
    _columns(frame,columns)
    result=frame.copy()
    for column in columns:
        values=pd.to_numeric(result[column],errors='coerce')
        if values.isna().any() or not np.isfinite(values.to_numpy(dtype=float)).all():
            raise InsufficientEvidence('Invalid numeric values: '+column)
        result[column]=values
    return result


def _dates(frame, column):
    _columns(frame,[column])
    values=pd.to_datetime(frame[column],errors='coerce')
    if values.isna().any(): raise InsufficientEvidence('Invalid dates: '+column)
    return values.dt.normalize()


def slow_mover_count(facts, period):
    """Count products sold before the period and not during it, using valid sales only."""
    _columns(facts,['order_id','order_date','product_code','product_name'])
    dates=_dates(facts,'order_date')
    selected=facts.loc[~facts['product_name'].map(key_text).eq('phi phuc vu')].copy()
    dates=dates.loc[selected.index]
    if selected['product_code'].isna().any() or selected['product_code'].astype(str).str.strip().eq('').any():
        raise InsufficientEvidence('Product identity missing')
    previous=set(selected.loc[dates<period.start,'product_code'].astype(str))
    if not previous: raise InsufficientEvidence('No audited sales history before period')
    current=set(selected.loc[period.mask(dates),'product_code'].astype(str))
    return MetricResult(len(previous-current),{'previous_products':len(previous),'period_products':len(current),
                                              'period_start':str(period.start.date()),'period_end':str(period.end.date())})


def gross_profit(lines):
    """Line amounts and costs expressed in the actual sold unit, not the base unit."""
    lines=_numbers(lines,['line_amount','qty','cost_unit'])
    if (lines['qty']<0).any() or (lines['cost_unit']<0).any():
        raise InsufficientEvidence('Negative quantity or unit cost requires explicit rule')
    sales=float(lines['line_amount'].sum()); cost=float((lines['qty']*lines['cost_unit']).sum())
    return MetricResult(round_money(sales-cost),{'sales':sales,'cost':cost,'lines':len(lines),'quantity_unit':'sold'})


def net_profit(lines, expenses):
    gross=gross_profit(lines)
    expenses=_numbers(expenses,['amount'])
    total=float(expenses['amount'].sum())
    return MetricResult(round_money(gross.evidence['sales']-gross.evidence['cost']-total),
                        {**gross.evidence,'expenses':total,'expense_rows':len(expenses)})


def purchase_total(rows, period):
    """Sum unique purchase headers; cancelled documents are excluded by caller."""
    _columns(rows,['purchase_id','purchase_date','amount'])
    if rows['purchase_id'].isna().any() or rows['purchase_id'].astype(str).str.strip().eq('').any() or rows['purchase_id'].duplicated().any():
        raise InsufficientEvidence('Purchase headers require unique nonempty IDs')
    dates=_dates(rows,'purchase_date'); numeric=_numbers(rows,['amount'])
    chosen=numeric.loc[period.mask(dates)]
    return MetricResult(round_money(chosen['amount'].sum()),{'purchase_headers':len(chosen)})


def weighted_purchase_price(rows):
    """Quantity-weighted purchase price for one product and one purchase unit."""
    rows=_numbers(rows,['qty','unit_price'])
    if rows.empty: raise InsufficientEvidence('No matching purchase line')
    if (rows['qty']<=0).any() or (rows['unit_price']<0).any():
        raise InsufficientEvidence('Purchase quantity must be positive and price nonnegative')
    qty=float(rows['qty'].sum())
    value=float((rows['qty']*rows['unit_price']).sum()/qty)
    return MetricResult(round_money(value),{'purchase_lines':len(rows),'purchase_quantity':qty,
                                             'weighted_amount':float((rows['qty']*rows['unit_price']).sum())})


def debt_total(headers, payments, cutoff):
    """Compute positive outstanding balances after caller applies rulebook exclusions."""
    _columns(headers,['order_id','order_date','total'])
    _columns(payments,['payment_id','order_id','payment_date','amount'])
    if headers['order_id'].isna().any() or headers['order_id'].duplicated().any():
        raise InsufficientEvidence('Order headers must have unique IDs')
    if payments['payment_id'].isna().any() or payments['payment_id'].duplicated().any() or payments['order_id'].isna().any():
        raise InsufficientEvidence('Payment keys must be present and unique')
    if not payments['order_id'].isin(headers['order_id']).all():
        raise InsufficientEvidence('Payment references unknown header')
    dates=_dates(headers,'order_date'); pdates=_dates(payments,'payment_date')
    headers=_numbers(headers,['total']); payments=_numbers(payments,['amount'])
    cutoff=pd.Timestamp(cutoff).normalize()
    chosen=headers.loc[dates<=cutoff].copy(); paid=payments.loc[pdates<=cutoff]
    sums=paid.groupby('order_id')['amount'].sum()
    balances=(chosen['total']-chosen['order_id'].map(sums).fillna(0)).clip(lower=0)
    return MetricResult(round_money(balances.sum()),{'orders':len(chosen),'payment_rows':len(paid),'positive_orders':int(balances.gt(0).sum())})


def price_effect(sales, change_day, days):
    """Compare base-unit quantities around an already verified price-change date."""
    if isinstance(days,bool) or not isinstance(days,int) or days<1: raise InsufficientEvidence('Invalid day count')
    sales=_numbers(sales,['qty_base']); dates=_dates(sales,'order_date')
    day=pd.Timestamp(change_day).normalize()
    before=Period(day-pd.Timedelta(days=days),day-pd.Timedelta(days=1))
    after=Period(day,day+pd.Timedelta(days=days-1))
    a=float(sales.loc[before.mask(dates),'qty_base'].sum()); b=float(sales.loc[after.mask(dates),'qty_base'].sum())
    if not a: raise InsufficientEvidence('Zero baseline')
    return MetricResult(pct_change(b,a),{'before_qty':a,'after_qty':b,'days':days,'change_day':str(day.date())})


def selling_price(lines):
    """Resolve one base-unit list price from sale lines on one product/day.

    ``unit_price`` is the price of the sold unit.  ``qty / qty_base`` is therefore
    the exact conversion back to one base unit.  Multiple observed base prices are
    deliberately rejected instead of averaged.
    """
    lines=_numbers(lines,['unit_price','qty','qty_base'])
    if lines.empty: raise InsufficientEvidence('No matching sale line')
    if (lines['qty']<=0).any() or (lines['qty_base']<=0).any() or (lines['unit_price']<0).any():
        raise InsufficientEvidence('Price conversion requires positive quantities and nonnegative prices')
    base=lines['unit_price']*lines['qty']/lines['qty_base']
    rounded=base.map(round_money)
    if rounded.nunique()!=1:
        raise InsufficientEvidence('Several base-unit prices exist for the product/day')
    value=int(rounded.iloc[0])
    return MetricResult(value,{'sale_lines':len(lines),'observed_sold_units':int(lines['unit_price'].nunique()),
                               'base_unit_prices':sorted(map(int,rounded.unique()))})


def top_gross_profit(lines):
    """Return the uniquely ranked product with the largest total gross profit."""
    _columns(lines,['product_code','product_name'])
    lines=_numbers(lines,['line_amount','qty','cost_unit'])
    if lines.empty: raise InsufficientEvidence('No valid sales in profit period')
    if lines['product_code'].isna().any() or lines['product_code'].astype(str).str.strip().eq('').any():
        raise InsufficientEvidence('Product identity missing')
    if (lines['qty']<0).any() or (lines['cost_unit']<0).any():
        raise InsufficientEvidence('Negative quantity or unit cost requires explicit rule')
    work=lines[['product_code','product_name']].copy()
    work['_profit']=lines['line_amount']-lines['qty']*lines['cost_unit']
    ranked=work.groupby('product_code',as_index=False)['_profit'].sum()
    ranked=ranked.sort_values(['_profit','product_code'],ascending=[False,True],kind='stable')
    if len(ranked)>1 and np.isclose(ranked.iloc[0]['_profit'],ranked.iloc[1]['_profit']):
        # The rulebook has a deterministic tie-break, but fail closed until the
        # canonical product code is independently audited as the intended code.
        raise InsufficientEvidence('Gross-profit leader is tied')
    code=ranked.iloc[0]['product_code']
    names=work.loc[work['product_code'].eq(code),'product_name'].dropna().astype(str).unique()
    if len(names)!=1: raise InsufficientEvidence('Product name is not unique for winning code')
    return MetricResult(names[0],{'products':len(ranked),'gross_profit':round_money(ranked.iloc[0]['_profit']),
                                  'product_code':str(code)})


def _known_rules(rulebook, dependencies):
    rows=_rows(rulebook)
    for key in (*COMMON,*dependencies):
        known={entry[key] for entry in NORMALIZED.values() if key in entry}
        if not known or rows.get(key) not in known:
            raise InsufficientEvidence('Unrecognized rule: '+key)


def _product_in_question(text, views):
    """Longest exact catalogue name in the question; fuzzy names stay on the code path."""
    names=views.products['name'].dropna().astype(str).unique() if views is not None and len(views.products) else []
    q=' '+key_text(text)+' '
    matches=[(len(key_text(name)),name) for name in names if key_text(name) and ' '+key_text(name)+' ' in q]
    if not matches: return None
    matches.sort(reverse=True,key=lambda row:row[0])
    if len(matches)>1 and matches[0][0]==matches[1][0] and key_text(matches[0][1])!=key_text(matches[1][1]):
        return None
    return matches[0][1]


def _verified_price_change(tables, views, product, day):
    """Prove that ``day`` is an actual upward price event in one history table."""
    date_keys={'ngay ap dung','ngayapdung','effective date','ngay hieu luc'}
    new_keys={'gia moi','giamoi','gia ban le','giabanle','new price'}
    old_keys={'gia cu','giacu','old price'}
    name_keys={'ten hang','tenhang','san pham','tensp','product','product name'}
    code_keys={'ma san pham','masanpham','ma hang hoa','mahanghoa','ma hang','mahang','product code'}
    catalog=views.products.loc[views.products['name'].map(key_text).eq(key_text(product))]
    codes=set(catalog['code'].dropna().astype(str).str.strip()) if len(catalog) else set()
    candidates=[]
    for name,frame in tables.items():
        if not any(token in key_text(name).replace(' ','') for token in ('banggia','lichsugia','pricehistory')): continue
        cols={key_text(col):col for col in frame.columns}
        pick=lambda keys: next((cols[k] for k in keys if k in cols),None)
        date,new,old,pname,pcode=pick(date_keys),pick(new_keys),pick(old_keys),pick(name_keys),pick(code_keys)
        if not date or not new or not (pname or pcode): continue
        dates=_dates(frame,date); values=pd.to_numeric(frame[new],errors='coerce')
        mask=dates.eq(pd.Timestamp(day).normalize())
        if pcode: mask &= frame[pcode].astype(str).str.strip().isin(codes)
        else: mask &= frame[pname].map(key_text).eq(key_text(product))
        hit=frame.loc[mask]
        if len(hit)!=1 or pd.isna(values.loc[hit.index[0]]): continue
        new_value=float(values.loc[hit.index[0]])
        if old:
            prior=pd.to_numeric(hit[old],errors='coerce').iloc[0]
        else:
            same=frame.loc[frame[pcode].astype(str).str.strip().isin(codes)] if pcode else frame.loc[frame[pname].map(key_text).eq(key_text(product))]
            same=same.assign(_event_day=_dates(same,date)).sort_values('_event_day',kind='stable')
            prior_values=pd.to_numeric(same.loc[same['_event_day']<pd.Timestamp(day).normalize(),new],errors='coerce').dropna()
            prior=prior_values.iloc[-1] if len(prior_values) else np.nan
        if pd.notna(prior) and new_value>float(prior):
            candidates.append({'table':name,'old_price':float(prior),'new_price':new_value})
    if not candidates:
        # Flat exports sometimes have no price-history table. A change can still
        # be verified from exactly one base price on D and its latest prior sold
        # date, but never from the question's amounts alone.
        has_history=any(any(token in key_text(n).replace(' ','') for token in ('banggia','lichsugia','pricehistory')) for n in tables)
        if not has_history:
            from .metrics import _facts
            rows=_facts(views)
            rows=rows.loc[rows['product_code'].astype(str).isin(codes)].copy()
            rows=_numbers(rows,['unit_price','qty','qty_base'])
            rows=rows.loc[rows['qty'].ne(0)&rows['qty_base'].ne(0)]
            rows['_base_price']=(rows['unit_price']*rows['qty']/rows['qty_base']).map(round_money)
            rows['_day']=_dates(rows,'order_date')
            on=rows.loc[rows['_day'].eq(day),'_base_price'].unique()
            prior=rows.loc[rows['_day'].lt(day)]
            if len(on)==1 and not prior.empty:
                previous=prior.loc[prior['_day'].eq(prior['_day'].max()),'_base_price'].unique()
                if len(previous)==1 and on[0]>previous[0] and not prior['_base_price'].eq(on[0]).any():
                    candidates.append({'table':'audited_sale_line_prices','old_price':float(previous[0]),'new_price':float(on[0])})
    if len(candidates)!=1: raise InsufficientEvidence('Price increase is not uniquely verified in history')
    return candidates[0]


def _canonical_purchase_lines(tables, views):
    """Bind common header/detail or flat purchase exports by semantic columns.

    The result is accepted only when one source layout is identifiable.  This is a
    deliberately smaller contract than the model-driven code path: it does not infer
    units, product aliases, header totals, or missing document status.
    """
    aliases={
        'id':('ma nhap hang','ma phieu nhap','ma don nhap','so phieu','maphieunhap','madonnhap','purchase id'),
        'date':('thoi gian','ngay nhap','ngay nhap kho','ngay phieu','ngaynhapkho','purchase date'),
        'status':('trang thai','tinh trang','tinhtrang','ghi chu','ghi chu tt','status'),
        'pcode':('ma hang','ma hang hoa','ma sku','ma san pham','mahanghoa','mahang','product code'),
        'pname':('ten hang','ten hang hoa','ten san pham','product','mo ta','tenhang','product name'),
        'unit':('dvt','don vi tinh','dvt nhap','don vi','donvitinh','unit'),
        'qty':('so luong','so luong nhap','sl nhap','sl','soluong','quantity'),
        'price':('don gia','don gia nhap','gia nhap','dongianhap','unit price'),
        'amount':('thanh tien','tri gia','amount','line amount'),
        'row':('stt','so thu tu','sothutu','no.'),
    }
    def mapping(frame):
        cols={key_text(col):col for col in frame.columns}
        return {role:next((cols[x] for x in names if x in cols),None) for role,names in aliases.items()}
    mapped={name:mapping(frame) for name,frame in tables.items()}
    is_purchase=lambda name: any(token in key_text(name).replace(' ','') for token in ('nhaphang','nhap','purchase'))
    catalog=views.products[['code','name']].copy() if views is not None else pd.DataFrame(columns=['code','name'])
    catalog['code']=catalog['code'].astype(str).str.strip()
    code_name=catalog.drop_duplicates('code').set_index('code')['name'] if len(catalog) else pd.Series(dtype=object)
    candidates=[]
    for name,frame in tables.items():
        m=mapped[name]
        if not is_purchase(name) or not all(m.get(x) for x in ('id','date','status','unit','qty')) or not (m.get('pname') or m.get('pcode')) or not (m.get('price') or m.get('amount')):
            continue
        candidates.append((name,frame,m,None))
    headers=[(name,frame,mapped[name]) for name,frame in tables.items() if is_purchase(name) and all(mapped[name].get(x) for x in ('id','date','status'))]
    details=[(name,frame,mapped[name]) for name,frame in tables.items() if is_purchase(name) and all(mapped[name].get(x) for x in ('id','unit','qty'))
             and (mapped[name].get('pname') or mapped[name].get('pcode')) and (mapped[name].get('price') or mapped[name].get('amount'))]
    for hn,h,hm in headers:
        if h[hm['id']].isna().any() or h[hm['id']].astype(str).str.strip().eq('').any() or h[hm['id']].duplicated().any(): continue
        for dn,d,dm in details:
            if hn==dn: continue
            overlap=d[dm['id']].astype(str).isin(set(h[hm['id']].astype(str))).mean()
            if overlap>=.95: candidates.append((dn,d,dm,(hn,h,hm)))
    if len(candidates)!=1: raise InsufficientEvidence('Purchase line source not unique')
    name,detail,dm,header=candidates[0]
    detail=detail.drop_duplicates().copy()
    if dm.get('row') and detail.duplicated([dm['id'],dm['row']]).any():
        raise InsufficientEvidence('Purchase detail grain is not unique')
    if header:
        hn,h,hm=header
        joined=detail.merge(h[[hm['id'],hm['date'],hm['status']]],left_on=dm['id'],right_on=hm['id'],how='left',validate='many_to_one')
        date_col,status_col=hm['date'],hm['status']
        if joined[date_col].isna().any(): raise InsufficientEvidence('Purchase headers do not cover all details')
        source=f'{hn}+{name}'
    else:
        joined=detail;date_col,status_col=dm['date'],dm['status'];source=name
    result=pd.DataFrame({'purchase_id':joined[dm['id']].astype(str).str.strip(),
        'purchase_date':_dates(joined,date_col),'status':joined[status_col].map(key_text),
        'unit':joined[dm['unit']].astype(str),'qty':pd.to_numeric(joined[dm['qty']],errors='coerce')})
    if dm.get('pname'): result['product_name']=joined[dm['pname']].astype(str)
    else: result['product_name']=joined[dm['pcode']].astype(str).str.strip().map(code_name)
    if result['product_name'].isna().any(): raise InsufficientEvidence('Purchase product codes do not fully map to catalogue')
    if dm.get('price'): result['unit_price']=pd.to_numeric(joined[dm['price']],errors='coerce')
    else:
        amount=pd.to_numeric(joined[dm['amount']],errors='coerce')
        result['unit_price']=amount/result['qty']
    if result[['qty','unit_price']].isna().any().any(): raise InsufficientEvidence('Invalid purchase quantity/price')
    result=result.loc[~result['status'].str.contains(r'\bhuy\b|cancel',regex=True,na=False)].copy()
    return result,source


def propose(question, views, tables, rulebook, calendar):
    """Return a narrowly recognized candidate and evidence; no gold and no release decision.

    Initial enabled templates cover whole-shop slow-mover counts and gross/net profit.
    Other families remain available as explicit primitives, not guessed from raw tables.
    """
    import re
    from .intent_rules import normalized
    from .metrics import _facts
    from .sop import parse_time_expr
    text=key_text(normalized(question['question'])).strip()
    product=_product_in_question(question['question'],views)
    price=bool(re.search(r'\b(?:gia ban|don gia)\b',text)) and 'tang gia' not in text and 'gia nhap' not in text
    effect='tang gia' in text and bool(re.search(r'\b\d+ ngay\b',text))
    slow=bool(re.fullmatch(r'(?:dem giup toi |dem |cho toi |cho minh )?(?:so |bao nhieu |may )?(?:mat hang|mon|san pham|hang) (?:ban cham den muc )?(?:trong )?\d+ ngay gan nhat (?:khong|ko) ban (?:duoc |dc )?(?:lan nao|cai nao)',text))
    slow |= bool(re.fullmatch(r'(?:trong )?\d+ ngay gan nhat co (?:bao nhieu|bao nhiu|may) (?:mat hang|mon|san pham|hang) (?:e )?(?:khong|ko) ban (?:duoc |dc )?(?:lan nao|cai nao)',text))
    slow |= bool(not effect and not product and re.search(r'\b(?:mat hang|san pham|hang)\b.*\b(?:e|khong|ko)\b.*(?:ban|mua)',text) and
                 not re.search(r'cua (?:nhan vien|khach|nhom|nha cung cap)',text))
    slow |= bool(not effect and not product and re.search(r'\b(?:mat hang|san pham)\b.*\b(?:ban|mua) (?:khong|ko) (?:duoc|dc)',text) and
                 not re.search(r'cua (?:nhan vien|khach|nhom|nha cung cap)',text))
    # A prescription subset ("hang khong ke don") is not unsold stock.
    if re.search(r'\b(?:khong|ko)\s+ke don\b|\bthuoc (?:khong|ko) ke don\b',text):
        slow=False
    month=r'(?:(?:thang|th|t)\s*)?\d{1,2} (?:nam )?\d{2,4}'
    ending=r'(?: la| duoc| dc)? (?:bao nhieu|bao nhiu|bnhiu|bn|nhieu|may)(?: tien)?(?: vay| z| nhi| nhe)?'
    profit=bool(re.fullmatch(r'(?:tong |tinh |cho toi )?(?:lai gop|lai rong|loi nhuan gop|loi nhuan rong)(?: cua quan| cua tiem| cua hang)?(?: trong)? '+month+r'(?:'+ending+r')?',text))
    top_profit=asks_top_gross_profit(text)
    purchase_avg=('gia nhap' in text or 'nhap vao gia' in text) and 'binh quan' in text
    purchase=bool(re.fullmatch(r'(?:tong |tinh |cho toi )?(?:tien nhap hang|tong tien nhap hang|chi phi nhap hang)(?: trong)? '+month+r'(?:'+ending+r')?',text))
    if not any((price,effect,slow,profit,top_profit,purchase_avg,purchase)): return None
    if price or effect:
        if not product: raise InsufficientEvidence('Product is not an exact catalogue mention')
        if views is None or not all(views.valid(x) for x in ('orders','lines','order_identity')):
            raise InsufficientEvidence('Audited sales and identity views are required')
        if views.report.get('roles',{}).get('lines',{}).get('join_rate')!=1:
            raise InsufficientEvidence('Sales line join is incomplete')
        facts=_facts(views)
        product_codes=set(views.products.loc[views.products['name'].map(key_text).eq(key_text(product)),'code'].astype(str))
        selected=facts.loc[facts['product_code'].astype(str).isin(product_codes)].copy()
        hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
        days=[hint for hint in hints if hint['start']==hint['end']]
        if len(days)!=1: raise InsufficientEvidence('Expected exactly one event day')
        day=pd.Timestamp(days[0]['start']).normalize()
        if day>pd.Timestamp(question['as_of_date']).normalize(): raise InsufficientEvidence('Event is after as-of date')
        if price:
            _known_rules(rulebook,('gia ban x ngay d','don vi co ban don vi lon'))
            rows=selected.loc[selected['order_date'].eq(day)]
            result=selling_price(rows)
            return {'type':'number','answer':result.value},{'metric':'selling_price','release_direct':True,
                'contract':'sales-price/base-unit@1', 'product':product,'day':str(day.date()),**result.evidence}
        _known_rules(rulebook,('hieu ung tang gia','phan tram thay doi tang truong','don vi co ban don vi lon'))
        match=re.search(r'\b(\d{1,3}) ngay\b',text)
        if not match: raise InsufficientEvidence('Comparison window is missing')
        window=int(match[1])
        change=_verified_price_change(tables,views,product,day)
        valid=selected.loc[selected['order_id'].isin(views._metric_valid_ids)].copy()
        observed=_dates(valid,'order_date')
        if observed.empty or observed.min()>day-pd.Timedelta(days=window) or observed.max()<day+pd.Timedelta(days=window-1):
            raise InsufficientEvidence('Price-effect windows are not fully covered')
        result=price_effect(valid,day,window)
        return {'type':'percent','answer':result.value},{'metric':'price_effect','release_direct':True,
            'contract':'price-event/two-window@1','product':product,**change,**result.evidence}
    if purchase_avg:
        if not product: raise InsufficientEvidence('Product is not an exact catalogue mention')
        _known_rules(rulebook,('gia nhap binh quan mot mat hang trong thang',))
        hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
        if len(hints)!=1: raise InsufficientEvidence('Expected exactly one purchase period')
        period=Period(hints[0]['start'],hints[0]['end'])
        if period.end>pd.Timestamp(question['as_of_date']).normalize(): raise InsufficientEvidence('Period extends beyond as-of')
        lines,source=_canonical_purchase_lines(tables,views)
        selected=lines.loc[period.mask(lines['purchase_date']) & lines['product_name'].map(key_text).eq(key_text(product))].copy()
        units=[unit for unit in selected['unit'].dropna().astype(str).unique()
               if re.search(r'\b'+re.escape(key_text(unit))+r'\b',text)]
        if len(units)!=1: raise InsufficientEvidence('Requested purchase unit is not unique')
        selected=selected.loc[selected['unit'].map(key_text).eq(key_text(units[0]))]
        result=weighted_purchase_price(selected)
        return {'type':'number','answer':result.value},{'metric':'weighted_purchase_price','release_direct':True,
            'contract':'purchase/weighted-unit-price@1','source':source,
            'product':product,'unit':units[0],'period_start':str(period.start.date()),
            'period_end':str(period.end.date()),**result.evidence}
    if purchase:
        _known_rules(rulebook,('tien nhap hang trong ky',))
        hints=parse_time_expr(question['question'],question['as_of_date'],calendar)['periods']
        if len(hints)!=1: raise InsufficientEvidence('Expected exactly one purchase period')
        period=Period(hints[0]['start'],hints[0]['end'])
        if period.end>pd.Timestamp(question['as_of_date']).normalize(): raise InsufficientEvidence('Period extends beyond as-of')
        sources=[]
        for name,frame in tables.items():
            label=key_text(name).replace(' ','')
            if not ('nhaphang' in label or 'phieunhap' in label or 'purchase' in label): continue
            cols={key_text(c):c for c in frame.columns}
            def col(names): return next((cols[x] for x in names if x in cols),None)
            identifier=col(('ma phieu','so phieu','ma phieu nhap','purchase id','purchase_id'))
            date=col(('ngay nhap','ngay phieu','ngay lap','purchase date','purchase_date'))
            amount=col(('tong tien','tong cong','tong tien nhap','purchase total','total amount'))
            status=col(('trang thai','tinh trang','status'))
            if identifier and date and amount and status: sources.append((name,frame,identifier,date,amount,status))
        if len(sources)!=1: raise InsufficientEvidence('Purchase header source not unique')
        name,frame,identifier,date,amount,status=sources[0]
        labels=frame[status].map(key_text)
        known=labels.str.fullmatch(r'(?:hoan thanh|hoan tat|da nhap|thanh cong|completed|complete|received|huy|da huy|cancelled|canceled)')
        if not known.all(): raise InsufficientEvidence('Unrecognized purchase status')
        canonical=frame.loc[~labels.isin(['huy','da huy','cancelled','canceled']),[identifier,date,amount]].rename(
            columns={identifier:'purchase_id',date:'purchase_date',amount:'amount'})
        dates=_dates(canonical,'purchase_date')
        if dates.empty or period.end<dates.min() or period.start>dates.max():
            raise InsufficientEvidence('Purchase period outside observed dates')
        result=purchase_total(canonical,period)
        return {'type':'number','answer':result.value},{'metric':'purchase_total','table':name,**result.evidence}
    if views is None or not all(views.valid(x) for x in ('orders','lines','order_identity')):
        raise InsufficientEvidence('Sales views or order identity are not audited')
    if views.report.get('roles',{}).get('lines',{}).get('join_rate')!=1:
        raise InsufficientEvidence('Sales line join is incomplete')
    if not views.report.get('roles',{}).get('product_components',{'ok':True}).get('ok'):
        raise InsufficientEvidence('Composite product cells need decomposition')
    deps=('mat hang khong ban duoc trong ky e','mat hang') if slow else ('lai gop',)
    net=profit and ('rong' in text)
    if net: deps+=('lai rong mot thang',)
    _known_rules(rulebook,deps)
    hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
    if slow and len(hints)==2 and re.search(r'\btu\b.+\bden\b',text):
        hints=[{'start':hints[0]['start'],'end':hints[1]['end']}]
    if len(hints)!=1: raise InsufficientEvidence('Expected exactly one period')
    period=Period(hints[0]['start'],hints[0]['end'])
    if period.end>pd.Timestamp(question['as_of_date']).normalize():
        raise InsufficientEvidence('Period extends beyond as-of date')
    facts=_facts(views)
    valid=facts.loc[facts['order_id'].isin(views._metric_valid_ids)].copy()
    dates=_dates(valid,'order_date')
    if dates.empty or period.end<dates.min() or period.start>dates.max():
        raise InsufficientEvidence('Period is outside observed sales dates')
    if slow:
        result=slow_mover_count(valid,period)
        return {'type':'number','answer':result.value}, {'metric':'slow_mover_count','release_direct':True,
            'contract':'sales/previous-minus-period-products@1',**result.evidence}
    lines=valid.loc[period.mask(dates)]
    if lines.empty: raise InsufficientEvidence('No valid sales for profit period')
    if top_profit:
        result=top_gross_profit(lines)
        return {'type':'string','answer':result.value},{'metric':'top_gross_profit',**result.evidence,
            'period_start':str(period.start.date()),'period_end':str(period.end.date())}
    if net:
        matches=[]
        for name,frame in tables.items():
            label=key_text(name).replace(' ','')
            if 'chiphi' not in label and 'expense' not in label: continue
            cols={key_text(c):c for c in frame.columns}
            date=next((cols[x] for x in ('ngay chi','ngay','expense date','date') if x in cols),None)
            amount=next((cols[x] for x in ('so tien','tien','amount','expense amount') if x in cols),None)
            if date and amount: matches.append((name,frame,date,amount))
        if len(matches)!=1: raise InsufficientEvidence('Expense ledger not uniquely identified')
        name,frame,date,amount=matches[0]
        days=_dates(frame,date)
        if days.empty or period.end<days.min() or period.start>days.max():
            raise InsufficientEvidence('Expense period outside ledger coverage')
        expenses=frame.loc[period.mask(days),[amount]].rename(columns={amount:'amount'})
        result=net_profit(lines,expenses)
    else:
        result=gross_profit(lines)
    evidence={'metric':'net_profit' if net else 'gross_profit',**result.evidence,
              'period_start':str(period.start.date()),'period_end':str(period.end.date())}
    if net: evidence['expense_table']=name
    return {'type':'number','answer':result.value},evidence

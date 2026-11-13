"""Cross-industry bindings and conservative metric contracts.

Bindings depend on source columns, keys, units and runtime documentation. They
never depend on a business/question ID or a reference answer.
"""
import re
import numpy as np
import pandas as pd

from .cleaning import col_key,key_text
from .semantic import _ids,_mapping
from .helpers import Period,round_money,round2
from .extended_metrics import (InsufficientEvidence,_known_rules,_numbers,_dates,
    _product_in_question,gross_profit,net_profit,top_gross_profit,asks_top_gross_profit)
from .intent_rules import normalized
from .sop import parse_time_expr


def column(frame,*names):
    matches=[c for c in frame if col_key(c) in names]
    if len(matches)>1: raise InsufficientEvidence('Ambiguous column: '+str(matches))
    return matches[0] if matches else None


def unique(rows,key,what):
    if rows[key].eq('').any() or rows[key].isna().any() or rows[key].duplicated().any():
        raise InsufficientEvidence(what+' key is missing/duplicated')


def snapshot_date(readme):
    dates=re.findall(r'du lieu co den het\s+(\d{1,2}/\d{1,2}/\d{4})',normalized(readme))
    if len(set(dates))!=1: raise InsufficientEvidence('Source snapshot date not explicitly documented')
    return pd.to_datetime(dates[0],dayfirst=True).normalize()


def product_keys(frame,views):
    if views is None or views.products.empty: raise InsufficientEvidence('Product catalogue not bound')
    code=column(frame,'ma hang','ma hang hoa','ma sp','id sp','ma mon','product code','ma mat hang','ma san pham')
    name=column(frame,'ten hang','ten hang hoa','ten san pham','product','hang hoa','ten sp')
    catalog=views.products
    if catalog['code'].duplicated().any(): raise InsufficientEvidence('Product catalogue key duplicated')
    if code:
        keys=_ids(frame[code])
    elif name:
        lookup=catalog.assign(_name=catalog['name'].map(key_text))
        if lookup['_name'].duplicated().any(): raise InsufficientEvidence('Product names are ambiguous')
        keys=frame[name].map(key_text).map(lookup.set_index('_name')['code'])
    else: raise InsufficientEvidence('Product identity missing')
    if keys.isna().any() or keys.eq('').any() or not keys.isin(catalog['code']).all():
        raise InsufficientEvidence('Incomplete product catalogue join')
    return keys


def unit_factor(views,code,unit):
    cat=views.products.set_index('code')
    if code not in cat.index: raise InsufficientEvidence('Unknown product for unit conversion')
    base=cat.loc[code,'base_unit']
    if key_text(unit)==key_text(base) and key_text(base): return 1.
    name=key_text(cat.loc[code,'name'])
    edges={}
    for row in views.report.get('unit_conversions',[]):
        if row['code'] in (code,name):
            factor=float(row['factor'])
            if not np.isfinite(factor) or factor<=0:raise InsufficientEvidence('Invalid conversion factor')
            edges.setdefault(key_text(row['unit']),[]).append((key_text(row['base_unit']),factor))
    def paths(node,seen):
        if node==key_text(base):return [1.]
        if node in seen:return []
        return [factor*tail for target,factor in edges.get(node,[])
                for tail in paths(target,seen|{node})]
    factors=paths(key_text(unit),set())
    if not factors or len(set(factors))!=1 or not np.isfinite(factors[0]) or factors[0]<=0:
        raise InsufficientEvidence('Requested unit has no unique explicit base conversion')
    return factors[0]


def requested_factor(text,views,code):
    """Read units from the runtime catalogue, not a fixed industry vocabulary."""
    cat=views.products.set_index('code');base=key_text(cat.loc[code,'base_unit'])
    name=key_text(cat.loc[code,'name'])
    units={base}|{key_text(r['unit']) for r in views.report.get('unit_conversions',[]) if r['code'] in (code,name)}
    hits=[]
    for unit in sorted(units,key=len,reverse=True):
        if not unit:continue
        for m in re.finditer(r'(?:bao nhieu|bao nhiu|bnhiu|bn|may|duoc|dc)\s+'+re.escape(unit)+r'\b',text):hits.append((m.start(),unit))
    if hits:return unit_factor(views,code,max(hits)[1])
    unknown=re.search(r'(?:bao nhieu|bao nhiu|bnhiu|bn|may)\s+(\w+)',text)
    if unknown and unknown[1] not in ('vay','a','nhi','nhe','the','ha'):
        raise InsufficientEvidence('Requested inventory/quantity unit is not explicitly bound')
    return 1.


def purchase_views(tables,views,readme):
    """Bind one header/detail or one flat purchase source, preserving line grain."""
    headers=[];details=[];flats=[]
    for name,frame in tables.items():
        if not re.search(r'nhap|purchase',key_text(name)): continue
        ident=column(frame,'ma nhap hang','ma phieu nhap','ma don nhap','so phieu','purchase id')
        date=column(frame,'thoi gian','ngay nhap','ngay nhap kho','ngay phieu','purchase date')
        state=column(frame,'trang thai','tinh trang','status')
        note=column(frame,'noi dung','ghi chu','dien giai','mo ta')
        amount=column(frame,'can tra ncc','tong gia tri nhap','tong tien','tong tien nhap','tong thanh toan')
        qty=column(frame,'so luong','so luong nhap','sl nhap','sl','quantity')
        price=column(frame,'don gia','don gia nhap','gia nhap','unit price')
        line_amount=column(frame,'thanh tien','tri gia','amount')
        unit=column(frame,'dvt','don vi tinh','don vi','unit','dvt nhap')
        supplier=column(frame,'ma ncc','ma nha cung cap','nha cung cap','supplier')
        lot=column(frame,'ma lo','lo','lot id')
        row=column(frame,'stt','so thu tu','no','line id')
        m=dict(id=ident,date=date,state=state,note=note,amount=amount,qty=qty,price=price,
               line_amount=line_amount,unit=unit,supplier=supplier,lot=lot,row=row)
        if ident and date and qty and unit and (price or line_amount):flats.append((name,frame,m))
        elif ident and date and amount:headers.append((name,frame,m))
        elif ident and qty and unit and (price or line_amount):details.append((name,frame,m))
    if len(flats)==1 and not headers and not details:
        name,frame,m=flats[0]
        if not m['state'] and not (m['note'] and 'nhap hang' in key_text(readme)):
            raise InsufficientEvidence('Purchase cancellation policy not bound')
        joined=frame.copy();source=name
        # A flat document may have several item rows, but its date/supplier cannot vary.
        for c in (m['date'],m['supplier']):
            if c and joined.groupby(m['id'])[c].nunique(dropna=False).gt(1).any():
                raise InsufficientEvidence('Conflicting flat purchase headers')
        dates=_dates(joined,m['date'])
        status=joined[m['state'] or m['note']].fillna('').map(key_text)
        valid=~status.str.contains(r'\bhuy\b|cancel',regex=True)
        prices=pd.to_numeric(joined[m['price']],errors='coerce') if m['price'] else (
            pd.to_numeric(joined[m['line_amount']],errors='coerce')/pd.to_numeric(joined[m['qty']],errors='coerce'))
        amounts=pd.to_numeric(joined[m['line_amount']],errors='coerce') if m['line_amount'] else pd.to_numeric(joined[m['qty']],errors='coerce')*prices
        h=pd.DataFrame({'purchase_id':_ids(joined[m['id']]),'purchase_date':dates,'amount':amounts,
            'supplier':_ids(joined[m['supplier']]) if m['supplier'] else '', 'is_cancelled':~valid})
        h=h.groupby('purchase_id',as_index=False).agg(purchase_date=('purchase_date','first'),
            amount=('amount','sum'),supplier=('supplier','first'),is_cancelled=('is_cancelled','max'))
    elif len(headers)==len(details)==1 and not flats:
        hn,hf,hm=headers[0];name,frame,m=details[0];source=hn+'+'+name
        if not hm['state']: raise InsufficientEvidence('Purchase status missing')
        h=pd.DataFrame({'purchase_id':_ids(hf[hm['id']]),'purchase_date':_dates(hf,hm['date']),
            'amount':hf[hm['amount']], 'supplier':_ids(hf[hm['supplier']]) if hm['supplier'] else '',
            'is_cancelled':hf[hm['state']].fillna('').map(key_text).str.contains(r'\bhuy\b|cancel',regex=True)})
        unique(h,'purchase_id','Purchase header')
        joined=frame.copy();ids=_ids(joined[m['id']])
        if not ids.isin(h['purchase_id']).all(): raise InsufficientEvidence('Purchase orphan detail')
        dates=ids.map(h.set_index('purchase_id')['purchase_date'])
        prices=pd.to_numeric(joined[m['price']],errors='coerce') if m['price'] else pd.to_numeric(joined[m['line_amount']],errors='coerce')/pd.to_numeric(joined[m['qty']],errors='coerce')
        amounts=pd.to_numeric(joined[m['line_amount']],errors='coerce') if m['line_amount'] else pd.to_numeric(joined[m['qty']],errors='coerce')*prices
    else: raise InsufficientEvidence('Purchase source not uniquely bound')
    h=_numbers(h,['amount']);unique(h,'purchase_id','Purchase header')
    if h['amount'].lt(0).any(): raise InsufficientEvidence('Negative purchase totals need an explicit policy')
    ids=_ids(joined[m['id']])
    if m['row'] and joined.duplicated([m['id'],m['row']]).any():
        raise InsufficientEvidence('Purchase line key is duplicated')
    lines=pd.DataFrame({'purchase_id':ids,'purchase_date':dates,'product_code':product_keys(joined,views),
        'unit':joined[m['unit']].astype(str),'qty':joined[m['qty']], 'unit_price':prices,'line_amount':amounts,
        'lot_id':_ids(joined[m['lot']]) if m['lot'] else ''})
    lines=_numbers(lines,['qty','unit_price','line_amount'])
    if lines['qty'].le(0).any() or lines['unit_price'].lt(0).any():raise InsufficientEvidence('Invalid purchase quantity/price')
    # Do not reconstruct missing header discounts/freight from item sums. Header
    # totals and line totals intentionally remain separate measures.
    h=h.loc[~h['is_cancelled']].copy()
    lines=lines.loc[lines['purchase_id'].isin(h['purchase_id'])].copy()
    return {'dm_purchase_headers':h,'dm_purchase_lines':lines},{'source':source}


def expense_view(tables):
    found=[]
    for name,frame in tables.items():
        if not re.search(r'chi\s*phi|expense',key_text(name).replace('_',' ')):continue
        day=column(frame,'ngay chi','ngay','expense date','date')
        amount=column(frame,'so tien','tien','amount','expense amount')
        if day and amount:
            found.append((name,_numbers(pd.DataFrame({'expense_date':_dates(frame,day),'amount':frame[amount]}),['amount'])))
    if len(found)!=1: raise InsufficientEvidence('Expense ledger not uniquely bound')
    return {'dm_expenses':found[0][1]},{'source':found[0][0]}


def inventory_views(tables,views,readme):
    day=snapshot_date(readme);sources=[]
    for name,frame in tables.items():
        if not re.search(r'ton|inventory|stock',key_text(name)):continue
        qty=column(frame,'ton cuoi ky','ton thuc','ton kho','ending stock','closing quantity')
        unit=column(frame,'dvt','don vi','don vi tinh','unit')
        if qty and unit:
            if 'the kho' in key_text(name):continue
            row=pd.DataFrame({'product_code':product_keys(frame,views),'qty_base':frame[qty],
                'base_unit':frame[unit].astype(str),'snapshot_date':day})
            row=_numbers(row,['qty_base']);unique(row,'product_code','Inventory snapshot')
            for code,u in zip(row['product_code'],row['base_unit']):
                if unit_factor(views,code,u)!=1:raise InsufficientEvidence('Snapshot is not in base units')
            sources.append((name,row))
    if not sources:
        for name,frame in tables.items():
            qty=column(frame,'ton cuoi','closing balance')
            stamp=column(frame,'ngay gio phat sinh','timestamp','movement time')
            if not qty or not stamp or not re.search(r'the kho|stock ledger',key_text(name)):continue
            if not re.search(r'ton.*dong cuoi',key_text(readme)):
                raise InsufficientEvidence('Stock ledger last-balance semantics not documented')
            days=pd.to_datetime(frame[stamp],errors='coerce')
            if days.isna().any():raise InsufficientEvidence('Invalid stock ledger timestamp')
            location=column(frame,'ma chi nhanh','ma kho','warehouse id')
            rows=_numbers(pd.DataFrame({'product_code':product_keys(frame,views),'qty_base':frame[qty],
                '_stamp':days,'_location':_ids(frame[location]) if location else ''}),['qty_base'])
            rows=rows.loc[rows['_stamp']<day+pd.Timedelta(days=1)]
            if rows.duplicated(['product_code','_location','_stamp']).any():
                raise InsufficientEvidence('Stock ledger chronology is ambiguous')
            last=rows.sort_values('_stamp',kind='stable').groupby(['product_code','_location'],as_index=False).tail(1)
            row=last.groupby('product_code',as_index=False)['qty_base'].sum()
            row['base_unit']=row['product_code'].map(views.products.set_index('code')['base_unit'])
            row['snapshot_date']=day;sources.append((name,row))
    if len(sources)!=1:raise InsufficientEvidence('Current inventory snapshot not uniquely bound')
    return {'dm_inventory':sources[0][1]},{'source':sources[0][0],'snapshot_date':str(day.date())}


def lot_views(tables,views,readme):
    """Current lot balances: received base qty - sold base qty + actual returns.

    Historical returns are not inferred from final cumulative return columns.
    Cost comes from the actual lot's purchase unit and explicit conversion.
    """
    day=snapshot_date(readme);received=[];allocations=[]
    purchases,_=purchase_views(tables,views,readme)
    ph=purchases['dm_purchase_headers'];pl=purchases['dm_purchase_lines']
    if ph['purchase_date'].gt(day).any():raise InsufficientEvidence('Lot receipts extend beyond documented snapshot')
    if views is None or not all(views.valid(x) for x in ('orders','order_identity')):
        raise InsufficientEvidence('Lot allocations require audited invoice identities')
    for name,f in tables.items():
        if not re.search(r'lo|lot',key_text(name)):continue
        lot=column(f,'ma lo','lo','lot id');expiry=column(f,'han su dung','hsd','expiry date','han dung')
        incoming=column(f,'sl nhap quy doi','sl nhap dvt co ban','so luong dvt co ban')
        order=_mapping(f,readme).get('order_id')
        sold=column(f,'sl quy doi','so luong dvt co ban','sl quy ra le')
        returned=column(f,'sl tra quy doi','so luong tra dvt co ban','sl tra dvt co ban')
        purchase=column(f,'ma nhap hang','ma phieu nhap','purchase id')
        if lot and expiry and incoming and purchase:
            received.append((name,f,lot,expiry,incoming,purchase))
        elif lot and order and sold and returned:allocations.append((name,f,lot,order,sold,returned))
    if len(received)!=len(allocations) or len(received)!=1:
        raise InsufficientEvidence('Lot receipt/allocation source not unique')
    name,f,lot,expiry,incoming,purchase=received[0]
    lots=pd.DataFrame({'lot_id':_ids(f[lot]),'product_code':product_keys(f,views),
        'purchase_id':_ids(f[purchase]),'expiry_date':_dates(f,expiry),'received_qty_base':f[incoming]})
    lots=_numbers(lots,['received_qty_base']);unique(lots,'lot_id','Lot')
    if lots['received_qty_base'].le(0).any():raise InsufficientEvidence('Nonpositive received lot quantity')
    lots=lots.loc[lots['purchase_id'].isin(ph['purchase_id'])].copy()
    if pl['lot_id'].eq('').any() or pl['lot_id'].duplicated().any():raise InsufficientEvidence('Purchase lines do not identify unique lots')
    price=pl.set_index('lot_id')
    if not lots['lot_id'].isin(price.index).all():raise InsufficientEvidence('Lots not covered by purchase lines')
    lots=lots.merge(pl[['lot_id','purchase_id','product_code','qty','unit','unit_price']],
        on=['lot_id','purchase_id','product_code'],how='left',validate='1:1')
    if lots['qty'].isna().any():raise InsufficientEvidence('Lot/purchase identity mismatch')
    factors=[unit_factor(views,c,u) for c,u in zip(lots['product_code'],lots['unit'])]
    if not np.isclose(lots['qty']*factors,lots['received_qty_base'],rtol=0,atol=1e-6).all():
        raise InsufficientEvidence('Lot receipt quantity does not reconcile to purchase units')
    an,af,lc,oc,sc,rc=allocations[0]
    line=column(af,'stt','so thu tu','line id','no')
    if af.duplicated([oc,lc]+([line] if line else [])).any():
        raise InsufficientEvidence('Lot allocation grain duplicated/ambiguous')
    a=_numbers(pd.DataFrame({'lot_id':_ids(af[lc]),'order_id':_ids(af[oc]),'sold':af[sc],'returned':af[rc]}),['sold','returned'])
    if a[['sold','returned']].lt(0).any().any() or a['returned'].gt(a['sold']).any():
        raise InsufficientEvidence('Invalid lot sale/return quantities')
    orders=views.orders.set_index('order_id')
    if not a['order_id'].isin(orders.index).all():raise InsufficientEvidence('Lot allocations reference unknown invoices')
    if not a['lot_id'].isin(set(_ids(f[lot]))).all():raise InsufficientEvidence('Allocation references unknown lot')
    a=a.loc[a['order_id'].map(orders['status_kind']).ne('huy')]
    if not a.loc[(a['sold']-a['returned']).ne(0),'lot_id'].isin(lots['lot_id']).all():
        raise InsufficientEvidence('Noncancelled sales draw from a cancelled/missing receipt')
    sold=(a['sold']-a['returned']).groupby(a['lot_id']).sum()
    lots['qty_base']=lots['received_qty_base']-lots['lot_id'].map(sold).fillna(0)
    if lots['qty_base'].lt(-1e-6).any():raise InsufficientEvidence('Lot inventory is negative')
    lots['cost_base']=lots['unit_price']/factors
    lots['snapshot_date']=day
    return ({'dm_lots':lots[['lot_id','product_code','purchase_id','expiry_date','qty_base','cost_base','snapshot_date']]},
        {'receipts':name,'allocations':an,'snapshot_date':str(day.date())})


def execution_views(tables,views,readme):
    result={};report={}
    for kind,binder in (('purchase',purchase_views),('expenses',lambda t,v,r:expense_view(t)),
                        ('inventory',inventory_views),('lots',lot_views)):
        try:
            frames,evidence=binder(tables,views,readme)
            if set(frames)&set(tables):raise InsufficientEvidence('Canonical alias collision')
            result.update(frames);report[kind]=evidence
        except (InsufficientEvidence,KeyError,TypeError,ValueError) as exc:
            report[kind]={'unavailable':str(exc)}
    return result,report


def propose(question,views,tables,rulebook,calendar,readme=''):
    text=key_text(normalized(question['question']));asof=pd.Timestamp(question['as_of_date']).normalize()
    profit=bool(re.search(r'lai gop|lai rong|loi nhuan|loi nhat',text))
    purchase=bool(re.search(r'nhap hang|tien hang nhap|tien nhap|phieu nhap|nha cung cap',text)) and 'binh quan' not in text
    inventory=bool(re.search(r'ton kho|ton cuoi|kho con ton|het hang|con ton',text))
    expiry=bool(re.search(r'\b(?:het han|han dung)\b',text))
    net_qty=bool(re.search(r'nhap tru (?:so )?ban',text))
    if not any((profit,purchase,inventory,expiry,net_qty)):return None
    if re.search(r'\b(?:nhan vien|chi nhanh|khu vuc|rieng|kenh|nam gioi|khach nu)\b',text):return None
    product=_product_in_question(question['question'],views)
    hints=parse_time_expr(normalized(question['question']),question['as_of_date'],calendar)['periods']
    if net_qty:
        if not product or len(hints)!=1:return None
        _known_rules(rulebook,('nhap tru ban chenh nhap va ban','don vi co ban don vi lon'))
        p=Period(hints[0]['start'],hints[0]['end'])
        if p.end>asof:raise InsufficientEvidence('Future purchase-minus-sales period')
        if not all(views.valid(x) for x in ('orders','lines','order_identity')):
            raise InsufficientEvidence('Purchase-minus-sales needs audited sales quantities')
        from .metrics import _facts
        frames,evidence=purchase_views(tables,views,readme);lines=frames['dm_purchase_lines']
        for dates in (lines['purchase_date'],views.orders['order_date']):
            if dates.empty or p.end<dates.min() or p.start>dates.max():
                raise InsufficientEvidence('Purchase-minus-sales period outside source coverage')
        codes=views.products.loc[views.products['name'].map(key_text).eq(key_text(product)),'code']
        if len(codes)!=1:raise InsufficientEvidence('Purchase-minus-sales product ambiguous')
        code=codes.iloc[0]
        incoming=lines.loc[lines['product_code'].eq(code)&p.mask(lines['purchase_date'])]
        amounts=[float(q)*unit_factor(views,code,u) for q,u in zip(incoming['qty'],incoming['unit'])]
        sales=_facts(views)
        sales=sales.loc[sales['order_id'].isin(views._metric_valid_ids)&sales['product_code'].eq(code)&p.mask(sales['order_date'])]
        sales=_numbers(sales,['qty_base'])
        request=text.replace(key_text(product),' PRODUCT ')
        factor=requested_factor(request,views,code)
        value=round2((sum(amounts)-sales['qty_base'].sum())/factor)
        return {'type':'number','answer':value},{'metric':'purchase_minus_sales',**evidence,
            'contract':'audited_net_quantity_v1','release_direct':True}
    if profit or purchase:
        if len(hints)!=1:raise InsufficientEvidence('Metric requires one unambiguous period')
        p=Period(hints[0]['start'],hints[0]['end'])
        if p.end>asof:raise InsufficientEvidence('Future metric period')
        if re.search(r'tang|giam|so voi|chenh|ty le|ti le|phan tram|%',text):return None
        if product or re.search(r'\bnhom\b|khach',text):return None
        if profit:
            if re.search(r'bao nhieu (?:mat hang|san pham)|so mat hang|may mat hang|ty suat|bien loi nhuan',text):return None
            from .metrics import _facts
            if views is None or not all(views.valid(x) for x in ('orders','lines','order_identity')):
                raise InsufficientEvidence('Profit requires audited sales')
            if not views.valid('product_components'):raise InsufficientEvidence('Profit needs decomposed products')
            if views.report.get('roles',{}).get('lines',{}).get('join_rate')!=1:
                raise InsufficientEvidence('Profit line join is incomplete')
            _known_rules(rulebook,('lai gop',))
            facts=_facts(views);days=_dates(views.orders,'order_date')
            if days.empty or p.end<days.min() or p.start>days.max():raise InsufficientEvidence('Profit outside source coverage')
            lines=facts.loc[facts['order_id'].isin(views._metric_valid_ids)&p.mask(facts['order_date'])]
            top=asks_top_gross_profit(text)
            net=bool(re.search(r'lai rong|loi nhuan rong',text))
            if net and top:return None
            if top:
                value=top_gross_profit(lines);typ='string';metric='top_gross_profit'
            elif net:
                _known_rules(rulebook,('lai rong mot thang',))
                e,_=expense_view(tables);expenses=e['dm_expenses']
                value=net_profit(lines,expenses.loc[p.mask(expenses['expense_date'])]);typ='number';metric='net_profit'
            else:value=gross_profit(lines);typ='number';metric='gross_profit'
            return {'type':typ,'answer':value.value},{'metric':metric,**value.evidence,
                'release_direct':True,'contract':'audited_profit_v1'}
        if re.search(r'so luong|nhap tru|tru ban|tru di|chenh|bao nhieu (?:thung|hop|chai|vien|goi)',text):return None
        _known_rules(rulebook,('tien nhap hang trong ky',))
        frames,evidence=purchase_views(tables,views,readme);h=frames['dm_purchase_headers']
        if h.empty or p.end<h['purchase_date'].min() or p.start>h['purchase_date'].max():
            raise InsufficientEvidence('Purchase period outside source coverage')
        chosen=h.loc[p.mask(h['purchase_date'])]
        if re.search(r'nha cung cap.*(?:nhieu|lon|cao) nhat|nhieu.*nha cung cap',text):
            if chosen['supplier'].eq('').any():raise InsufficientEvidence('Purchase suppliers missing')
            ranked=chosen.groupby('supplier')['amount'].sum().reset_index().sort_values(['amount','supplier'],ascending=[False,True])
            if ranked.empty:raise InsufficientEvidence('No supplier for period')
            winner=ranked.iloc[0]['supplier'];names=[]
            for name,f in tables.items():
                if not re.search(r'nha cung cap|ncc|supplier',key_text(name)):continue
                c=column(f,'ma ncc','ma nha cung cap','supplier id');n=column(f,'ten ncc','ten nha cung cap','ten goi','ten','supplier name')
                if c and n:names.extend(f.loc[_ids(f[c]).eq(winner),n].dropna().astype(str).unique())
            if len(set(names))==1:winner=names[0]
            elif re.match(r'^(?:NCC|SUP)\d+$',str(winner),re.I):raise InsufficientEvidence('Supplier label not bound')
            return {'type':'string','answer':winner},{'metric':'top_supplier',**evidence,'release_direct':True,'contract':'purchase_header_supplier_v1'}
        if re.search(r'nha cung cap|bao nhieu (?:mat hang|phieu)|may phieu|so phieu|tru ban|tru di|chenh',text):return None
        if not re.search(r'\btien\b|gia tri',text):return None
        return {'type':'number','answer':round_money(chosen['amount'].sum())},{'metric':'purchase_total',**evidence,
            'release_direct':True,'contract':'purchase_header_total_v1'}
    if expiry:
        if re.search(r'phan tram|ty le|ti le|trung binh',text):return None
        _known_rules(rulebook,('hang het han trong n ngay toi',))
        frames,evidence=lot_views(tables,views,readme);lots=frames['dm_lots']
        if snapshot_date(readme)!=asof:raise InsufficientEvidence('Cumulative lot returns cannot reconstruct historical inventory')
        selected=lots.loc[lots['qty_base'].gt(0)&lots['expiry_date'].ge(asof)].copy()
        names=views.products.set_index('code')['name']
        if product and re.search(r'gan het han nhat|han som nhat',text):
            codes=set(views.products.loc[views.products['name'].map(key_text).eq(key_text(product)),'code'])
            selected=selected.loc[selected['product_code'].isin(codes)]
            if selected.empty:raise InsufficientEvidence('No unexpired remaining lot for product')
            return {'type':'date','answer':str(selected['expiry_date'].min().date())},{'metric':'nearest_expiry',**evidence,'release_direct':True,'contract':'remaining_lot_expiry_v1'}
        if product:return None
        exact=[h for h in hints if h['start']==h['end']]
        future=re.search(r'\b(\d+) ngay toi\b',text)
        end=pd.Timestamp(exact[-1]['end']) if len(exact)>=2 else asof+pd.Timedelta(days=int(future[1])) if future else None
        start=pd.Timestamp(exact[0]['start']) if len(exact)>=2 else asof
        if end is None or start!=asof or end<start:raise InsufficientEvidence('Expiry interval not bound from current snapshot')
        if future and end!=asof+pd.Timedelta(days=int(future[1])):raise InsufficientEvidence('Conflicting expiry interval')
        selected=selected.loc[selected['expiry_date'].between(start,end)]
        if re.search(r'tien von|gia tri|bao nhieu tien',text):answer={'type':'number','answer':round_money((selected['qty_base']*selected['cost_base']).sum())};metric='expiring_lot_cost'
        elif re.search(r'(?:may|bao nhieu|bao nhiu|bnhiu|bn|so) lo\b',text):answer={'type':'number','answer':len(selected)};metric='expiring_lot_count'
        elif re.search(r'(?:may|bao nhieu|bao nhiu|bnhiu|bn|so) (?:mat hang|san pham|sp)\b',text):answer={'type':'number','answer':selected['product_code'].nunique()};metric='expiring_product_count'
        else:
            rank=selected.groupby('product_code',as_index=False)['expiry_date'].min()
            codes=rank.sort_values(['expiry_date','product_code'],kind='stable')['product_code']
            answer={'type':'list','answer':[names.loc[c] for c in codes]};metric='expiring_products'
        return answer,{'metric':metric,**evidence,'release_direct':True,'contract':'remaining_lot_window_v1'}
    # Current inventory is a dated snapshot, never a historical or future estimate.
    frames,evidence=inventory_views(tables,views,readme);stock=frames['dm_inventory']
    exact=[h for h in hints if h['start']==h['end']]
    if snapshot_date(readme)!=asof or any(pd.Timestamp(h['start'])!=asof for h in exact):
        raise InsufficientEvidence('Inventory snapshot cannot answer another date')
    if product:
        if re.search(r'gia tri|tien von|bao nhieu tien|gia von|tien hang',text):return None
        match=views.products.loc[views.products['name'].map(key_text).eq(key_text(product))]
        if len(match)!=1:raise InsufficientEvidence('Inventory product not unique')
        code=match.iloc[0]['code'];chosen=stock.loc[stock['product_code'].eq(code)]
        if len(chosen)!=1:raise InsufficientEvidence('Inventory product absent; not zero')
        qty=float(chosen.iloc[0]['qty_base']);base=chosen.iloc[0]['base_unit']
        # Read requested units outside the exact catalogue name: numbers/units in
        # product labels describe packaging, not the requested answer unit.
        request=text.replace(key_text(product),' PRODUCT ')
        units=r'vien|vi|goi|hop|thung|ket|lon|chai|mieng|cai|bao|cay|kg|tan|m3|m2|m|cuon|chiec|bo'
        pieces=re.search(r'may ('+units+r') chan.*may ('+units+r') le',request)
        if pieces:
            factor=unit_factor(views,code,pieces[1])
            if key_text(pieces[2])!=key_text(base) or factor<=1 or not float(qty).is_integer():
                raise InsufficientEvidence('Mixed-unit inventory requires integer base remainder')
            value=[int(qty//factor),int(qty%factor)];typ='list'
        else:
            if re.search(r'chan.*le|nguyen.*le',request):raise InsufficientEvidence('Mixed-unit inventory units not bound')
            factor=requested_factor(request,views,code)
            value=round2(qty/factor);typ='number'
        return {'type':typ,'answer':value},{'metric':'inventory_quantity',**evidence,'release_direct':True,'contract':'dated_inventory_unit_v1'}
    if re.search(r'het hang',text):
        pm=views.report.get('mapping',{}).get('products',{});cat=tables.get(pm.get('table'))
        kind=column(cat,'loai hang hoa','loai san pham','product type') if cat is not None else None
        if not kind:raise InsufficientEvidence('Purchased goods versus prepared/service items not classified')
        keys=product_keys(cat,views);labels=cat[kind].map(key_text)
        goods=set(keys.loc[labels.isin(['hang hoa','hang hoa thuong','goods','normal'])])
        if not goods:raise InsufficientEvidence('Purchased goods class unknown')
        if not goods<=set(stock['product_code']):raise InsufficientEvidence('Out-of-stock count needs complete purchased-goods coverage')
        value=int((stock['product_code'].isin(goods)&stock['qty_base'].eq(0)).sum())
        return {'type':'number','answer':value},{'metric':'out_of_stock',**evidence,'release_direct':True,'contract':'dated_purchased_goods_zero_v1'}
    if re.search(r'gia tri|tien von',text):
        _known_rules(rulebook,('gia tri hang ton kho',))
        pm=views.report.get('mapping',{}).get('products',{});cat=tables.get(pm.get('table'))
        if cat is None:raise InsufficientEvidence('Inventory valuation catalogue missing')
        cost=column(cat,'gia von','gia von hang','base unit cost')
        if not cost:raise InsufficientEvidence('Inventory valuation requires catalogue base-unit cost')
        costs=_numbers(pd.DataFrame({'product_code':product_keys(cat,views),'cost_base':cat[cost]}),['cost_base'])
        unique(costs,'product_code','Inventory cost catalogue')
        if costs['cost_base'].lt(0).any():raise InsufficientEvidence('Negative stock unit cost')
        selected=stock.loc[stock['qty_base'].gt(0)].merge(costs,on='product_code',how='left',validate='m:1')
        if selected['cost_base'].isna().any():raise InsufficientEvidence('Inventory costs missing for remaining stock')
        return {'type':'number','answer':round_money((selected['qty_base']*selected['cost_base']).sum())},{
            'metric':'inventory_value',**evidence,'release_direct':True,'contract':'dated_inventory_catalog_cost_v1'}
    return None

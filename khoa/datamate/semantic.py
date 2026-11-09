"""Audited canonical sales views. No question IDs, business-specific schemas or gold."""
from dataclasses import dataclass, field
from pathlib import Path
import os
import hashlib
import pickle
import re
import numpy as np
import pandas as pd
from .cleaning import col_key, key_text, person_key, status_kind, pay_kind, is_walkin
from .helpers import order_flags
from .loader import cache_path_for

VERSION = 'semantic-v1'
BUILD = hashlib.sha256(b''.join((Path(__file__).parent/name).read_bytes()
    for name in ('semantic.py','cleaning.py','helpers.py','general_metrics.py'))).hexdigest()[:12]
ALIASES = {
 'order_id': 'order_id|order id|ma don|ma don hang|ma hoa don|ma giao dich|ma chung tu|so phieu|so ct|so hd|ma hd|order code|so hoa don',
 'order_date': 'order date|ngay ban|ngay dat|ngay dat hang|ngay thang|ngay giao dich|ngay lap|thoi gian|ngay tao|ngay|ngay hoa don',
 'time': 'gio|gio ban|gio dat|gio tao',
 'status': 'status|trang thai|trang thai don hang|tinh trang|tinh trang don|ket qua|xu ly',
 'note': 'ghi chu|note|notes|dien giai',
 'customer_code': 'customer id|ma khach|ma khach hang|so kh|ma kh|ma khach mua|ma khach le si',
 'customer_name': 'customer name|ten khach|ten khach hang|khach|doi tac|khach le si|kh',
 'staff': 'staff|nhan vien|ma nhan vien|nhan vien ban|nv ban|nguoi ban|ma nv|ma nv ban',
 'channel': 'channel|kenh|kenh ban|ban qua|kenh ban hang',
 'pay_kind': 'payment method|phuong thuc tt|phuong thuc thanh toan|hinh thuc thanh toan|pttt|thanh toan bang',
 'header_goods_total': 'goods total|tong tien hang|tien hang|cong tien hang',
 'header_total': 'tong thanh toan|tong bill|tong don|phai thu|tong cong|tong tien',
 'product_code': 'product id|product code|ma sp|masp|id sp|sku|ma hang|ma hang ban|ma hh|ma san pham|code',
 'product_name': 'product name|ten san pham|ten hang|ten mon|noi dung|hang|san pham|hang hoa|ten mat hang|ten thuoc|ten',
 'qty': 'qty|quantity|so luong|so luong san pham|sl|s l',
 'qty_base': 'qty base|slquy doi|sl quy doi|quy ra dv le|sl co ban|so luong co ban|so luong quy doi',
 'unit': 'unit|don vi tinh|don vi tinh dong|don vi|dv tinh|dvt|don vi ban',
 'line_amount': 'line amount|amount|thanh tien|tri gia|t tien|tien ban|tong tien|thanh tien sau ck|thanh tien sau giam',
 'unit_price': 'unit price|gia ban|gia san pham|gia le|gia don vi|gia 1 dv|don gia',
 'cost_unit': 'cost unit|gia von luc ban|gia von',
 'group': 'group|nhom hang|nhom|nhom khach|nhom khach hang|loai hang',
 'base_unit': 'base unit|don vi co ban|don vi goc|dvt co ban|don vi',
 'factor': 'factor|he so|he so quy doi|ti le quy doi|ty le quy doi',
 'large_unit': 'large unit|don vi quy doi|dv nhap|don vi lon|don vi tinh|don vi',
 'payment_ts': 'thoi gian thu|thoi diem|ngay thu|ngay thanh toan|ngay tra|ngay|ts',
 'payment_amount': 'so tien thu|so tien|tien|so tien tra|tien thu|amount',
 'returned_qty': 'sl tra|so luong tra|sltra',
 'return_ts': 'ngay tra|ngay tra hang|thoi gian|ngay|ts',
}
DESCRIPTIONS = {
 'order_id': ('ma don',), 'order_date': ('ngay ban','ngay dat'),
 'status': ('trang thai don',), 'customer_code': ('ma khach',),
 'customer_name': ('ten khach',), 'product_code': ('ma hang',),
 'product_name': ('ten hang',), 'qty': ('so luong',),
 'qty_base': ('so luong da doi','so luong quy ve'), 'unit': ('don vi tinh',),
 'line_amount': ('thanh tien sau giam','thanh tien cua dong','thanh tien sau chiet khau'),
 'base_unit': ('don vi co ban',), 'header_goods_total': ('tong tien hang',),
 'customer_group': ('nhom khach',),
 'payment_amount': ('so tien thu','so tien tra','so tien'),
 'pay_kind': ('hinh thuc thanh toan cua don',), 'staff': ('nhan vien ban',),
}


ALIASES.update({
 'order_id':ALIASES['order_id']+'|ma bill|bill|don so|hd|stt',
 'order_date':ALIASES['order_date']+'|date|ngay mua|ngay hd|ngay xuat',
 'timestamp':'order ts|thoi gian lap|thoi gian tao',
 'time':ALIASES['time']+'|gio tao don',
 'status':ALIASES['status']+'|trang thai xu ly|trang thai don|trang thai giao|tien do|tt don|ghi chu tt',
 'product_code':ALIASES['product_code']+'|ma hang hoa|ma mat hang|ma sku|ma san pham ban|ma h hoa|barcode',
 'product_name':ALIASES['product_name']+'|ten hang hoa|hang ban|mat hang|ten sp|ten goi|mon|chi tiet hang',
 'qty':ALIASES['qty']+'|sl ban|so luong ban|so luong hang|sluong|slg',
 'qty_base':ALIASES['qty_base']+'|so luong le|sl le|sl co ban|so luong dvt co ban|sl dv co ban|sl quy ra le',
 'line_amount':ALIASES['line_amount']+'|thanh tien d|tong|tien|cong|tt',
 'unit_price':ALIASES['unit_price']+'|gia|price|gia ban le|gia niem yet|don gia ban|don gia d|dg',
 'base_unit':ALIASES['base_unit']+'|don vi co so|dv nho|dv goc|dvt|don vi tinh',
 'large_unit':ALIASES['large_unit']+'|dv lon|loai dv',
 'factor':ALIASES['factor']+'|he so qd|quy doi',
 'unit':ALIASES['unit']+'|donvi|d vi|dv',
 'group':ALIASES['group']+'|nhom hang 3 cap|nhom hang hoa|danh muc|phan loai',
 'customer_name':ALIASES['customer_name']+'|khach hang|ten kh|tenkh|ben mua|khach hang ten|ten goi|ho ten khach|khach hang mua',
 'customer_code':ALIASES['customer_code']+'|ma kh mua|customer id|ma nguoi mua|ma khach mua|ma the',
 'customer_group':'customer group|nhom khach hang|nhom khach|loai khach hang|nhom',
 'header_goods_total':ALIASES['header_goods_total']+'|tien hang truoc giam|gia tri hang',
 'returned_qty':ALIASES['returned_qty']+'|so luong tra dvt co ban|sl tra dvt co ban',
 'prescription':'prescription|thuoc ke don|ke don|ban theo don', 'active_ingredient':'active ingredient|hoat chat|thanh phan chinh',
 'gender':'gioi tinh|nam nu', 'address':'dia chi|addr|dia chi lien he',
})

ALIASES['group']+='|loai san pham'
ALIASES['payment_amount']+='|gia tri'
ALIASES['payment_ts']+='|thoi gian|ngay tt'
ALIASES['pay_kind']+='|phuong thuc'
ALIASES['channel']+='|nguon don|nguon ban|loai ban'
ALIASES['factor']+='|bang'
# Customer tier columns ("Hạng") only count inside a customer catalogue; "hang" elsewhere means goods.
TIER_COLUMNS=('hang','hang khach','hang thanh vien','hang kh')
# key_text of quantity-less bill adjustment rows (generic shop wording, not a store list).
ADJUSTMENT_ROW=r'^(?:voucher|ma giam|giam gia|chiet khau|khuyen mai|dung \d+ diem|tru diem|doi diem|phi ship|phi giao|phi van chuyen|ship|vat|thue(?: gtgt)?)\b'
NAME_COLUMNS=('ten','ho ten','ho va ten','ten goi','ten nhan vien','ten nv','name','staff name')

@dataclass
class Views:
    orders: pd.DataFrame = field(default_factory=pd.DataFrame)
    lines: pd.DataFrame = field(default_factory=pd.DataFrame)
    products: pd.DataFrame = field(default_factory=pd.DataFrame)
    payments: pd.DataFrame = field(default_factory=pd.DataFrame)
    adjustments: pd.DataFrame = field(default_factory=pd.DataFrame)
    returns: pd.DataFrame = field(default_factory=pd.DataFrame)
    customers: pd.DataFrame = field(default_factory=pd.DataFrame)
    report: dict = field(default_factory=dict)
    staff_names: dict = field(default_factory=dict)

    def __post_init__(self):
        for name,columns in VIEW_COLUMNS.items():
            frame=getattr(self,name)
            if frame.empty and not len(frame.columns):
                setattr(self,name,pd.DataFrame(columns=columns))
            self.report.setdefault('roles',{}).setdefault(name,{'ok':False,'reason':'Source role not mapped'})

    def valid(self, role):
        return bool(self.report.get('roles', {}).get(role, {}).get('ok'))

    def context(self):
        return {'views': {name: {'rows':len(getattr(self,name)), 'columns':list(getattr(self,name).columns)}
                          for name in ('orders','lines','products','customers','payments','returns')},
                'roles':self.report.get('roles',{}),
                'product_groups':self.products['group'].dropna().astype(str).unique().tolist()[:40] if 'group' in self.products else [],
                'customer_groups':self.orders['customer_group'].dropna().astype(str).unique().tolist()[:40] if 'customer_group' in self.orders else [],
                'base_units':self.products['base_unit'].dropna().astype(str).unique().tolist()[:40] if 'base_unit' in self.products else [],
                'values': {col: self.orders[col].dropna().astype(str).unique().tolist()[:40]
                           for col in ('channel','pay_kind','staff') if col in self.orders}}


def _key(value):
    return key_text(col_key(value)).replace('slquy', 'sl quy')


def _mapping(df, readme):
    descriptions = {}
    for name, desc in re.findall(r'\*\*([^*]+)\*\*\s*:\s*([^\n]+)', readme):
        descriptions.setdefault(_key(name), []).append(_key(desc))
    result = {}
    for field_name, aliases in ALIASES.items():
        aliases = [_key(x) for x in aliases.split('|')]
        scored = []
        for col in df.columns:
            key = _key(col)
            score = 100 - aliases.index(key) / 100 if key in aliases else 0
            for desc in descriptions.get(key, []):
                if any(desc.startswith(x) for x in DESCRIPTIONS.get(field_name, ())):
                    score = max(score, 110)
            if score:
                scored.append((score,col))
        if scored:
            result[field_name] = max(scored, key=lambda x:x[0])[1]
    return result


def _series(df, mapping, name, default=''):
    return df[mapping[name]].copy() if name in mapping else pd.Series(default, index=df.index)


def _ids(series):
    return series.astype(object).where(series.notna(),'').astype(str).str.strip().str.replace(r'\.0$', '', regex=True)


def _distinct(series):
    values=series.fillna('').astype(str).str.strip()
    return values[values.ne('')].nunique()


def _dt(series):
    return pd.to_datetime(series, errors='coerce', format='mixed')


def _continuations(df,mapping,flat=False):
    if 'order_id' not in mapping:
        return df
    df=df.copy()
    col=mapping['order_id']
    ids=df[col].astype(object).where(df[col].notna(),None)
    ids=ids.where(ids.astype(str).str.strip().ne(''),None)
    source=[c for c in ('_file','_sheet') if c in df]
    df[col]=ids.groupby([df[c] for c in source],dropna=False).ffill() if source else ids.ffill()
    if flat:
        fields=('order_date','time','timestamp','status','note','customer_code','customer_name',
                'customer_group','staff','channel','pay_kind','header_goods_total')
        cols=list(dict.fromkeys(mapping[f] for f in fields if f in mapping and mapping[f]!=col))
        if cols:
            df[cols]=df.groupby(source+[col],dropna=False)[cols].ffill()
    return df.drop_duplicates(subset=[c for c in df if not str(c).startswith('_')]).reset_index(drop=True)


def clean_sales_rows(df, readme='', *, columns=None):
    """Normalize a sales register or invoice header without inventing order identity.

    File/sheet boundaries are respected when filling IDs. This uses the same audited
    normalization as semantic views, while preserving the original column names.
    """
    if not isinstance(df,pd.DataFrame):
        raise TypeError('clean_sales_rows(df, readme="", *, columns=None): df must be a DataFrame; use prepare_sales("table_name") for a named table')
    if not df.columns.is_unique: raise ValueError('clean_sales_rows requires unique column labels; inspect duplicate columns before explicit selection/renaming')
    if not isinstance(readme,str): raise TypeError('readme must be text')
    mapping=_mapping(df,readme)
    if columns is not None:
        if not isinstance(columns,dict) or any(k not in ALIASES or not isinstance(v,str) or v not in df for k,v in columns.items()):
            raise ValueError('columns must map semantic roles (order_id/order_date/product_code/line_amount/...) to existing column names')
        mapping.update(columns)
    if 'order_date' not in mapping or not any(key in mapping for key in ('line_amount','header_goods_total','header_total','qty')):
        raise ValueError('clean_sales_rows needs a sales date and amount/quantity; inspect schema or supply columns={semantic_role: actual_column}')
    if not any(key in mapping for key in ('order_id','product_name','product_code')):
        raise ValueError('clean_sales_rows needs an invoice key or product identity; cannot infer row grain')
    # Registers without an invoice key are independent rows. Never fill a blank
    # date/status from an unrelated sale, nor fabricate an order key for counting.
    return _continuations(_drop_totals(df,mapping),mapping,flat=True)


def execution_tables(tables, meta):
    """Prepare one business once, preserving raw files and unrecognized source layouts.

    Blank flat-header fields must be restored before ANY generated row filter.
    Canonical aliases are exposed only when the existing sales audit passes.
    """
    if meta.get('execution_sales_prepared'): return tables,meta
    result=dict(tables); report={'normalized':[],'canonical':[],'warnings':[]}
    try: views=build_views(tables,meta)
    except Exception as exc:
        views=Views(report={'roles':{},'mapping':{},'warnings':[str(exc)]})
        report['warnings'].append({'stage':'sales_views','error':f'{type(exc).__name__}: {exc}'})
    if views.valid('orders') and views.valid('lines'):
        mapping=views.report.get('mapping',{})
        if mapping.get('layout')=='flat':
            name=mapping['lines']['table']
            try:
                result[name]=clean_sales_rows(tables[name],meta.get('readme',''),columns=mapping['lines']['columns'])
                report['normalized'].append(name)
            except Exception as exc:
                report['warnings'].append({'stage':'clean_sales_rows','table':name,'error':f'{type(exc).__name__}: {exc}',
                    'fallback':'source table preserved; inspect raw schema before filters'})
        if views.valid('order_identity') and not {'dm_orders','dm_lines','dm_sales'}&set(tables):
            try:
                from .metrics import _facts
                facts=_facts(views).copy()
                facts['is_valid_sale']=facts['order_id'].isin(views._metric_valid_ids)
                orders=views.orders.copy()
                orders['is_valid_sale']=orders['order_id'].isin(views._metric_valid_ids)
                if views.valid('prescription'):
                    facts['is_prescription']=facts['prescription'].astype(str).str.lower().isin(['true','1','1.0','co','yes'])
                result.update(dm_orders=orders,dm_lines=views.lines,dm_sales=facts)
                report['canonical']=['dm_orders','dm_lines','dm_sales']
            except Exception as exc:
                report['warnings'].append({'stage':'sales_aliases','error':f'{type(exc).__name__}: {exc}'})
    from .operational_metrics import execution_views
    from .general_metrics import execution_views as general_views
    for label,provider in (('operational',execution_views),('general',general_views)):
        try:
            frames,bindings=provider(tables,views,meta.get('readme',''))
            for name,frame in frames.items():
                if name in result:
                    report['warnings'].append({'stage':label,'table':name,'error':'canonical alias conflicts with input; source preserved'})
                else:
                    result[name]=frame;report['canonical'].append(name)
            report[label+'_bindings']=bindings
        except Exception as exc:
            report['warnings'].append({'stage':label,'error':f'{type(exc).__name__}: {exc}',
                'fallback':'raw source tables remain available; inspect exact keys/units before computing'})
    return result,{**meta,'execution_sales_prepared':True,'execution_sales_report':report}


def _build(tables, meta):
    views = Views(report={'version':VERSION,'build':BUILD,'roles':{},'mapping':{},'warnings':[]})
    report = views.report
    readme = meta.get('readme','')
    # Composite product cells need a domain parser before item-level arithmetic.
    # Overall sales totals may still be usable; never silently treat a bundled
    # main item plus additions as a single canonical product for filtered metrics.
    composite=bool(re.search(r'topping|thanh phan|components',key_text(readme))) and any(
        df[col].astype(str).str.contains(r'\s\+\s',regex=True).any()
        for df in tables.values() for col in df.select_dtypes(include=['object','string']).columns
        if _key(col) in {_key(a) for a in ALIASES['product_name'].split('|')})
    role_components={'ok':not composite,'reason':'Composite product cells require explicit decomposition' if composite else ''}
    report['roles']['product_components']=role_components
    maps = {name:_mapping(df,readme) for name,df in tables.items()}
    def role(name, ok, reason='', **checks):
        report['roles'][name] = {'ok':bool(ok),'reason':reason,**checks}
    eligible = [(name,df,maps[name]) for name,df in tables.items()
                if not any(x in _key(name) for x in ('nhap','ton kho','the kho','lo hang','thanh toan','tra hang','quy doi'))]
    headers = [(name,df,m) for name,df,m in eligible if 'order_date' in m and ('order_id' in m or 'line_amount' in m)]
    if not headers:
        role('orders',False,'No confidently mapped sales order/date columns')
        role('lines',False,'No sales orders')
        return views
    def header_score(item):
        name,df,m = item
        return (int('status' in m)*5 + int('customer_code' in m or 'customer_name' in m)*2 +
                int(any(x in _key(name) for x in ('don hang','hoa don','ban hang','sales')))*3 -
                int(any(x in _key(name) for x in ('nhap','tra hang','kho')))*20)
    hn, h, hm = max(headers,key=header_score)
    line_candidates = [(n,d,m) for n,d,m in eligible if ('order_id' in m or n==hn) and 'line_amount' in m and ('qty' in m or 'product_name' in m or 'product_code' in m)]
    if not line_candidates and 'header_goods_total' in hm:
        line_candidates=[(hn,h,{**hm,'line_amount':hm['header_goods_total']})]
    if not line_candidates:
        role('orders',False,'No line amount; invoice grand total cannot replace sales lines')
        role('lines',False,'No line amount')
        return views
    ln,l,lm = max(line_candidates,key=lambda x: int(x[0]!=hn)*3 + int('qty' in x[2])*3 + int('qty_base' in x[2]))
    flat = hn == ln
    h=_continuations(_drop_totals(h,hm),hm,flat)
    l=h if flat else _continuations(_drop_totals(l,lm),lm)
    report['mapping'] = {'orders':{'table':hn,'columns':hm},'lines':{'table':ln,'columns':lm},'layout':'flat' if flat else 'header_lines'}
    has_order_id = 'order_id' in hm
    if not has_order_id:
        h=h.copy();h['_record_id']=['record:'+str(i) for i in range(len(h))];hm={**hm,'order_id':'_record_id'}
        if hn==ln: l=h;lm=hm
    raw_ids = _ids(h[hm['order_id']])
    source = h.assign(_order_id=raw_ids)
    if flat and 'qty' in hm:
        source = source.assign(_negative=pd.to_numeric(source[hm['qty']],errors='coerce').lt(0)).sort_values('_negative',kind='stable')
    unique = flat or not raw_ids.duplicated().any()
    orders = pd.DataFrame({'order_id':source['_order_id']})
    for field_name in ('order_date','status','customer_code','customer_name','customer_group','gender','address','staff','channel','pay_kind','note','header_goods_total'):
        orders[field_name] = _series(source,hm,field_name)
    orders = orders.drop_duplicates('order_id').reset_index(drop=True)
    orders['order_date'] = _dt(orders['order_date'])
    orders['order_ts'] = _dt(_series(source.drop_duplicates('_order_id').reset_index(drop=True),hm,'timestamp')) if 'timestamp' in hm else orders['order_date']
    if 'time' in hm:
        clock = source.drop_duplicates('_order_id').set_index('_order_id')[hm['time']].astype(str)
        times = orders['order_id'].map(clock).str.extract(r'(\d{1,2}:\d{2}(?::\d{2})?)',expand=False)
        orders['order_ts'] = _dt(orders['order_date'].dt.strftime('%Y-%m-%d')+' '+times)
    timestamp_available = orders['order_ts'].notna().mean()>=.95 and ('time' in hm or (orders['order_ts'].dropna().dt.hour.ne(0) | orders['order_ts'].dropna().dt.minute.ne(0)).any())
    orders['order_date'] = orders['order_date'].dt.normalize()
    raw_status = _series(source,hm,'status').combine_first(_series(source,hm,'note'))
    flags = order_flags(source,hm['order_id'],status_col=hm.get('status'),note_col=hm.get('note'),qty_col=hm.get('qty'))
    flags.index = _ids(pd.Series(flags.index)).values
    line_ids = _ids(l[lm['order_id']])
    if 'qty' in lm:
        negatives = set(line_ids[pd.to_numeric(l[lm['qty']],errors='coerce').lt(0)])
        flags.loc[flags.index.isin(negatives),'is_return'] = True
    return_rows = []
    for name,df in tables.items():
        m = maps[name]
        if 'order_id' not in m:
            continue
        returned = pd.Series(False,index=df.index)
        if any(kind in _key(name) for kind in ('tra hang','return')) and 'return_ts' in m:
            returned[:] = True
        if 'returned_qty' in m:
            returned |= pd.to_numeric(df[m['returned_qty']],errors='coerce').gt(0)
        if returned.any():
            ids = _ids(df.loc[returned,m['order_id']])
            flags.loc[flags.index.isin(set(ids)),'is_return'] = True
            return_rows.append(pd.DataFrame({'order_id':ids,'ts':_dt(_series(df.loc[returned],m,'return_ts',pd.NaT))}))
    views.returns = pd.concat(return_rows,ignore_index=True) if return_rows else pd.DataFrame(columns=['order_id','ts'])
    orders['status_kind'] = orders['status'].where(orders['status'].astype(str).str.strip().ne(''),orders['note']).map(status_kind).replace('', 'hoan_thanh')
    orders.loc[orders['order_id'].map(flags['is_return']).fillna(False),'status_kind'] = 'tra'
    orders.loc[orders['order_id'].map(flags['is_cancel']).fillna(False),'status_kind'] = 'huy'
    orders['pay_kind'] = orders['pay_kind'].map(pay_kind)
    orders['channel'] = orders['channel'].map(channel_kind)
    orders['customer_code'] = _ids(orders['customer_code'])

    # Identify catalogues by role, never by store ID.
    catalogues = [(n,d,m) for n,d,m in eligible if n not in (hn,ln) and 'product_name' in m
                  and ('product_code' in m or 'base_unit' in m) and 'order_id' not in m and 'factor' not in m]
    if catalogues:
        pn,p,pm = max(catalogues,key=lambda x:int('product_code' in x[2])*4 + int('group' in x[2]))
        products = pd.DataFrame({field_name:_series(p,pm,raw) for field_name,raw in
                                 [('code','product_code'),('name','product_name'),('group','group'),('base_unit','base_unit')]})
        products['code'] = _ids(products['code'])
        products.loc[products['code'].eq(''),'code'] = products.loc[products['code'].eq(''),'name'].map(key_text)
        report['mapping']['products'] = {'table':pn,'columns':pm}
    else:
        products = pd.DataFrame(columns=['code','name','group','base_unit'])
    lines = pd.DataFrame({'order_id':line_ids})
    for field_name in ('product_code','product_name','qty','qty_base','unit','line_amount','unit_price','cost_unit'):
        lines[field_name] = _series(l,lm,field_name,np.nan if field_name in ('qty','qty_base','line_amount','unit_price','cost_unit') else '')
    lines['product_code'] = _ids(lines['product_code'])
    if 'product_code' not in lm and not products.empty:
        names=products.drop_duplicates('name').set_index(products.drop_duplicates('name')['name'].map(key_text))['code']
        lines['product_code']=lines['product_name'].map(key_text).map(names).fillna('')
    absent = lines['product_code'].eq('')
    lines.loc[absent,'product_code'] = lines.loc[absent,'product_name'].map(key_text)
    for c in ('qty','qty_base','line_amount','unit_price','cost_unit'):
        lines[c] = pd.to_numeric(lines[c],errors='coerce')
    # Bill-level adjustment rows written between goods lines (voucher, loyalty points, shipping
    # fee, whole-bill discount) carry no quantity. They are not goods: revenue excludes bill
    # discounts and shipping (rulebook "Doanh thu một đơn"). A service fee stays a revenue line.
    if 'qty' in lm:
        adjustment = (lines['qty'].isna() | lines['qty'].eq(0)) & lines['product_name'].map(key_text).str.contains(ADJUSTMENT_ROW,regex=True)
        views.adjustments = lines.loc[adjustment,['order_id','product_name','line_amount']].reset_index(drop=True)
        lines = lines.loc[~adjustment].reset_index(drop=True)
        report['adjustment_rows'] = int(adjustment.sum())
    if products.empty:
        products = lines[['product_code','product_name','unit']].drop_duplicates('product_code').rename(columns={'product_code':'code','product_name':'name','unit':'base_unit'})
        products['group'] = ''
    products = products.drop_duplicates('code').reset_index(drop=True)
    products['aliases']=[[name] for name in products['name'].fillna('')]
    for dn,drug in tables.items():
        dm=maps[dn]
        if 'product_code' in dm and any(a in dm for a in ('prescription','active_ingredient')):
            for attr in ('prescription','active_ingredient'):
                if attr in dm:
                    lookup=pd.Series(drug[dm[attr]].values,index=_ids(drug[dm['product_code']])).groupby(level=0).first()
                    products[attr]=products['code'].map(lookup)
    catalog = products.set_index('code')
    if 'product_name' not in lm:
        lines['product_name'] = lines['product_code'].map(catalog['name']).fillna('')
    lines['group'] = lines['product_code'].map(catalog['group']).fillna('')
    for attr in ('prescription','active_ingredient'):
        if attr in catalog:
            lines[attr]=lines['product_code'].map(catalog[attr])
            role(attr,bool(lines[attr].notna().any()),'')
    lines['base_unit'] = lines['product_code'].map(catalog['base_unit']).fillna(lines['unit'])
    # Unit conversions from explicit tables/README. Unknown units stay unknown.
    conversions = {};ambiguous_conversions=set()
    for n,d in tables.items():
        m = maps[n]
        if not all(f in m for f in ('factor','large_unit','base_unit')):
            continue
        for _,row in d.iterrows():
            code = str(row[m['product_code']]) if 'product_code' in m else key_text(row[m['product_name']]) if 'product_name' in m else None
            if code is None:
                continue
            # Many unit catalogues contain only unit + factor-to-base; the
            # generic mapper also calls that same unit column "base_unit".
            # Its target is the PRODUCT's base unit, not a self conversion.
            base=str(row[m['base_unit']])
            if m['base_unit']==m['large_unit']:
                matching=products.loc[products['code'].eq(code)|products['name'].map(key_text).eq(code),'base_unit']
                if len(matching)!=1 or not key_text(matching.iloc[0]):continue
                base=str(matching.iloc[0])
            conversion=(pd.to_numeric(row[m['factor']],errors='coerce'),base)
            identity=(code,key_text(row[m['large_unit']]))
            if identity in conversions and conversions[identity]!=conversion:
                ambiguous_conversions.add(identity)
            conversions[identity]=conversion
    for identity in ambiguous_conversions:conversions.pop(identity,None)
    if ambiguous_conversions:report['warnings'].append('Conflicting explicit unit conversions rejected')
    report['unit_conversions']=[{'code':code,'unit':unit,'factor':float(factor),'base_unit':base} for (code,unit),(factor,base) in conversions.items()]
    if not catalogues:
        targets={}
        for (name,_),(factor,base) in conversions.items():targets.setdefault(key_text(name),set()).add(base)
        products['base_unit']=[next(iter(targets[key_text(n)])) if len(targets.get(key_text(n),set()))==1 else u
            for n,u in zip(products['name'],products['base_unit'])]
    lines['base_unit']=lines['product_code'].map(products.set_index('code')['base_unit']).fillna(lines['base_unit'])
    if 'qty_base' not in lm:
        from types import SimpleNamespace
        from .general_metrics import unit_factor
        conversion_view=SimpleNamespace(products=products,report=report)
        keys = list(zip(lines['product_code'],lines['unit'].map(key_text)))
        resolved={}
        for code,unit in set(keys):
            try:resolved[(code,unit)]=unit_factor(conversion_view,code,unit)
            except ValueError:resolved[(code,unit)]=np.nan
        lines['qty_base'] = lines['qty']*np.array([resolved[key] for key in keys])

    customer_tables = [(n,d,m) for n,d,m in eligible if n not in (hn,ln) and 'customer_code' in m and 'customer_name' in m and 'order_id' not in m]
    if customer_tables:
        cn,c,cm = max(customer_tables,key=lambda x:int('khach' in _key(x[0])))
        group = _series(c,cm,'customer_group')
        if _distinct(group)<2:
            tier = next((col for col in c.columns if _key(col) in TIER_COLUMNS), None)
            if tier is not None and _distinct(c[tier])>=2:
                group = c[tier].copy()
                cm = {**cm,'customer_group':tier}
        customers = pd.DataFrame({'code':_ids(c[cm['customer_code']]),'name':c[cm['customer_name']],
                                  'group':group}).drop_duplicates('code')
        cg = customers.set_index('code')
        orders['customer_name'] = orders['customer_code'].map(cg['name']).fillna(orders['customer_name'])
        orders['customer_group'] = orders['customer_code'].map(cg['group']).fillna('')
        for field_name in ('gender','address'):
            if field_name in cm:
                values=pd.Series(_series(c,cm,field_name).values,index=_ids(c[cm['customer_code']])).groupby(level=0).first()
                orders[field_name]=orders['customer_code'].map(values).fillna('')
        report['mapping']['customers'] = {'table':cn,'columns':cm}
    else:
        orders['customer_group'] = orders['customer_group'].fillna('')
        customers = pd.DataFrame({'code':orders['customer_code'],'name':orders['customer_name'],'group':orders['customer_group']}).drop_duplicates()
    has_codes = 'customer_code' in hm
    if has_codes:
        missing_name=orders['customer_name'].fillna('').astype(str).str.strip().eq('') & orders['customer_code'].ne('')
        orders.loc[missing_name,'customer_name']=orders.loc[missing_name,'customer_code']
    orders['customer_key'] = orders['customer_code'] if has_codes else orders['customer_name'].map(person_key)
    walkin = orders['customer_name'].map(is_walkin)
    if has_codes:
        walkin |= orders['customer_code'].eq('')
    orders.loc[walkin,'customer_key'] = ''
    orders.loc[walkin,'customer_group'] = ''
    views.orders,views.lines,views.products,views.customers = orders,lines,products,customers
    # Staff directory: orders may hold only staff codes while questions name the person.
    codes = set(orders['staff'].fillna('').astype(str).str.strip()) - {''}
    for n,d in tables.items():
        m = maps[n]
        if n in (hn,ln) or 'staff' not in m or 'order_id' in m or not codes:
            continue
        name_col = next((col for col in d.columns if col != m['staff'] and _key(col) in NAME_COLUMNS), None)
        if name_col is None:
            continue
        directory = {str(k).strip():str(v).strip() for k,v in zip(_ids(d[m['staff']]),d[name_col])
                     if str(k).strip() and pd.notna(v) and str(v).strip()}
        if directory and len(codes & set(directory))>=.5*len(codes):
            views.staff_names = directory
            report['mapping']['staff_directory'] = {'table':n,'code':m['staff'],'name':name_col}
            break

    for n,d in tables.items():
        m=maps[n]
        if any(kind in _key(n) for kind in ('thanh toan','phieu thu','so quy')) and all(x in m for x in ('order_id','payment_ts','payment_amount')):
            views.payments = pd.DataFrame({'order_id':_ids(d[m['order_id']]),'ts':_dt(d[m['payment_ts']]),
                                           'amount':pd.to_numeric(d[m['payment_amount']],errors='coerce'),
                                           'pay_kind':_series(d,m,'pay_kind').map(pay_kind)})
            break
    date_rate = float(orders['order_date'].notna().mean())
    join_rate = float(lines['order_id'].isin(orders['order_id']).mean())
    nonempty = orders['status'].fillna('').astype(str).str.strip()
    known = nonempty.map(key_text).str.contains(r'^ok$|xong|da lay|hoan thanh|hoan tat|da giao|thanh cong|complete|success|done|paid|giao xong|da ban|da thu|binh thuong|huy|cancel|tra|return|refund|dang|cho giao|shipping|delivering|shipped|void|that bai',regex=True)
    known |= nonempty.map(status_kind).isin(['huy','tra','dang_giao'])
    status_rate = float(known[nonempty.ne('')].mean()) if nonempty.ne('').any() else 1.
    # Notes contain free text; blank/no-status notes explicitly mean completed.
    amount_rate = float(lines['line_amount'].notna().mean())
    header_rate = None
    if 'header_goods_total' in hm:
        sums = lines.groupby('order_id')['line_amount'].sum()
        totals = pd.to_numeric(orders['header_goods_total'],errors='coerce')
        compared = orders['order_id'].map(sums)
        header_rate = float(np.isclose(compared,totals,atol=1,rtol=1e-6).mean())
    role('order_identity',has_order_id,'No source order identifiers' if not has_order_id else '')
    role('group',bool(products['group'].fillna('').ne('').any()),'Product grouping absent')
    for extra in ('gender','address'):
        role(extra,bool(orders[extra].fillna('').ne('').any()),'Source attribute absent')
    role('orders',unique and date_rate>=.95 and status_rate>=.95,
         '' if unique and date_rate>=.95 and status_rate>=.95 else 'Header uniqueness/date/status audit failed',
         unique_ids=bool(unique),date_parse_rate=date_rate,status_coverage=status_rate)
    role('lines',join_rate>=.95 and amount_rate>=.95 and (header_rate is None or header_rate>=.95),
         '' if join_rate>=.95 and amount_rate>=.95 and (header_rate is None or header_rate>=.95) else 'Line join/amount/header sum audit failed',
         join_rate=join_rate,amount_parse_rate=amount_rate,header_sum_rate=header_rate)
    for name,ok in [('products',len(products)>0),('customers','customer_name' in hm or has_codes),
                    ('customer_group',bool(orders['customer_group'].ne('').any())),('staff','staff' in hm),
                    ('channel','channel' in hm),('pay_kind','pay_kind' in hm),('order_ts',timestamp_available),
                    ('qty', 'qty' in lm and len(lines)>0 and lines['qty_base'].notna().all())]:
        role(name,ok,'' if ok else 'Required source column/catalogue absent')
    role('payments',bool(len(views.payments)),'' if len(views.payments) else 'No mapped payment journal')
    missing_returns=orders.loc[orders['status_kind'].eq('tra') & ~orders['order_id'].isin(views.returns['order_id']),'order_id']
    if len(missing_returns):
        views.returns=pd.concat([views.returns,pd.DataFrame({'order_id':missing_returns,'ts':pd.NaT})],ignore_index=True)
    role('returns',True,'Return state available; missing timestamps are not invented',timed_rows=int(views.returns['ts'].notna().sum()))
    report['warnings'].extend(meta.get('notes',[]))
    return views


def build_views(tables, meta):
    cache = None
    if meta.get('biz_dir'):
        cache = Path(cache_path_for(meta['biz_dir'])+'.'+VERSION+'.pkl')
        if cache.exists():
            try:
                with cache.open('rb') as f:
                    views=pickle.load(f)
                if views.report.get('build')==BUILD:
                    return views
            except (OSError,ValueError,EOFError,pickle.UnpicklingError,AttributeError):
                pass
    try:
        views=_build(tables,meta)
    except Exception as exc:
        views=Views(report={'version':VERSION,'build':BUILD,'roles':{},
                            'errors':[f'{type(exc).__name__}: {exc}']})
    if cache:
        temp=cache.with_name(cache.name+'.tmp'+str(os.getpid()))
        with temp.open('wb') as f:
            pickle.dump(views,f,protocol=pickle.HIGHEST_PROTOCOL)
        temp.replace(cache)
    return views

def _drop_totals(df,mapping):
    """Ignore explicitly labelled export totals, never forward-fill them as sales."""
    candidates=pd.Series(False,index=df.index)
    if 'order_id' in mapping:
        candidates |= df[mapping['order_id']].isna()
    if 'order_date' in mapping:
        candidates |= df[mapping['order_date']].isna()
    bad=pd.Series(False,index=df.index)
    for col in df.select_dtypes(include=['object','string']).columns:
        if str(col).startswith('_'):
            continue
        values=df.loc[candidates,col].map(key_text)
        hit=values.str.match(r'^(?:cong ngay|tong ngay|cong thang|tong thang|tong cong|cong ca|tong ket|subtotal|grand total|total|cong$|tong$|ghi chu)(?:\b|$)')
        bad.loc[hit.index] |= hit
    if 'qty' in mapping:
        item_missing=df[mapping['qty']].isna()
        for field_name in ('product_name','product_code'):
            if field_name in mapping:
                item_missing &= df[mapping[field_name]].isna()
        bad |= candidates & item_missing
    return df.loc[~bad].copy()

def channel_kind(value):
    key=key_text(value.replace('_',' ') if isinstance(value,str) else value)
    if key in ('quay','tai quay','ban tai quay','tai cua hang','cua hang','offline','counter','in store','store','shop','pos','truc tiep'):
        return 'counter'
    if key in ('dien thoai','dt','phone','telephone'):
        return 'phone'
    if key in ('zalo','zalo oa','oa'):
        return 'zalo'
    return key

VIEW_COLUMNS={
 'orders':['order_id','order_date','order_ts','status_kind','customer_key','customer_name','customer_code','staff','channel','pay_kind','header_goods_total'],
 'lines':['order_id','product_code','product_name','qty','qty_base','unit','line_amount','unit_price','cost_unit'],
 'products':['code','name','group','base_unit','aliases'],
 'payments':['order_id','ts','amount','pay_kind'],
 'returns':['order_id','ts'],
 'customers':['code','name','group'],
}

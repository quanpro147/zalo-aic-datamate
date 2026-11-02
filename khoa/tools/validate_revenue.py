"""Training-only schema fixtures for revenue, order counts, cancel rates and AOV.
No fixture in this file is imported by inference. Narrow patterns skip unsupported questions.
"""
import os, sys, json, re
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import pandas as pd
from datamate.loader import load_business
from datamate.helpers import *
from datamate.cleaning import key_text
R = os.path.join(HERE, '..', '..', 'data_raw', 'train')
Q = [json.loads(l) for l in open(os.path.join(R, 'questions.jsonl'), encoding='utf-8')]
A = {json.loads(l)['id']: json.loads(l) for l in open(os.path.join(R, 'answers.jsonl'), encoding='utf-8')}
cal = pd.read_csv(os.path.join(R, 'calendar.csv'))

def rev_flat(t, tb, oc, sc, ac, dc, qc=None, extra_ret=None):
    df = t[tb]
    v = valid_orders(df, oc, status_col=sc, qty_col=qc, return_ids=extra_ret)
    def g(p): return v.loc[p.mask(v[dc]), ac].sum()
    g.all_orders = df.drop_duplicates(oc)
    g.valid_orders = v.drop_duplicates(oc)
    g.order_col, g.date_col, g.status_col = oc, dc, sc
    return g

def rev_hl(t, hb, hoc, hsc, hdc, lb, loc, lac, ret_ids=None, lqc=None):
    h = t[hb]; l = t[lb]
    f = order_flags(h, hoc, status_col=hsc, return_ids=ret_ids)
    if lqc:
        f2 = order_flags(l, loc, qty_col=lqc)
        bad = set(f2.index[~f2.valid])
        f.loc[f.index.isin(bad), 'valid'] = False
    ok = h[h[hoc].isin(f.index[f.valid])]
    def g(p):
        ids = set(ok.loc[p.mask(ok[hdc]), hoc])
        return l.loc[l[loc].isin(ids), lac].sum()
    g.all_orders, g.valid_orders = h.drop_duplicates(hoc), ok.drop_duplicates(hoc)
    g.order_col, g.date_col, g.status_col = hoc, hdc, hsc
    return g

cfg = {
 'biz_101': lambda t: rev_flat(t,'ban_hang','Mã hóa đơn','Kết quả','Thanh tien','Ngày tháng'),
 'biz_105': lambda t: rev_flat(t,'SoBanHang','Mã hóa đơn','Status','Trị giá','Ngày giao dịch','so_luong'),
 'biz_112': lambda t: rev_flat(t,'So_chi_tiet_ban_hang','Mã đơn hàng','Trạng thái','Thành tiền','Ngày'),
 'biz_116': lambda t: rev_flat(t,'So_chi_tiet_ban_hang','Mã đơn hàng','Trạng thái','Thành tiền','Ngày'),
 'biz_106': lambda t: rev_hl(t,'DanhSachHoaDon','Mã hóa đơn','Trạng thái','Thời gian','DanhSachHoaDonChiTiet','Mã hóa đơn','Thành tiền'),
 'biz_109': lambda t: rev_hl(t,'DanhSachHoaDon','Mã hóa đơn','Trạng thái','Thời gian','DanhSachHoaDonChiTiet','Mã hóa đơn','Thành tiền'),
 'biz_128': lambda t: rev_hl(t,'DanhSachHoaDon','Mã hóa đơn','Trạng thái','Thời gian','DanhSachHoaDonChiTiet','Mã hóa đơn','Thành tiền'),
 'biz_111': lambda t: rev_hl(t,'don_hang','Mã chứng từ','Xử lý','NgayBan','chi_tiet_don','Ma don','T.Tiền'),
 'biz_123': lambda t: rev_hl(t,'don_hang','MaHoaDon','TinhTrang','NgayLap','chi_tiet_don','MaHoaDon','TriGia', ret_ids=set(t['tra_hang']['MaHoaDon'])),
 'biz_124': lambda t: rev_hl(t,'BanHang_HoaDon','Order ID','Trạng thái','Ngày bán','BanHang_ChiTietHoaDon','Mã giao dịch','Thanh tien'),
}
def main():
    from collections import Counter
    from evaluate import matches
    counts = Counter(); failures=[]
    for b, mk in cfg.items():
        t,m=load_business(R+'/data/'+b); f=mk(t)
        for q in Q:
            if q['business_id']!=b: continue
            k=key_text(q['question'])
            months=re.findall(r'thang (\d{1,2}) (?:nam )?(\d{4})',k)
            if len(months)!=1: continue
            bare=re.sub(r'thang \d{1,2} (?:nam )?\d{4}', ' PERIOD ',k)
            bare=' '.join(bare.split())
            category=None
            if re.fullmatch(r'(?:(?:tong|cho hoi|xem giup) )?(?:doanh thu|dthu)(?: trong)? PERIOD(?: (?:la )?(?:bao nhieu|bao nhiu|bnhiu|bn)(?: tien)?(?: a| ha)?)?',bare): category='revenue'
            elif re.fullmatch(r'(?:trong )?PERIOD (?:ti le|ty le) (?:don huy|huy don)(?: la)? (?:bao nhieu|bao nhiu|nhieu|nhiu|bnhiu|bn)',bare): category='cancel'
            elif re.fullmatch(r'(?:trong )?PERIOD (?:co )?(?:bao nhieu|bao nhiu|may) don(?: hang)?',bare): category='order_count'
            elif re.fullmatch(r'PERIOD (?:doanh thu|dthu) (?:binh quan|trung binh) (?:moi|mot) (?:don|bill)(?: la)? (?:bao nhieu|bao nhiu|bnhiu|bn)',bare): category='avg_order'
            if category is None and ('doanh thu' in bare or 'dthu' in bare):
                remainder=bare.replace('PERIOD','')
                for word in ['cho minh hoi','cho hoi','xem giup','tong cong','doanh thu','dthu','trong','cua hang','tong','la','bao nhieu','bao nhiu','bnhiu','nhieu','nhiu','bn','tien','a','ha','nhi']:
                    remainder=re.sub(r'\b'+word+r'\b',' ',remainder)
                if not remainder.strip(): category='revenue'
            if category is None and ('ti le' in bare or 'ty le' in bare) and 'huy' in bare:
                # No entity/amount/channel filters are supported by this fixture.
                remainder=bare.replace('PERIOD','')
                for word in ['cho hoi','trong','ti le','ty le','phan tram','don hang','don','bi huy','huy','la','bao nhieu','bao nhiu','bnhiu','nhieu','nhiu','bn','a','ha']:
                    remainder=re.sub(r'\b'+word+r'\b',' ',remainder)
                if not remainder.strip(): category='cancel'
            if category is None and 'don' in bare and not any(w in bare for w in ['huy','tra','dthu','doanh thu','ca sang','ca chieu','tu ','tren','khach','mat hang']):
                remainder=bare.replace('PERIOD','')
                for word in ['cho hoi','xem giup','trong','cua hang','ban duoc','ban dc','tong cong','so don hang','so don','don hang','don','co','la','bao nhieu','bao nhiu','bnhiu','nhieu','nhiu','may','bn','a','ha']:
                    remainder=re.sub(r'\b'+word+r'\b',' ',remainder)
                if not remainder.strip(): category='order_count'
            if category is None: continue
            p=Periods(q['as_of_date'],cal).month(int(months[0][0]),int(months[0][1]))
            h=f.all_orders; v=f.valid_orders
            if not p.mask(h[f.date_col]).any() and (p.end<h[f.date_col].min() or p.start>h[f.date_col].max()):
                pred={'type':'unanswerable'}
            else:
                hv=h.loc[p.mask(h[f.date_col])]; vv=v.loc[p.mask(v[f.date_col])]
                if category=='revenue': value=round_money(f(p))
                elif category=='order_count': value=len(vv)
                elif category=='avg_order': value=round_money(f(p)/len(vv)) if len(vv) else None
                else: value=pct(hv[f.status_col].map(status_kind).eq('huy').sum(),len(hv))
                pred={'type':'percent' if category=='cancel' else 'number','answer':value}
            ok=matches(pred,A[q['id']]); counts[(category,'ok' if ok else 'bad')]+=1
            if not ok: failures.append({'question':q,'got':pred,'expected':A[q['id']]})
    report={'counts':{f'{k[0]}/{k[1]}':v for k,v in counts.items()},'failures':failures}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    os.makedirs(os.path.join(HERE,'..','validation'),exist_ok=True)
    with open(os.path.join(HERE,'..','validation','train_helpers.json'),'w',encoding='utf-8') as out: json.dump(report,out,ensure_ascii=False,indent=2)
    return bool(failures)


if __name__=='__main__': sys.exit(main())

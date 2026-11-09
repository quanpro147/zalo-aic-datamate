"""Versioned advisory SOPs. The runtime split rulebook always takes precedence."""
from __future__ import annotations

import re
import pandas as pd
from .cleaning import key_text, strip_accents
from .helpers import Periods,Period

VERSION = 'sop-1'
RULES = {
    'debt': ('con no|cong no|thu no|tra no|mua chiu|qua han|tuoi no', 'Tính dư nợ từng đơn đến hết ngày hỏi; bỏ huỷ/COD, giữ đơn trả. Trừ khoản đã trả đến ngày hỏi; chỉ cộng dư dương. Không dùng dư nợ cuối dữ liệu cho ngày quá khứ.'),
    'inventory': ('ton kho|con ton|con hang|het hang|ton bao', 'Tồn tại ngày hỏi cần sổ nhập/bán/trả từ đầu dữ liệu hoặc snapshot đúng ngày. Quy về đơn vị cơ bản; đơn vị lớn trả [nguyên,lẻ].'),
    'price_effect': ('tang gia', 'So hai cửa sổ N ngày trước/sau lần tăng giá; không nhầm doanh thu với lượng. Bỏ huỷ/trả và quy đổi đơn vị.'),
    'profit': ('lai gop|lai rong|loi nhuan|tien lai|loi nhat', 'Giá vốn từng dòng theo rulebook của split. Lãi ròng trừ toàn bộ chi phí kỳ. Thiếu giá vốn thì unanswerable.'),
    'cancel': ('huy|huy don', 'order_flags: tử số số đơn huỷ; mẫu số mọi đơn đặt trong kỳ, kể cả trả/đang giao. Dùng pct.'),
    'import': ('nhap hang|gia nhap|nhap vao|phieu nhap|nha cung cap', 'Theo ngày phiếu, bỏ phiếu huỷ; bình quân giá nhập gia quyền số lượng, cùng đơn vị nhập.'),
    'pharmacy': ('ke don|hoat chat|han dung|het han|lo thuoc', 'Nối danh mục thuốc theo mã, hoạt chất đúng tên; lô hết hạn chỉ phần còn tồn, giá nhập chính lô.'),
    'delivery': ('dot giao|chua giao|giao hang', 'Đọc luật ngành: đếm từng đợt đã giao theo ngày giao, kể cả đơn trả sau đó.'),
    'staff': ('nhan vien|nv ban|tho nao|tho lam', 'Nhân viên bán giỏi nhất theo doanh thu, trả mã NV; thợ làm nhiều nhất theo lượt xe gồm bảo hành.'),
    'slow_mover': ('ban cham|khong ban duoc|hang e', 'Chỉ xét hàng từng bán trước kỳ; loại món pha chế khi hỏi hết hàng. Không nhầm bán chậm với chưa từng bán.'),
    'customer_rank': ('khach.*nhat|khach.*top|top.*khach', 'Xác định khách theo mã nếu có; loại khách lẻ; gộp cách viết nếu không có mã. Xếp theo tiêu chí hỏi.'),
    'top_k': ('top|ban chay|hot nhat|ban nhieu nhat', 'Bán chạy theo số lượng đơn vị cơ bản; valid_orders bỏ cả đơn huỷ/trả. top_k tie theo mã tăng dần, loại phí phục vụ.'),
    'avg_order': ('trung binh.*don|moi don|binh quan.*don', 'Doanh thu / số đơn hợp lệ khác nhau (không phải số dòng); round_money.'),
    'order_count': ('bao nhieu don|bao nhiu don|so don|may don', 'Đếm mã đơn khác nhau sau valid_orders và bộ lọc kỳ đặt; bỏ cả đơn có bất kỳ món trả.'),
    'price': ('gia ban|don gia|gia niem yet', 'Giá trên dòng bán ngày hỏi trước chiết khấu, quy đơn vị cơ bản; đọc luật nhiều mức giá của split.'),
    'qty_sold': ('bao nhieu chai|bao nhieu ly|bao nhieu goi|so luong|ban duoc.*bao nhieu', 'Cộng số lượng quy đổi về đơn vị cơ bản, chỉ đơn hợp lệ, nhóm hàng và tên khớp mã.'),
    'revenue': ('doanh thu|dthu|bao nhieu tien|bao nhiu tien|tien ban|thu ve', 'Cộng thành tiền dòng sau CK dòng; không trừ voucher đơn, không cộng VAT/ship. valid_orders loại cả đơn huỷ/trả, giữ đang giao. Theo ngày đặt; coverage trước khi tính.'),
}


def classify(question):
    q = key_text(question)
    tags = [k for k, (pattern, _) in RULES.items() if re.search(pattern, q)] or ['general']
    for tag, pattern in [('growth', 'so voi|tang truong|chenh lech'), ('tet', 'tet'),
                         ('shift', 'ca sang|ca chieu'), ('best_day', 'ngay nao|thu may|gio nao|thang nao')]:
        if re.search(pattern, q):
            tags.append(tag)
    typ = 'number'
    if re.search('phan tram|ti le|ty le|ti trong|ty trong', q) or '%' in question:
        typ = 'percent'
    if re.search('thang nao|ngay nao', q): typ = 'date'
    if re.search('nao.*nhat|nhat.*la gi|la gi|thu may|gio nao', q) or 'top_k' in tags or 'staff' in tags:
        typ = 'string'
    if re.search(r'top\s*[2-9]|top\s*\d{2}|liet ke|danh sach', q): typ = 'list'
    if ('debt' in tags and re.search('top|danh sach|liet ke', q)) or re.search('kem.*so tien', q): typ = 'table'
    if re.search('thung.*le|nguyen.*le|tang lien tuc', q): typ = 'list' if 'tang lien tuc' not in q else 'boolean'
    if re.search(r'(?:top\s*|\b)[2-9]\s+(?:mat hang|san pham|sp|mon|hang)\b',q): typ='list'
    if re.search('moi thang|tung thang|lan luot|moi loai|moi ben|moi hinh thuc|moi ca|thung.*le|hop.*le',q): typ='list'
    if re.search('thang nao|ngay nao',q): typ='date'
    if 'debt' in tags and re.search(r'(?:top\s*)?[2-9]\s+khach',q): typ='table'
    if re.search('tang lien tuc|luon cao hon thang truoc',q): typ='boolean'
    hard = any(t in tags for t in ('debt', 'inventory', 'price_effect', 'profit', 'pharmacy', 'growth', 'tet'))
    return {'version': VERSION, 'category': tags[0], 'tags': tags, 'answer_type_hint': typ,
            'difficulty': 'hard' if hard else 'normal', 'sop': [RULES[t][1] for t in tags if t in RULES and not (t=='order_count' and 'cancel' in tags)],
            'note': 'Type chỉ là gợi ý; không suy ra unanswerable từ từ khoá. Rulebook runtime ưu tiên hơn SOP.'}


def parse_time_expr(question, as_of, calendar=None):
    """Return advisory periods with offsets; leave unresolved text for intent/code interpretation."""
    q = re.sub(r'\btrc\b','truoc',strip_accents(question).lower())
    p = Periods(as_of, calendar)
    result, occupied = [], []
    # Resolve coordinated month phrases before single dates. A trailing year applies
    # to the whole list; retain textual order rather than regex-priority order.
    month_item = r'(?:(?:thang|th|t)\s*)?\d{1,2}(?:\s*[/\-]\s*(?:20\d{2}|\d{2}))?'
    month_list = (r'\b(?:thang|th|t)\s*\d{1,2}(?:\s*[/\-]\s*(?:20\d{2}|\d{2}))?'
                  r'(?:\s*(?:,|va|&)\s*'+month_item+r')+(?:\s+(?:nam\s+)?20\d{2})?')
    for match in re.finditer(month_list,q):
        shared=re.search(r'(?:nam\s+|\s)(20\d{2})$',match.group())
        text=match.group()[:shared.start()] if shared else match.group()
        items=list(re.finditer(r'(?:(?:thang|th|t)\s*)?(\d{1,2})(?:\s*[/\-]\s*(20\d{2}|\d{2}))?',text))
        years=[int(m[2]) for m in items if m[2]]
        common=int(shared[1]) if shared else years[0] if len(set(years))==1 else None
        pending=[]
        try:
            for item in items:
                # A standalone four-digit year at the end is not another month.
                if not 1<=int(item[1])<=12: raise ValueError('Invalid month list')
                period=p.month(int(item[1]),int(item[2]) if item[2] else common)
                pending.append({'expression':item.group(),'start':str(period.start.date()),'end':str(period.end.date()),
                                '_offset':match.start()+item.start()})
        except (ValueError,TypeError):
            continue
        result.extend(pending);occupied.append(match.span())
    def add(match, period):
        if any(match.start() < b and match.end() > a for a, b in occupied): return
        result.append({'expression': match.group(), 'start': str(period.start.date()), 'end': str(period.end.date()),'_offset':match.start()})
        occupied.append(match.span())
    patterns = [
        (r'\b20\d{2}-\d{2}-\d{2}\b',lambda m:p.day(m.group())),
        (r'\b(?:ngay\s*)?(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})\b', lambda m: p.day(f'{2000+int(m[3]) if len(m[3])==2 else int(m[3])}-{int(m[2]):02}-{int(m[1]):02}')),
        (r'\bquy\s*([1-4])(?:\s*[/ -]\s*(?:nam\s*)?(20\d{2}|\d{2}))?', lambda m: p.quarter(int(m[1]), int(m[2]) if m[2] else None)),
        (r'\b(?:(?:thang|th|t)\s*)?(\d{1,2})\s*[/\-]\s*(20\d{2}|\d{2})\b', lambda m: p.month(int(m[1]), int(m[2]))),
        (r'\bthang\s+(\d{1,2})\s+(?:nam\s+)?(20\d{2})\b', lambda m: p.month(int(m[1]), int(m[2]))),
        (r'\bthang\s+(\d{1,2})\b', lambda m: p.month(int(m[1]))),
        (r'\b(?:dip |mua )?tet(?:\s+(?:nam\s+)?(20\d{2}|nay|truoc|ngoai))?\b', lambda m: p.tet(int(m[1]) if m[1] and m[1].isdigit() else p.as_of.year-(m[1] in ('truoc','ngoai')) if m[1] else None)),
        (r'\b(\d+) ngay gan nhat\b', lambda m: p.last_n_days(int(m[1]))),
    ]
    for pattern, fn in patterns:
        for m in re.finditer(pattern, q):
            try: add(m, fn(m))
            except (ValueError, KeyError, TypeError): pass
    relatives = {'hom nay': p.today, 'hom qua': p.yesterday, 'hqua': p.yesterday, 'bua qua': p.yesterday,
                 'tuan nay': p.this_week, 'tuan roi': p.last_week, 'tuan truoc': p.last_week,
                 'thang nay': p.this_month, 'cung ky thang truoc': p.prev_month_same_days,
                 'thang truoc': p.prev_month_same_days if 'thang nay' in q and 'so' in q else p.last_month,
                 'quy nay': p.this_quarter, 'tu dau nam': p.ytd}
    for text, fn in relatives.items():
        for m in re.finditer(r'\b'+text+r'\b', q): add(m, fn())
    result.sort(key=lambda item:item.pop('_offset'))
    explicit=[h for h in result if re.search(r'\d',h['expression'])]
    if len(explicit)==1 and re.search(r'thang truoc do',q):
        anchor=Period(explicit[0]['start'],explicit[0]['end'])
        if anchor.start.day==1 and anchor.end==anchor.start+pd.offsets.MonthEnd(0):
            previous=p.prev_period(anchor)
            for hint in result:
                if hint['expression']=='thang truoc':
                    hint.update(start=str(previous.start.date()),end=str(previous.end.date()))
    return {'periods': result, 'advisory': True,
            'note': 'Intent/coder phải ghép khoảng từ/đến, kỳ so sánh và mốc dư nợ/tồn; không mặc định tháng này khi thiếu mốc.'}

"""General Vietnamese sales-intent rules; no business/question identifiers or gold."""
import re
import pandas as pd
from .cleaning import key_text, strip_accents, parse_number
from .helpers import Periods, match_name
from .sop import classify, parse_time_expr
from .metrics import Intent

ALIASES={'dthu':'doanh thu','hnay':'hom nay','hqua':'hom qua','bua qua':'hom qua',
         'bua nay':'hom nay','hom ni':'hom nay','thang trc':'thang truoc','tuan trc':'tuan truoc',
         'th truoc':'thang truoc','th trc':'thang truoc','thang tr':'thang truoc','so vs':'so voi',
         'thu vs':'thu so voi','khachs':'khach','nhoms':'nhom','thangs':'thang',
         'sangs':'sang','chieuf':'chieu','hown':'hon','cungf':'cung','tieenf':'tien',
         'ngayf':'ngay','naof':'nao','nawm':'nam','ddown':'don','ddieenj':'dien','thoaij':'thoai','luwowtj':'luot','vaf':'va','tawng':'tang','giamr':'giam','bans':'ban','thangs':'thang','binh quaan':'binh quan','mooix':'moi','quys':'quy','its':'it','xuaats':'xuat','khachs':'khach','ca chieuf':'ca chieu','bua nafy':'hom nay',
         # Telex typos seen in user questions (unaccented after strip_accents).
         'trc':'truoc','trawm':'tram','nhaats':'nhat','nhaapj':'nhap','mawtj':'mat','hangf':'hang',
         'tuwf':'tu','leen':'len','nhaf':'nha','cuwar':'cua','bij':'bi','khachf':'khach','nhieeu':'nhieu'}
UNSUPPORTED=(r'cong no|con no|khach no|khoan no|tuoi no|tra no|thu no|ton kho|con lai|con may|cuoi ngay|gia ban|don gia|gia nhap|nhap hang|nhap vao|nhap ve|nhap zia|nhap tru|so nhap|nhap .*binh quan|phieu nhap|gia binh quan|lai gop|lai rong|loi nhuan|tang gia|truoc va sau|gia tu|lo thuoc|het han|dot giao|chua giao|phieu bao hanh|von|lai nhat|loi nhat'
             r'|con thieu|thieu tien|trong kho|ton cuoi|nha cung cap|ncc|van dang ban|khong ban ra|ko ban ra|khong ban duoc|huy vi|ly do|(?:o|khach|tai) duong'
             r'|thu (?:mua )?may cu|khach phai tra|voucher|dung diem|tien bot|tra truoc|no them|tra bot|ban chiu'
             r'|trung thanh|sop nhat|doi y|cham chi|bao hanh|may moi|may cu|lai suat|hoa hong')
NEGATION=r'(?:khong|ko|k|hok|hong|hk|kh|khg|kg|chang|chua)'


def normalized(text):
    q=strip_accents(text).lower()
    for a,b in ALIASES.items():
        q=re.sub(r'\b'+re.escape(a)+r'\b',b,q)
    return q


def supported_question(question):
    key=key_text(normalized(question))
    if re.search(r'\btru (?:thuoc )?ke don ra\b',key):
        # 'các mặt hàng còn lại' denotes the requested complement, not remaining stock.
        key=re.sub(r'\b(?:cac )?mat hang con lai\b','mat hang',key)
    return not (re.search(UNSUPPORTED,key) or
                re.search(r'\bgia\b(?!\s+tri).*(?:bao nhieu|bao nhiu|bnhiu|bn)|(?:bao nhieu|bao nhiu).*\bgia\b',key) or
                re.search('tra hang vi|ly do tra|mua chiu|tra bot no',key))


def bounds(period):
    return {'start':str(period.start.date()),'end':str(period.end.date())}


def _entity(q,values):
    q=' '+key_text(q)+' '
    matches=[]
    for value in values:
        if not isinstance(value,str) or not key_text(value):
            continue
        key=key_text(value)
        if ' '+key+' ' in q:
            matches.append((len(key),value))
    if matches:
        return max(matches,key=lambda x:x[0])[1]
    # Controlled fuzzy matching only for an explicitly named entity phrase.
    phrase=re.search(r'(?:mat hang|san pham|sp|mon) (.+?)(?: trong | ban | thu ve | thang | la |$)',q.strip())
    if phrase and len(phrase[1].split())>=2:
        ranked=match_name(phrase[1],values,top=2)
        if ranked and ranked[0][1]>=.9 and (len(ranked)<2 or ranked[0][1]-ranked[1][1]>=.08):
            return ranked[0][0]
    return None


def parse_intent_rules(question,as_of,views=None,calendar=None):
    q=normalized(question)
    key=key_text(q)
    cls=classify(question)
    if not supported_question(question):
        return None
    P=Periods(as_of,calendar)
    hints=parse_time_expr(q,as_of,calendar)['periods']
    if not hints:
        year=re.search(r'\bnam\s*(20\d{2})\b',q)
        if year:
            hints=[{**bounds(P.year(int(year[1]))),'expression':year[0]}]
        else:
            return None
    period={k:hints[0][k] for k in ('start','end')}
    explicit_hints=[h for h in hints if re.search(r'\d',h['expression'])]
    # "Compared with the preceding month, revenue in March 2025 ..." is
    # anchored to March, not to the relative phrase resolved from today's date.
    if len(explicit_hints)==1 and re.search(r'so voi|so vs',q) and re.search(r'thang truoc|tuan truoc|ky truoc',q):
        period={k:explicit_hints[0][k] for k in ('start','end')}
    if not any(re.search(r'\d',h['expression']) for h in hints):
        for expr,fn in [('tu dau nam',P.ytd),('thang nay',P.this_month),('tuan nay',P.this_week),('tuan roi',P.last_week),('tuan truoc',P.last_week)]:
            if expr in key:
                period=bounds(fn());break
    if re.search(r'\btu\b.*1[/\-]1\b',q) and re.search('hom nay|nam nay',key):
        period=bounds(P.ytd())
    compare=None
    periods=[]
    # Explicit inclusive ranges, not two unrelated periods.
    range_months=[]
    if len(hints)>=2 and re.search(r'\btu\b.+\b(?:den|toi)\b',key) and not ('thang nay' in key or 'tu dau' in key):
        period={'start':hints[0]['start'],'end':hints[1]['end']}
        range_months=_months_between(period,P)
    # Distinct periods in question order (a question may repeat a month while comparing).
    distinct=list(dict.fromkeys((h['start'],h['end']) for h in hints))
    distinct=[{'start':s,'end':e} for s,e in distinct]
    if 'tet' in key:
        try:
            year=re.search(r'tet\s*(?:nam\s*)?(20\d{2})',q)
            year=int(year[1]) if year else P.as_of.year if 'tet nam nay' in key else None
            period=bounds(P.tet(year))
            if 'truoc tet' in key:
                if re.search('so voi|hon|kem|chenh|so ',key):
                    compare=bounds(P.before_tet(year))
                else:
                    period=bounds(P.before_tet(year))
            elif re.search('nam truoc|nam ngoai|cung ky',key):
                compare=bounds(P.tet(P.tet(year).end.year-1))
        except (ValueError,KeyError,TypeError):
            return None
    filters={}
    splits=[]
    compare_filters={}
    pay_hits=[]
    if 'ca chieu' in key:
        filters['shift']='afternoon'
    elif 'ca sang' in key:
        filters['shift']='morning'
    if 'ca chieu' in key and 'ca sang' in key:
        compare=period.copy()
    for text,value in [('chuyen khoan','chuyen_khoan'),('tien mat','tien_mat'),('cash','tien_mat'),
                       ('tien tuoi','tien_mat'),('cod','cod'),('ghi no','ghi_no'),('vi dien tu','vi_dien_tu'),('ewallet','vi_dien_tu'),('tm','tien_mat'),('ck','chuyen_khoan')]:
        if re.search(r'\b'+text+r'\b',key):
            filters['pay_method']=value
            pay_hits.append((key.find(text),value))
    if views is not None and not views.products.empty:
        product=_entity(q,views.products['name'].dropna().unique())
        if product:
            filters['product']=product
        group=_entity(q,views.products['group'].dropna().unique())
        if group and 'nhom' in key and 'khach' not in key:
            filters['group']=group
        if 'nhom' in key and not re.search('khach|nhoms',key) and not group:
            if not views.products['group'].fillna('').ne('').any():
                filters['group']='__requested_group__'
            else:
                return None
    if re.search('khach.*nhom|nhom khach|khach hang.*nhom',key):
        group=_entity(q,views.orders.get('customer_group',[])) if views is not None else None
        filters['customer_group']=group or '__requested_group__'
        filters.pop('group',None)
    if views is not None:
        for attr in ('staff','channel'):
            values=list(views.orders[attr].dropna().astype(str).unique()) if attr in views.orders else []
            names={}
            if attr=='staff':
                names={name:code for code,name in getattr(views,'staff_names',{}).items()}
                values+=list(names)
            value=_entity(q,values)
            if value:
                filters[attr]=names.get(value,value)
    channel_hits=[]
    for label,value in [('dien thoai','phone'),('zalo oa','zalo'),('tai quay','counter')]:
        if label in key:
            channel_hits.append((key.index(label),value));filters['channel']=value
    size=re.search(r'size\s*([ml])\b',q)
    if size:
        filters['size']=size[1].upper()
    if re.search('ke don|can don bac si|theo toa|ke toa',key):
        exclude=bool(re.search(r'\btru (?:thuoc )?ke don ra\b|\b(?:bo|loai) (?:thuoc )?ke don\b',key))
        filters['prescription']='no' if exclude or re.search(r'\b'+NEGATION+r' (?:can )?(?:ke don|can don|don bac si|theo toa|ke toa)',key) else 'yes'
    if 'hoat chat' in key:
        ingredient=_entity(q,views.products['active_ingredient'].dropna().unique()) if views is not None and 'active_ingredient' in views.products else None
        filters['active_ingredient']=ingredient or '__requested_ingredient__'
    if re.search(r'khach nu|khach nam|gioi tinh',key):
        filters['gender']='nu' if re.search('khach nu|nu gioi',key) else 'nam'
    elif re.search('dia chi|sinh song|quan nao|o quan',key):
        filters['missing']='address'
    if re.search('tinh ca.*huy|gom ca.*huy',key):
        filters['status']='all'
    amount_text=q.replace(normalized(filters.get('product','')),' PRODUCT ') if filters.get('product') else q
    is_percent='%' in amount_text or re.search(r'phan tram|ti le|ty le|ti trong|ty trong',key)
    money=bool(re.search(r'doanh thu|tien|revenue',key))
    k_match=re.search(r'(?:top\s*|liet ke\s*|cho (?:toi|minh)\s*)?\b(\d{1,2})\s*(?:khach|mat hang|san pham|sp\b|mon\b|hang\b)',key)
    k=int(k_match[1]) if k_match else 1
    metric='revenue' if money else None
    output='percent' if is_percent else 'number'
    rank_by='quantity'
    if re.search(r'\bhuy(?:r)?\b',key):
        metric='cancel_rate' if is_percent else 'cancel_count'
    elif re.search(r'trung binh|binh quan|gia tri trung binh',key) and re.search(r'don|bill|order',key):
        metric='avg_order'
    elif not re.search('nguoi ban|nhan vien|nv ban',key) and re.search(r'(khach|ai).*(nhat|cao nhat|so don)|top.*khach|khach.*chi tieu|\d+ khach',key):
        metric='top_customers'
        rank_by='orders' if re.search('nhieu don|nhiu don|so don|nhieu lan|nhiu lan',key) else 'revenue'
        output='list' if k>1 else 'string'
    elif re.search('nhan vien|nv ban|nguoi ban',key) and re.search('nhat|cao nhat',key):
        metric,rank_by,output='top_staff','revenue','string'
    elif re.search(r'chay nhat|ban chay|hot nhat|ban (?:duoc )?(?:nhieu|nhiu) nhat|ua chuong',key):
        metric='top_products'
        rank_by='orders' if 'ua chuong' in key else 'quantity'
        output='list' if k>1 else 'string'
    elif re.search('ngay nao|thang nao|gio nao|gio cao diem|ngay dat khach',key):
        metric='best_month' if 'thang nao' in key else 'best_hour' if 'gio' in key else 'best_day'
        rank_by='revenue' if money else 'orders'
        output='number' if metric=='best_hour' else 'date'
    elif re.search(r'(?:so |may |bao nhieu |bao nhiu |bnhiu |tong cong )?(?:don hang|don|bill)\b',key) and not money:
        metric='order_count'
    units='kg|gam|g|lon|chai|ly|phan|dia|cai|bo|goi|hop|vien|vi|tui|thung|bao|m3|m2|m|cuon|cay|tan|binh|bich|cuc|cap|chiec'
    unit_match=re.search(r'(?:bao nhieu|bao nhiu|bnhiu|bn|may|so|nhieu|nhiu)\s+('+units+r')\b(?!\s*tram)',key)
    unit=unit_match[1] if unit_match else None
    if metric is None or metric=='order_count' and filters.get('product') and not re.search('don|bill',key):
        if unit or filters.get('product') or filters.get('size') or re.search('so luong|ban ra',key):
            metric='qty_sold'
        elif re.search('ban duoc|ban dc|ban d[cw]|thu ve',key) and money:
            metric='revenue'
    if metric is None:
        return None
    threshold=None
    threshold_op='ge'
    threshold_matches=list(re.finditer(r'(>=|≥|tu|dat|tren|hon|it nhat|duoi|<)\s*(\d[\d.,]*)\s*(?:dong|d\b|don|lan|tro len|don khac)',q))
    if threshold_matches:
        m=threshold_matches[-1]
        threshold=float(parse_number(m[2]))
        threshold_op='gt' if m[1] in ('tren','hon') else 'lt' if m[1] in ('duoi','<') else 'ge'
        if re.search('khach',key):
            metric='customers_over'
        elif re.search(r'mat hang|san pham|\bsp\b',key) and re.search(r'don (?:hang )?khac|duoc mua|xuat hien|co mat',key):
            metric='products_over'
        elif re.search('so ngay|may ngay|nhieu ngay|nhiu ngay|dem.*ngay',key):
            metric='days_over'
        elif re.search('don',key):
            metric='orders_over'
        else:
            return None
        output='percent' if is_percent else 'number'
    if re.search('so ngay|may ngay|dem.*ngay|it nhat|tro len|≥|>=',q) and threshold is None and metric not in ('best_day','best_month','best_hour'):
        return None
    operation='total'
    nmonths=re.search(r'\b(\d{1,2}) thang (?:lien nhau|lien tiep|gan nhat)',key)
    if nmonths:
        last=P.month(_as_period(period).end.month,_as_period(period).end.year)
        periods=[bounds(P.month((last.start-pd.DateOffset(months=i)).month,(last.start-pd.DateOffset(months=i)).year)) for i in reversed(range(int(nmonths[1])))]
    yes_no=bool(re.search(r'co phai|phai khong|phai ko|dung khong|dung ko|hay khong',key))
    if re.search(r'tang lien tuc|(?:luon|deu) (?:cao )?hon thang truoc',key) or (
            yes_no and len(distinct)>=2 and re.search(r'xu huong|cao hon|tang',key)):
        if re.search(r'giam|thap hon|kem hon|it hon',key):
            return None  # trend metric only checks strictly increasing sequences
        operation,output='trend','boolean'
        periods=periods or range_months or distinct
    elif re.search('lan luot|tung thang|moi thang',key) and (len(hints)>1 or periods):
        operation,output='list','list'
    if operation in ('list','trend'):
        periods=periods or range_months or [{k:h[k] for k in ('start','end')} for h in hints]
        if len(periods)<2:
            return None
    growth=bool(compare or re.search(r'so voi|tang truong|chenh|hon hay kem|tang hay giam|tang hoac giam|giam .*so voi|hon.*thang truoc|kem.*thang truoc|cung ky.*nam truoc|so cung ky',key))
    if operation=='total' and growth:
        operation='growth' if is_percent else 'difference'
        if compare is None and 'tet' in key:
            return None  # Tết comparison base not understood; never fall back to the previous span
        if compare is None:
            explicit=[h for h in hints if re.search(r'\d',h['expression'])]
            if len(explicit)>1:
                compare={k:explicit[1][k] for k in ('start','end')}
            elif re.search('nam truoc|nam ngoai',key):
                compare=bounds(P.same_period_last_year(_as_period(period)))
            elif 'thang nay' in key:
                compare=bounds(P.prev_month_same_days())
            else:
                compare=bounds(P.prev_period(_as_period(period)))
    elif operation=='total' and is_percent and metric not in ('cancel_rate','customers_over'):
        operation='share'
    if metric=='revenue' and len(hints)>1 and re.search('lan luot|theo thu tu|liet ke|tung thang|moi thang',key) and not growth:
        operation,output='list','list'
        periods=periods or range_months or [{k:h[k] for k in ('start','end')} for h in hints]
    if metric=='best_month' and len(hints)>1:
        periods=range_months or [{k:h[k] for k in ('start','end')} for h in hints]
        period={'start':min(p['start'] for p in periods),'end':max(p['end'] for p in periods)}
    if yes_no and output!='boolean':
        return None  # yes/no question that the rules could not map to a boolean metric
    if re.search(r'nhan vien|\bnv\b|nguoi ban',key) and metric!='top_staff' and not filters.get('staff'):
        return None  # a named staff member that is not resolvable must not become a whole-shop total
    if len(set(v for _,v in pay_hits))>1 and not is_percent and not re.search('chenh|tang|giam|hon|kem',key):
        ordered=list(dict.fromkeys(v for _,v in sorted(pay_hits)))
        splits=[{'pay_method':v} for v in ordered]
        periods=[period.copy() for _ in ordered]
        operation,output='list','list'
        filters.pop('pay_method',None)
    if len(channel_hits)>1 and not is_percent and not re.search('chenh|tang|giam|hon|kem',key):
        ordered=list(dict.fromkeys(v for _,v in sorted(channel_hits)))
        splits=[{'channel':v} for v in ordered];periods=[period.copy() for _ in ordered]
        operation,output='list','list';filters.pop('channel',None)
    shift_hits=list(dict.fromkeys('morning' if m[1]=='sang' else 'afternoon'
        for m in re.finditer(r'\bca (sang|chieu)\b',key)))
    if len(shift_hits)==2:
        if re.search(r'so voi|so ca|hon|kem|chenh|tang hay giam|tang hoac giam',key):
            # First-mentioned shift is the numerator in the supported A-versus-B
            # wording. Reverse "so với B, A ..." remains on the code path.
            first=next(re.finditer(r'\bca (sang|chieu)\b',key)).start()
            if re.search(r'so voi|so ca',key[:first]):return None
            filters['shift']=shift_hits[0];compare_filters={'shift':shift_hits[1]}
            compare=period.copy();operation='growth' if is_percent else 'difference'
        elif re.search(r'lan luot|theo thu tu|moi ca|tung ca',key):
            splits=[{'shift':s} for s in shift_hits];periods=[period.copy(),period.copy()]
            filters.pop('shift',None);compare=None;operation=output='list'
        else:return None
    try:
        return Intent.from_dict(dict(metric=metric,period=period,compare_to=compare,filters=filters,k=k,
                                      rank_by=rank_by,unit=unit,output_type=output,operation=operation,
                                      periods=periods,threshold=threshold,threshold_op=threshold_op,splits=splits,
                                      compare_filters=compare_filters))
    except (ValueError,TypeError):
        return None


def _months_between(period,P):
    """Whole calendar months covered by an explicit 'từ tháng A đến tháng B' range."""
    start,end=pd.Timestamp(period['start']),pd.Timestamp(period['end'])
    if start.day!=1 or end!=end+pd.offsets.MonthEnd(0) or (end.year,end.month)<=(start.year,start.month):
        return []
    months=[]
    cursor=start
    while cursor<=end and len(months)<36:
        months.append(bounds(P.month(cursor.month,cursor.year)))
        cursor=cursor+pd.DateOffset(months=1)
    return months


def _as_period(value):
    from .helpers import Period
    return Period(value['start'],value['end'])

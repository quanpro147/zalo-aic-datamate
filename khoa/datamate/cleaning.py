"""Hàm làm sạch giá trị "bẩn" (đã kiểm chứng trên toàn bộ train + public_test).

- Tiền/số: '55.000đ', '25k', '11,067tr', '1.200.000đ', '25,000.0000', '129 000', '1 ly', '(53.500)'
- Ngày: datetime, serial Excel (45689), '01/02/2025', '1 thg 3 2025', '2025-01-01 06:03:04', '05/03' (năm lấy theo sheet)
- Chuỗi: chuẩn hoá theo đúng quy tắc chấm điểm, bỏ dấu để so khớp mờ.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
import unicodedata

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# Chuỗi
# ----------------------------------------------------------------------------

def norm_text(s) -> str:
    """Chuẩn hoá giống bộ chấm: NFC, lower, ký tự không phải chữ/số -> space, gộp space."""
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return ""
    s = unicodedata.normalize("NFC", str(s)).lower()
    s = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in s)
    return " ".join(s.split())


def strip_accents(s) -> str:
    if s is None:
        return ""
    s = str(s).replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


def col_key(c) -> str:
    """Khoá tên cột: tách camelCase/underscore ('MaHoaDon' -> 'ma hoa don')."""
    c = re.sub(r"(?<=[A-ZĐ]{2})(?=[A-ZĐ][a-zđ])", " ", str(c))
    c = re.sub(r"(?<=[a-zđ])(?=[A-ZĐ])", " ", c)
    return key_text(c.replace("_", " "))


def key_text(s) -> str:
    """Khoá so khớp: bỏ dấu + chuẩn hoá (dùng để nhận ra 'Hua Bich An' == 'Hứa Bích An')."""
    return norm_text(strip_accents(norm_text(s)))


_PHONE_RE = re.compile(r"\(?\+?\d[\d .\-]{7,}\d\)?")


def person_key(s) -> str:
    """Khoá xác định khách theo tên: bỏ số điện thoại đính kèm, bỏ dấu, bỏ hoa/thường, dấu câu."""
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return ""
    s = _PHONE_RE.sub(" ", str(s))
    return key_text(s)


# ----------------------------------------------------------------------------
# Số / tiền
# ----------------------------------------------------------------------------
_NUM_TOKEN = re.compile(r"^[+-]?[\d][\d.,]*$|^[+-]?[.,]\d+$")
_MULT = [
    (re.compile(r"(tỷ|tỉ|ty|ti|b)$"), 1e9),
    (re.compile(r"(triệu|trieu|tr|m)$"), 1e6),
    (re.compile(r"(nghìn|nghin|ngàn|ngan|k)$"), 1e3),
]
_CURRENCY = re.compile(r"(vnđ|vnd|đồng|dong|đ|₫|d)$")


def _parse_plain_number(t: str, has_mult: bool):
    """t chỉ gồm chữ số và . , ; trả float hoặc None."""
    if not _NUM_TOKEN.match(t):
        return None
    sign = 1.0
    if t[0] in "+-":
        if t[0] == "-":
            sign = -1.0
        t = t[1:]
    n_dot, n_com = t.count("."), t.count(",")
    if n_dot and n_com:
        # dấu xuất hiện sau cùng là dấu thập phân
        if t.rfind(".") > t.rfind(","):
            t = t.replace(",", "")
        else:
            t = t.replace(".", "").replace(",", ".")
    elif n_dot or n_com:
        sep = "." if n_dot else ","
        parts = t.split(sep)
        if len(parts) > 2:
            # nhiều dấu -> phân cách hàng nghìn
            if all(len(p) == 3 for p in parts[1:]):
                t = "".join(parts)
            else:
                return None
        else:
            left, right = parts
            if has_mult:
                t = left + "." + right  # '1,5tr', '11,067tr', '2.5k'
            elif len(right) == 3 and left not in ("", "0", "-0"):
                t = left + right  # '84,000', '45.000'
            else:
                t = left + "." + right  # '18.6', '0,5'
    try:
        return sign * float(t)
    except ValueError:
        return None


def parse_number(v):
    """Trả float (hoặc NaN nếu không đọc được). Không đổi chuỗi mã (SP0001) thành số."""
    if v is None:
        return np.nan
    if isinstance(v, (bool, np.bool_)):
        return float(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time, pd.Timestamp)):
        return np.nan
    s = str(v).strip().lower()
    if s in ("", "nan", "none", "null", "-", "--", "n/a", "na"):
        return np.nan
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    s = s.replace(" ", " ")
    # '12tr460' = 12.460.000 ; '2k5' = 2.500
    m = re.fullmatch(r"([+-]?)(\d+)\s*(tr|triệu|trieu|k|ty|tỷ)\s*(\d{1,3})\s*(đ|d|vnd|vnđ)?", s)
    if m:
        unit = {"tr": 1e6, "triệu": 1e6, "trieu": 1e6, "k": 1e3, "ty": 1e9, "tỷ": 1e9}[m.group(3)]
        frac = m.group(4)
        x = int(m.group(2)) * unit + int(frac) * unit / (10 ** len(frac))
        x = -x if (m.group(1) == "-") != neg else x
        return float(round(x, 6))
    if s.endswith("%"):
        s = s[:-1].strip()
    s = _CURRENCY.sub("", s).strip()
    mult = 1.0
    for rx, m in _MULT:
        mm = rx.search(s)
        if mm and mm.start() > 0 and (s[mm.start() - 1].isdigit() or s[mm.start() - 1] in " .,"):
            mult = m
            s = s[: mm.start()].strip()
            break
    s = _CURRENCY.sub("", s).strip()
    # '129 000' -> '129000'
    if re.fullmatch(r"[+-]?\d{1,3}( \d{3})+([.,]\d+)?", s):
        s = s.replace(" ", "")
    # '1 ly', '3 hộp' -> số lượng (bỏ đơn vị phía sau)
    m = re.fullmatch(r"([+-]?[\d.,]+)\s+([^\W\d_]{1,8}|m2|m3)", s)
    if m and mult == 1.0:
        s = m.group(1)
    s = s.replace(" ", "")
    if s.startswith("-"):
        neg, s = (not neg), s[1:]
    x = _parse_plain_number(s, mult != 1.0)
    if x is None:
        return np.nan
    x = x * mult
    if mult != 1.0:
        x = round(x, 6)
    return -x if neg else x


# ----------------------------------------------------------------------------
# Ngày giờ
# ----------------------------------------------------------------------------
_EXCEL_EPOCH = pd.Timestamp("1899-12-30")
_RX_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?$")
_RX_DMY = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?:[ T,]+(\d{1,2})[:h](\d{2})(?::(\d{2}))?)?$")
_RX_THG = re.compile(r"^(?:ngày\s*)?(\d{1,2})\s*(?:thg|tháng|th)\s*(\d{1,2})[,\s]*(?:năm\s*)?(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
_RX_DM = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})$")
_RX_TIME = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def _mk(y, mo, d, h=None, mi=None, se=None):
    try:
        y = int(y)
        if y < 100:
            y += 2000
        return pd.Timestamp(year=y, month=int(mo), day=int(d), hour=int(h or 0), minute=int(mi or 0), second=int(se or 0))
    except (ValueError, TypeError):
        return None


def parse_date(v, default_year=None, allow_serial=True):
    """Trả pd.Timestamp hoặc None."""
    if v is None:
        return None
    if isinstance(v, pd.Timestamp):
        return None if pd.isna(v) else v
    if isinstance(v, _dt.datetime):
        return pd.Timestamp(v)
    if isinstance(v, _dt.date):
        return pd.Timestamp(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        if allow_serial and not (isinstance(v, float) and math.isnan(v)) and 20000 <= float(v) <= 80000:
            return _EXCEL_EPOCH + pd.Timedelta(days=float(v))
        return None
    s = str(v).strip().lower()
    if not s:
        return None
    m = _RX_ISO.match(s)
    if m:
        return _mk(m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), m.group(6))
    m = _RX_DMY.match(s)
    if m:
        return _mk(m.group(3), m.group(2), m.group(1), m.group(4), m.group(5), m.group(6))
    m = _RX_THG.match(s)
    if m:
        return _mk(m.group(3), m.group(2), m.group(1), m.group(4), m.group(5), m.group(6))
    if default_year:
        m = _RX_DM.match(s)
        if m:
            return _mk(default_year, m.group(2), m.group(1))
    if allow_serial and re.fullmatch(r"\d{5}(\.\d+)?", s):
        f = float(s)
        if 20000 <= f <= 80000:
            return _EXCEL_EPOCH + pd.Timedelta(days=f)
    return None


def _is_time_value(v):
    if isinstance(v, _dt.time):
        return True
    return isinstance(v, str) and bool(_RX_TIME.match(v.strip()))


_DATE_NAME = re.compile(r"(ngay|date|thoi gian|time|han|luc|ngaygio|ngaylap|ngaynhap|ngayapdung|taoluc|thoigian|hsd)")
_ID_NAME = re.compile(r"(^ma|^so dien|sdt|phone|dien thoai|imei|ean|barcode|ma vach|cccd|^id|^stk|so tai khoan|mst|bien so|so hd dien tu|dia chi|address|^addr)")


def _looks_id_digits(vals) -> bool:
    """Chuỗi toàn chữ số dài (SĐT, mã vạch, IMEI) -> giữ dạng chuỗi."""
    n = lead0 = longd = 0
    for v in vals:
        if isinstance(v, str):
            t = v.strip()
            if t.isdigit():
                n += 1
                if len(t) >= 12:
                    longd += 1
                if t.startswith("0") and len(t) > 1:
                    lead0 += 1
    return n > 0 and (lead0 / n > 0.2 or longd / n > 0.5)


def infer_and_convert(series: pd.Series, col_name: str, sheet_years=None, min_frac=0.9):
    """Đoán kiểu và chuyển cột. Trả (series_mới, kind) với kind ∈ {date, number, time, text, empty}."""
    s = series
    nonnull = s[s.notna() & (s.astype(str).str.strip() != "")]
    if len(nonnull) == 0:
        return s.where(s.notna(), None), "empty"
    uniq = pd.unique(nonnull)
    sample = uniq if len(uniq) <= 5000 else np.random.RandomState(0).choice(uniq, 5000, replace=False)
    name_key = col_key(col_name)
    date_name = bool(_DATE_NAME.search(name_key))
    id_name = bool(_ID_NAME.search(name_key))
    quantity_name=not id_name and bool(re.search(r'^(?:sl(?:g|uong)?|s l|qty|quantity)\b|^slquy|so luong|quy ra dv le',name_key))
    numeric_parser=parse_quantity if quantity_name else parse_number
    if quantity_name: date_name=False

    n = len(sample)
    n_dtobj = sum(isinstance(v, (_dt.datetime, _dt.date, pd.Timestamp)) and not isinstance(v, _dt.time) for v in sample)
    n_datestr = 0
    n_num = 0
    n_time = 0
    n_serial = 0
    for v in sample:
        if _is_time_value(v):
            n_time += 1
            continue
        if isinstance(v, str) and not quantity_name:
            if parse_date(v, default_year=2000 if date_name else None, allow_serial=False) is not None:
                n_datestr += 1
                continue
        if isinstance(v, (int, float, np.integer, np.floating)) and 20000 <= float(v) <= 80000:
            n_serial += 1
        elif isinstance(v, str) and re.fullmatch(r"\d{5}(\.0+)?", v.strip()) and 20000 <= float(v) <= 80000:
            n_serial += 1
        if not isinstance(v, (_dt.datetime, _dt.date, pd.Timestamp)) and not np.isnan(numeric_parser(v)):
            n_num += 1

    is_date = False
    if not quantity_name and (n_dtobj + n_datestr) > 0 and (n_dtobj + n_datestr + n_serial) / n >= min_frac:
        is_date = True
    elif date_name and n_serial / n >= min_frac and not id_name:
        is_date = True
    if is_date:
        sy = sheet_years if sheet_years is not None else None
        cache = {}
        out = []
        vals = s.tolist()
        years = sy.tolist() if sy is not None else [None] * len(vals)
        for v, y in zip(vals, years):
            if v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip()):
                out.append(pd.NaT)
                continue
            k = (v if not isinstance(v, (list, dict)) else str(v), y)
            try:
                r = cache[k]
            except (KeyError, TypeError):
                r = parse_date(v, default_year=y)
                try:
                    cache[k] = r
                except TypeError:
                    pass
            out.append(pd.NaT if r is None else r)
        return pd.to_datetime(pd.Series(out, index=s.index), errors="coerce"), "date"

    if n_time / n >= min_frac:
        return s.map(lambda v: v.strftime("%H:%M:%S") if isinstance(v, _dt.time) else (None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v).strip())), "time"

    if n_num / n >= min_frac and not id_name and not _looks_id_digits(sample):
        cache = {}
        def conv(v):
            if v is None:
                return np.nan
            try:
                return cache[v]
            except KeyError:
                r = numeric_parser(v)
                cache[v] = r
                return r
            except TypeError:
                return numeric_parser(v)
        out = s.map(conv).astype(float)
        if out.notna().any() and (out.dropna() % 1 == 0).all() and out.abs().max() < 2**53:
            out = out.astype("Int64") if out.isna().any() else out.astype("int64")
        return out, "number"

    # text
    def tconv(v):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return None
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        if isinstance(v, (_dt.datetime, pd.Timestamp)):
            v = v.strftime("%Y-%m-%d %H:%M:%S").replace(" 00:00:00", "")
        t = " ".join(str(v).split())
        return t if t else None
    return s.map(tconv).astype(object), "text"


# ----------------------------------------------------------------------------
# Trạng thái đơn, thanh toán, khách lẻ (định nghĩa chuẩn theo rulebook)
# ----------------------------------------------------------------------------
_CANCEL = ("huy", "cancel", "cancelled", "canceled", "da huy", "bo don", "khach bo", "void", "khong lay", "khong giao duoc", "giao that bai",
           "that bai", "failed", "fail", "bom hang", "tu choi nhan", "khong nhan hang")
_RETURN = ("tra hang", "doi tra", "tra lai", "hoan hang", "hoan tra", "return", "refund", "khach tra", "tra ve", "mang tra")
# "khách trả hết / trả tiền / trả nợ / trả 200k" is a payment, not a goods return.
_PAYMENT_TRA = re.compile(r"\btra (?:het|tien|truoc|no|du|gop|sau|bot|mot phan)\b|\btra\s+[\d.,]+(?:\s*(?:k|nghin|trieu|d|dong))?\b")
_GOODS_AFTER_AMOUNT = re.compile(r"\btra\s+[\d.,]+\s*(?:mon|san pham|cai|chai|hop|goi|kg|cay)\b")
_STRONG_RETURN = ("tra hang", "doi tra", "tra lai", "hoan hang", "hoan tra", "return", "refund", "tra ve", "mang tra")
_NEGATED_RETURN = re.compile(r"\b(?:khong|chua)\s+(?:co\s+)?(?:mang\s+)?tra\b")
_SHIP = ("dang giao", "shipping", "delivering", "cho giao", "dang van chuyen", "in transit", "dang ship", "chua giao")


def status_kind(v) -> str:
    """Quy trạng thái về 1 trong: 'huy', 'tra', 'dang_giao', 'hoan_thanh', '' (trống)."""
    k = key_text(v)
    if not k:
        return ""
    payment_only = (bool(_PAYMENT_TRA.search(k)) and not _GOODS_AFTER_AMOUNT.search(k)
                    and not any(w in k for w in _STRONG_RETURN))
    negated_return = bool(_NEGATED_RETURN.search(k))
    if not payment_only and not negated_return and (any(w in k for w in _RETURN) or k in ("tra", "returned")):
        return "tra"
    # 'huy' is a whole word: substring matching falsely cancels 'đang vận chuyển'.
    if any(' '+w+' ' in ' '+k+' ' for w in _CANCEL):
        return "huy"
    if any(w in k for w in _SHIP) or k in ("shipped",):
        return "dang_giao"
    return "hoan_thanh"


_WALKIN = {"khach le", "kl", "le", "khach vang lai", "vang lai", "khach", "walk in", "walkin", "guest", "k l", "kh le", "khachle", "khong ten", "none", "nan"}


def is_walkin(v) -> bool:
    k = person_key(v)
    return (not k) or k in _WALKIN


def pay_kind(v) -> str:
    """Quy hình thức thanh toán về: tien_mat, chuyen_khoan, vi_dien_tu, the, cod, ghi_no, tra_gop."""
    k = key_text(v)
    if not k:
        return ""
    pk = f" {k} "
    has = lambda *ws: any(f" {w} " in pk for w in ws)
    if has("cod", "thu ho", "ship cod"):
        return "cod"
    if has("tra gop", "gop", "installment"):
        return "tra_gop"
    if has("ghi no", "no", "cong no", "credit", "debt", "tra sau", "mua chiu", "chiu"):
        return "ghi_no"
    if has("tien mat", "cash", "tm"):
        return "tien_mat"
    if has("chuyen khoan", "transfer", "ck", "bank", "ngan hang", "qr", "bank transfer"):
        return "chuyen_khoan"
    if has("vi", "vi dien tu", "ewallet", "e wallet", "momo", "zalopay", "zalo pay", "vnpay", "shopeepay", "wallet"):
        return "vi_dien_tu"
    if has("the", "card", "pos", "visa", "master", "quet the"):
        return "the"
    return k

# Quantity columns must not interpret the physical unit m as "million".
_QUANTITY_UNITS={'m','m2','m3','cm','mm','kg','g','gam','l','ml','lit','ly','lon','chai',
                 'hop','goi','vi','vien','qua','phan','cai','bo','cuon','cay','bao','tan',
                 'tui','thung','ket','binh','bich','cuc','chiec','dia','tam','thien','loc','met'}


def parse_quantity(value):
    if isinstance(value,str):
        text=value.strip().replace('\u00b2','2').replace('\u00b3','3')
        if text.startswith('(') and text.endswith(')'):
            return -parse_quantity(text[1:-1])
        match=re.fullmatch(r'([+-]?[\d.,]+)\s*([^\W\d_]+(?:(?:\s*\d+)(?:\s*[^\W\d_]+)?(?:\d)?)?)',text,re.UNICODE)
        prefix=key_text(re.match(r'[^\W\d_]+',match[2])[0]) if match else ''
        if match and (key_text(match[2]) in _QUANTITY_UNITS or prefix in _QUANTITY_UNITS):
            number=_parse_plain_number(match[1],False)
            return np.nan if number is None else number
    return parse_number(value)

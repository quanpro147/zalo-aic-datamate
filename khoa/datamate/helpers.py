"""Thư viện hàm ĐÃ KIỂM CHỨNG dùng trong code do LLM sinh ra (OceanBase DataPilot: asset engineering).

Mọi hàm ở đây hiện thực đúng định nghĩa trong rulebook (thời gian, làm tròn, xếp hạng, đơn hợp lệ,
xác định khách, định dạng đáp án). Code sinh ra nên GỌI các hàm này thay vì tự viết lại.
"""
from __future__ import annotations

import calendar as _cal
import datetime as _dt
import json
import math
import re
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd

from .cleaning import (is_walkin, key_text, norm_text, parse_date, parse_number, pay_kind,
                       person_key, status_kind, strip_accents)

__all__ = [
    "count_orders", "debt_by_order", "checked_merge", "shift_mask",
    "Period", "Periods", "round_money", "round2", "pct_change", "pct", "safe_div",
    "norm_text", "key_text", "person_key", "strip_accents", "parse_number", "parse_date",
    "status_kind", "pay_kind", "is_walkin", "map_status", "order_flags", "valid_orders",
    "top_k", "rank_desc", "match_name", "best_match", "find_rows", "dedupe_names",
    "answer", "unanswerable", "to_date", "data_range", "coverage", "weekday_vn",
    "ffill_block", "lookup_factor", "describe",
]


def checked_merge(left, right, *, validate, **kwargs):
    """Require explicit join cardinality; print row counts for independent review."""
    result=left.merge(right,validate=validate,**kwargs)
    print('JOIN',{'left_rows':len(left),'right_rows':len(right),'result_rows':len(result),'validate':validate})
    return result


def count_orders(df, order_col, period=None, date_col=None, status_col=None, qty_col=None, return_ids=None):
    """Count distinct valid order IDs, never sales lines. Defaults follow valid_orders."""
    valid=valid_orders(df,order_col,status_col=status_col,qty_col=qty_col,return_ids=return_ids)
    if period is not None:
        if date_col is None: raise ValueError('date_col required with period')
        valid=valid.loc[period.mask(valid[date_col])]
    print('ORDER_COUNT',{'rows':len(valid),'distinct_orders':int(valid[order_col].nunique())})
    return int(valid[order_col].nunique())


def debt_by_order(orders, payments, *, order_col, order_date_col, total_col,
                  status_col, pay_col, payment_order_col, payment_date_col,
                  payment_amount_col, as_of):
    """One row per order, dated payments preaggregated; retain returns, exclude cancel/COD.

    Apply any additional runtime rulebook/channel filters before calling. Does not
    infer missing opening balances or turn line totals into invoice grand totals.
    """
    if orders[order_col].duplicated().any():
        raise ValueError('orders must contain one header per order; do not join raw payment rows first')
    cutoff=to_date(as_of)
    order_days=pd.to_datetime(orders[order_date_col],errors='coerce').dt.normalize()
    valid=(order_days<=cutoff) & ~orders[status_col].map(status_kind).eq('huy') & ~orders[pay_col].map(pay_kind).eq('cod')
    selected=orders.loc[valid].copy()
    days=pd.to_datetime(payments[payment_date_col],errors='coerce').dt.normalize()
    paid=payments.loc[days<=cutoff].copy()
    paid_amount=pd.to_numeric(paid[payment_amount_col],errors='coerce')
    if paid_amount.isna().any(): raise ValueError('Missing/invalid payment amount')
    paid['_amount']=paid_amount
    sums=paid.groupby(payment_order_col)['_amount'].sum()
    totals=pd.to_numeric(selected[total_col],errors='coerce')
    if totals.isna().any(): raise ValueError('Missing invoice grand total for debt calculation')
    selected['_paid_as_of']=selected[order_col].map(sums).fillna(0)
    selected['_debt']=(totals-selected['_paid_as_of']).clip(lower=0)
    print('DEBT',{'cutoff':str(cutoff.date()),'orders':len(selected),'payment_rows':len(paid),
                  'positive_orders':int(selected['_debt'].gt(0).sum()),'total_debt':float(selected['_debt'].sum())})
    return selected


def shift_mask(series, start_hour=6, end_hour=14):
    """Hour filter [start,end); pass runtime shift boundaries explicitly when different."""
    hours=pd.to_datetime(series.astype(str),errors='coerce').dt.hour
    return (hours>=start_hour) & (hours<end_hour)

# ----------------------------------------------------------------------------
# Làm tròn
# ----------------------------------------------------------------------------

def round_money(x):
    """Tiền: làm tròn về đồng, nửa đồng làm tròn lên (rulebook)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return int(Decimal(str(float(x))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def round2(x):
    """Phần trăm / trung bình khác: 2 chữ số thập phân, nửa làm tròn lên."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return float(Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def safe_div(a, b):
    return None if b in (0, None) or (isinstance(b, float) and math.isnan(b)) else a / b


def pct_change(new, old):
    """% thay đổi so với kỳ trước (giảm ra số âm), làm tròn 2 chữ số."""
    r = safe_div(float(new) - float(old), float(old))
    return None if r is None else round2(r * 100)


def pct(part, whole):
    r = safe_div(float(part), float(whole))
    return None if r is None else round2(r * 100)


# ----------------------------------------------------------------------------
# Thời gian
# ----------------------------------------------------------------------------

def to_date(x):
    """Chuyển về pd.Timestamp (chỉ ngày)."""
    if isinstance(x, str):
        t = parse_date(x)
        if t is None:
            t = pd.Timestamp(x)
    else:
        t = pd.Timestamp(x)
    return t.normalize()


class Period:
    """Khoảng ngày [start, end] tính cả hai đầu (theo ngày)."""

    def __init__(self, start, end, label=""):
        self.start = to_date(start)
        self.end = to_date(end)
        self.label = label

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def mask(self, s):
        """Mask boolean cho Series ngày/giờ: start <= ngày <= end."""
        d = pd.to_datetime(s, errors="coerce").dt.normalize()
        return (d >= self.start) & (d <= self.end)

    def contains(self, d):
        d = to_date(d)
        return self.start <= d <= self.end

    def shift_days(self, n):
        return Period(self.start + pd.Timedelta(days=n), self.end + pd.Timedelta(days=n), self.label + f"{n:+d}d")

    def dates(self):
        return pd.date_range(self.start, self.end, freq="D")

    def __iter__(self):
        yield self.start
        yield self.end

    def __repr__(self):
        return f"Period({self.start.date()} -> {self.end.date()}{', ' + self.label if self.label else ''})"


class Periods:
    """Quy đổi mốc thời gian tương đối theo as_of_date + rulebook + calendar.csv.

    P = Periods(AS_OF, CALENDAR)
    P.today(), P.yesterday(), P.day('2026-03-05'), P.this_week(), P.last_week(),
    P.this_month(), P.prev_month_same_days(), P.month(3) / P.month(3, 2025), P.quarter(2, 2026),
    P.year(2025), P.ytd(), P.last_n_days(7), P.range('2026-01-01','2026-01-15'),
    P.until(d)  (từ đầu dữ liệu đến hết ngày d), P.tet(2026), P.before_tet(2026),
    P.prev_period(p) (kỳ liền trước cùng loại), P.same_period_last_year(p)
    """

    def __init__(self, as_of, calendar_df=None):
        self.as_of = to_date(as_of)
        self.cal = calendar_df

    # Explicit compatibility methods, all delegated to the documented date API.
    # P is a per-question instance, never a global module singleton.
    to_date = staticmethod(to_date)
    period = staticmethod(Period)

    # ngày
    def today(self):
        return Period(self.as_of, self.as_of, "hôm nay")

    def yesterday(self):
        d = self.as_of - pd.Timedelta(days=1)
        return Period(d, d, "hôm qua")

    def day(self, d):
        d = to_date(d)
        return Period(d, d, "ngày")

    def until(self, d=None):
        d = self.as_of if d is None else to_date(d)
        return Period(pd.Timestamp("1900-01-01"), d, "đến hết ngày")

    def range(self, a, b):
        return Period(a, b, "khoảng")

    def last_n_days(self, n):
        return Period(self.as_of - pd.Timedelta(days=n - 1), self.as_of, f"{n} ngày gần nhất")

    # tuần (thứ Hai -> Chủ nhật)
    def this_week(self):
        mon = self.as_of - pd.Timedelta(days=self.as_of.weekday())
        return Period(mon, self.as_of, "tuần này")

    def last_week(self):
        mon = self.as_of - pd.Timedelta(days=self.as_of.weekday() + 7)
        return Period(mon, mon + pd.Timedelta(days=6), "tuần trước")

    def week_of(self, d):
        d = to_date(d)
        mon = d - pd.Timedelta(days=d.weekday())
        return Period(mon, mon + pd.Timedelta(days=6), "tuần")

    # tháng
    def _year_for_month(self, m):
        y = self.as_of.year
        if pd.Timestamp(year=y, month=m, day=1) > self.as_of:
            y -= 1
        return y

    def month(self, m, y=None):
        """Tháng M/Y (cả tháng). Không ghi năm: năm nay nếu không sau hôm nay, ngược lại năm trước."""
        y = self._year_for_month(m) if y is None else (y + 2000 if y < 100 else y)
        last = _cal.monthrange(y, m)[1]
        return Period(pd.Timestamp(year=y, month=m, day=1), pd.Timestamp(year=y, month=m, day=last), f"tháng {m}/{y}")

    def this_month(self):
        return Period(self.as_of.replace(day=1), self.as_of, "tháng này")

    def last_month(self):
        """Cả tháng trước."""
        first = self.as_of.replace(day=1) - pd.Timedelta(days=1)
        return self.month(first.month, first.year)

    def prev_month_same_days(self):
        """Tháng trước, từ ngày 1 đến ngày trùng số với hôm nay (hoặc hết tháng nếu không có ngày đó)."""
        lm = self.last_month()
        day = min(self.as_of.day, lm.end.day)
        return Period(lm.start, lm.start.replace(day=day), "cùng kỳ tháng trước")

    def quarter(self, q, y=None):
        if y is None:
            y = self.as_of.year
            if pd.Timestamp(year=y, month=3 * (q - 1) + 1, day=1) > self.as_of:
                y -= 1
        y = y + 2000 if y < 100 else y
        m1 = 3 * (q - 1) + 1
        return Period(pd.Timestamp(year=y, month=m1, day=1), self.month(m1 + 2, y).end, f"quý {q}/{y}")

    def this_quarter(self):
        q = (self.as_of.month - 1) // 3 + 1
        p = self.quarter(q, self.as_of.year)
        return Period(p.start, self.as_of, "quý này")

    def year(self, y):
        return Period(pd.Timestamp(year=y, month=1, day=1), pd.Timestamp(year=y, month=12, day=31), f"năm {y}")

    def ytd(self):
        return Period(self.as_of.replace(month=1, day=1), self.as_of, "từ đầu năm")

    # lịch âm / Tết
    def _solar_of_lunar(self, lunar_year, lunar_month, lunar_day):
        c = self.cal
        if c is None:
            raise ValueError("Không có calendar.csv")
        r = c[(c["lunar_year"] == lunar_year) & (c["lunar_month"] == lunar_month) & (c["lunar_day"] == lunar_day)]
        if "lunar_leap" in c.columns:
            r2 = r[~r["lunar_leap"].astype(str).str.lower().isin(["true", "1"])]
            r = r2 if len(r2) else r
        if not len(r):
            raise ValueError(f"Không tra được ngày âm {lunar_day}/{lunar_month}/{lunar_year}")
        return to_date(r["date"].iloc[0])

    def tet(self, lunar_year=None):
        """Tết năm Y: 23 tháng Chạp (năm âm Y-1) -> hết mùng 10 tháng Giêng (năm âm Y)."""
        if lunar_year is None:
            # Tết gần nhất không sau hôm nay
            lunar_year = self.as_of.year
            if self._solar_of_lunar(lunar_year - 1, 12, 23) > self.as_of:
                lunar_year -= 1
        start = self._solar_of_lunar(lunar_year - 1, 12, 23)
        end = self._solar_of_lunar(lunar_year, 1, 10)
        return Period(start, end, f"Tết {lunar_year}")

    def before_tet(self, lunar_year=None):
        """Cùng số ngày ngay trước 23 tháng Chạp."""
        t = self.tet(lunar_year)
        return Period(t.start - pd.Timedelta(days=t.days), t.start - pd.Timedelta(days=1), "trước Tết")

    def lunar_of(self, d):
        c = self.cal
        r = c[pd.to_datetime(c["date"]).dt.normalize() == to_date(d)]
        return None if not len(r) else r.iloc[0].to_dict()

    # so sánh
    def prev_period(self, p: Period):
        """Kỳ liền trước cùng loại: tháng -> tháng trước (cả tháng), tuần -> tuần trước, khác -> lùi đúng số ngày."""
        if p.start.day == 1 and p.end == p.start + pd.offsets.MonthEnd(0):
            pm = p.start - pd.Timedelta(days=1)
            return self.month(pm.month, pm.year)
        return p.shift_days(-p.days)

    def same_period_last_year(self, p: Period):
        def back(d):
            try:
                return d.replace(year=d.year - 1)
            except ValueError:
                return d.replace(year=d.year - 1, day=28)
        return Period(back(p.start), back(p.end), "cùng kỳ năm trước")


_WD = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]


def weekday_vn(d):
    return _WD[to_date(d).weekday()]


def data_range(df, date_col):
    s = pd.to_datetime(df[date_col], errors="coerce").dropna()
    return (s.min().normalize(), s.max().normalize()) if len(s) else (None, None)


def coverage(period: Period, df, date_col):
    """'none' nếu kỳ nằm HOÀN TOÀN ngoài khoảng ngày có dữ liệu (-> unanswerable), 'partial', 'full'."""
    lo, hi = data_range(df, date_col)
    if lo is None or period.end < lo or period.start > hi:
        return "none"
    if period.start >= lo and period.end <= hi:
        return "full"
    return "partial"


# ----------------------------------------------------------------------------
# Đơn hàng
# ----------------------------------------------------------------------------

def map_status(series):
    """Series trạng thái -> 'huy' | 'tra' | 'dang_giao' | 'hoan_thanh' | ''."""
    cache = {}
    return series.map(lambda v: cache.setdefault(v, status_kind(v)) if not isinstance(v, float) else status_kind(v))


def order_flags(df, order_col, status_col=None, qty_col=None, return_ids=None, cancel_ids=None, note_col=None):
    """Bảng cờ theo đơn: is_cancel, is_return, valid (không huỷ và không trả).

    - status_col: cột trạng thái (đơn có BẤT KỲ dòng huỷ -> huỷ; BẤT KỲ dòng trả -> đơn trả hàng).
    - qty_col: dòng số lượng âm = trả hàng (shop ghi trả bằng dòng âm cùng mã đơn).
    - return_ids / cancel_ids: tập mã đơn trả / huỷ lấy từ bảng khác (vd bảng tra_hang).
    - note_col: shop không có cột trạng thái, trạng thái ghi trong ghi chú.
    """
    g = df[order_col]
    out = pd.DataFrame(index=pd.Index(g.dropna().unique(), name=order_col))
    out["is_cancel"] = False
    out["is_return"] = False
    for col in [c for c in (status_col, note_col) if c]:
        k = map_status(df[col].astype(object))
        out.loc[g[k == "huy"].dropna().unique(), "is_cancel"] = True
        out.loc[g[k == "tra"].dropna().unique(), "is_return"] = True
    if qty_col:
        q = pd.to_numeric(df[qty_col], errors="coerce")
        out.loc[g[q < 0].dropna().unique(), "is_return"] = True
    if return_ids is not None:
        ids = set(return_ids) & set(out.index)
        out.loc[list(ids), "is_return"] = True
    if cancel_ids is not None:
        ids = set(cancel_ids) & set(out.index)
        out.loc[list(ids), "is_cancel"] = True
    out["valid"] = ~(out["is_cancel"] | out["is_return"])
    return out


def valid_orders(df, order_col, status_col=None, qty_col=None, return_ids=None, cancel_ids=None, note_col=None):
    """Lọc dòng thuộc đơn tính doanh thu (không huỷ, không trả, kể cả trả một phần)."""
    f = order_flags(df, order_col, status_col, qty_col, return_ids, cancel_ids, note_col)
    ok = set(f.index[f["valid"]])
    return df[df[order_col].isin(ok)]


# ----------------------------------------------------------------------------
# Xếp hạng
# ----------------------------------------------------------------------------

def rank_desc(df, value_col, code_col=None, ascending=False):
    """Sắp theo tiêu chí (mặc định giảm dần), bằng nhau -> theo mã tăng dần (không mã -> theo tên/cột code_col)."""
    by = [value_col] + ([code_col] if code_col else [])
    asc = [ascending] + ([True] if code_col else [])
    return df.sort_values(by, ascending=asc, kind="mergesort")


def top_k(df, value_col, k=None, code_col=None, ascending=False):
    r = rank_desc(df, value_col, code_col, ascending)
    return r if k is None else r.head(k)


# ----------------------------------------------------------------------------
# So khớp tên (câu hỏi không dấu, viết tắt, sai chính tả)
# ----------------------------------------------------------------------------

def _tok(s):
    return key_text(s).split()


def _score(q, c):
    import difflib
    kq, kc = key_text(q), key_text(c)
    if not kq or not kc:
        return 0.0
    if kq == kc:
        return 1.0
    tq, tc = set(kq.split()), set(kc.split())
    inter = len(tq & tc)
    cover_c = inter / max(1, len(tc))
    cover_q = inter / max(1, len(tq))
    sub = 0.9 if (f" {kc} " in f" {kq} " or f" {kq} " in f" {kc} ") else 0.0
    ratio = difflib.SequenceMatcher(None, kq, kc).ratio()
    return max(sub * (0.7 + 0.3 * cover_c), 0.55 * cover_c + 0.25 * cover_q + 0.2 * ratio)


def match_name(query, candidates, top=5):
    """Trả list (ứng viên, điểm) giống `query` nhất (bỏ dấu, không phân biệt hoa thường)."""
    cands = pd.Series(list(candidates)).dropna().astype(str).unique()
    sc = sorted(((c, round(_score(query, c), 3)) for c in cands), key=lambda x: -x[1])
    return sc[:top]


def best_match(query, candidates, min_score=0.6):
    m = match_name(query, candidates, top=1)
    return m[0][0] if m and m[0][1] >= min_score else None


def find_rows(df, col, query):
    """Dòng có `col` khớp bỏ dấu với `query` (khớp chính xác theo key; không có thì khớp tốt nhất)."""
    k = key_text(query)
    keys = df[col].map(key_text)
    hit = df[keys == k]
    if len(hit):
        return hit
    b = best_match(query, df[col].dropna().unique())
    return df[df[col] == b] if b is not None else df.iloc[0:0]


def dedupe_names(series):
    """Map tên -> tên đại diện cho các cách viết chỉ khác dấu/hoa thường/SĐT kèm (cùng 1 khách)."""
    s = series.dropna().astype(str)
    keys = s.map(person_key)
    rep = {}
    for k, grp in s.groupby(keys):
        vc = grp.value_counts()
        # ưu tiên cách viết có dấu, phổ biến nhất
        best = sorted(vc.index, key=lambda x: (-(x != strip_accents(x)), -vc[x], x))[0]
        rep[k] = best
    return series.map(lambda v: rep.get(person_key(v), v) if isinstance(v, str) else v)


# ----------------------------------------------------------------------------
# Khác
# ----------------------------------------------------------------------------

def ffill_block(df, cols, key_col=None):
    """Điền ô trống bằng giá trị dòng phía trên (sổ ghi tay: dòng sau của cùng nhóm để trống)."""
    out = df.copy()
    if key_col is None:
        out[cols] = out[cols].ffill()
    else:
        out[cols] = out.groupby(out[key_col].ffill())[cols].ffill()
    return out


def lookup_factor(conv_df, name_col, unit_col, factor_col, name, unit):
    """Hệ số quy đổi của (tên hàng, đơn vị). Không có dòng quy đổi -> đơn vị cơ bản, hệ số 1."""
    if conv_df is None or unit is None:
        return 1
    k1, k2 = key_text(name), key_text(unit)
    r = conv_df[(conv_df[name_col].map(key_text) == k1) & (conv_df[unit_col].map(key_text) == k2)]
    return float(r[factor_col].iloc[0]) if len(r) else 1


def describe(df, n=5):
    """In nhanh cấu trúc 1 bảng (debug)."""
    print(df.shape)
    print(df.dtypes.to_string())
    print(df.head(n).to_string())


# ----------------------------------------------------------------------------
# Đáp án
# ----------------------------------------------------------------------------
_ANSWER = {}


def _py(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (pd.Timestamp, _dt.datetime, _dt.date)):
        return pd.Timestamp(v).strftime("%Y-%m-%d")
    if isinstance(v, (list, tuple, np.ndarray, pd.Series, pd.Index)):
        return [_py(x) for x in list(v)]
    if isinstance(v, dict):
        return {k: _py(x) for k, x in v.items()}
    return v


def _num(v):
    v = _py(v)
    if isinstance(v, str):
        x = parse_number(v)
        v = None if math.isnan(x) else x
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, float) and abs(v - round(v)) < 1e-9:
        return int(round(v))
    if isinstance(v, float):
        return round2(v)
    return v


def answer(type, value=None, reason=None):
    """GHI ĐÁP ÁN CUỐI. type ∈ number|percent|string|date|boolean|list|table|unanswerable.

    - number: tiền làm tròn về đồng trước khi gọi (round_money); số khác tự làm tròn 2 chữ số.
    - percent: số phần trăm (12.4 nghĩa là 12,4%), tự làm tròn 2 chữ số.
    - date: Timestamp/'YYYY-MM-DD'; câu hỏi theo THÁNG truyền chuỗi 'YYYY-MM'.
    - list: list có thứ tự; table: {"columns": [...], "rows": [[...], ...]} hoặc DataFrame.
    """
    t = str(type).strip().lower()
    if t == "unanswerable":
        _ANSWER.clear()
        _ANSWER.update({"type": "unanswerable", "reason": str(reason or value or "")})
        print("__ANSWER__" + json.dumps(_ANSWER, ensure_ascii=False))
        return _ANSWER
    if t == "number":
        val = _num(value)
    elif t == "percent":
        v = _num(value)
        val = None if v is None else round2(v)
    elif t == "date":
        v = _py(value)
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}", v.strip()):
            val = v.strip()
        else:
            val = to_date(v).strftime("%Y-%m-%d")
    elif t == "boolean":
        v = _py(value)
        if isinstance(v, str):
            v = key_text(v) in ("true", "co", "dung", "yes", "1", "phai")
        val = bool(v)
    elif t == "string":
        v = _py(value)
        if isinstance(v, list) and len(v) == 1:
            v = v[0]
        val = None if v is None else str(v)
    elif t == "list":
        v = _py(value)
        if not isinstance(v, list):
            v = [v]
        val = [(_num(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x) for x in v]
    elif t == "table":
        if isinstance(value, pd.DataFrame):
            value = {"columns": [str(c) for c in value.columns], "rows": value.values.tolist()}
        v = _py(value)
        rows = [[(_num(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x) for x in r] for r in v["rows"]]
        val = {"columns": [str(c) for c in v["columns"]], "rows": rows}
    else:
        raise ValueError(f"type không hợp lệ: {type}")
    if val is None:
        raise ValueError(f"Giá trị đáp án rỗng/NaN cho type={t}: {value!r}")
    _ANSWER.clear()
    _ANSWER.update({"type": t, "answer": val})
    print("__ANSWER__" + json.dumps(_ANSWER, ensure_ascii=False))
    return _ANSWER


def unanswerable(reason):
    return answer("unanswerable", reason=reason)

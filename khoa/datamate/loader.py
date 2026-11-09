"""Nạp gói dữ liệu một doanh nghiệp (csv/xlsx/sqlite) thành dict[str, DataFrame] đã làm sạch.

Quy tắc (theo rulebook §8 và README các shop):
- Tự dò dòng header (bỏ dòng tiêu đề 'SỔ CHI TIẾT BÁN HÀNG', header gộp 2 dòng).
- Sheet/ file cùng cấu trúc (mỗi tháng một sheet, tách _1/_2/_2025...) được gộp, thêm cột `_sheet`, `_file`.
- 'Ngày không ghi năm' lấy năm theo tên sheet/file.
- Bảng có mã đơn: dòng giống hệt nhau trong cùng đơn = lỗi xuất file -> giữ 1 dòng;
  ô chữ/ngày trống ở các dòng sau của cùng đơn -> lấy theo dòng có giá trị.
- Kết quả cache ra pickle để các worker thực thi code nạp nhanh.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pickle
import re
import sqlite3
import time
import warnings
from collections import OrderedDict, defaultdict

import numpy as np
import pandas as pd

from .cleaning import col_key, infer_and_convert, key_text, parse_number

warnings.filterwarnings("ignore")

CACHE_VERSION = "v13-acronym-units"


# ----------------------------------------------------------------------------
# Đọc thô
# ----------------------------------------------------------------------------

def _read_excel_raw(path):
    """Trả OrderedDict sheet -> list[list] giá trị thô."""
    out = OrderedDict()
    try:
        import python_calamine  # noqa: F401
        book = pd.read_excel(path, sheet_name=None, header=None, engine="calamine")
        for sh, df in book.items():
            df = df.astype(object).where(df.notna(), None)
            out[str(sh)] = df.values.tolist()
        return out
    except Exception:
        pass
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        out[str(ws.title)] = rows
    wb.close()
    return out


def _read_csv_raw(path):
    for enc in ("utf-8-sig", "utf-8", "cp1258", "latin1"):
        try:
            df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=enc, sep=None, engine="python")
            break
        except Exception:
            df = None
    if df is None:
        raise ValueError(f"cannot read {path}")
    rows = [list(df.columns)] + df.values.tolist()
    rows = [[(None if (isinstance(c, str) and c.strip() == "") else c) for c in r] for r in rows]
    return rows


def _is_blank(v):
    return v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, str) and not v.strip())


def _detect_header(rows, max_scan=15):
    """Chọn dòng header: nhiều ô chữ (không phải số/ngày) nhất trong các dòng đầu, và dòng sau có dữ liệu."""
    best, best_score = 0, -1
    for i, r in enumerate(rows[:max_scan]):
        score = 0
        for v in r:
            if isinstance(v, str) and v.strip() and np.isnan(parse_number(v)):
                score += 1
        if score > best_score:
            best, best_score = i, score
    return best


def _make_columns(rows, h):
    hdr = list(rows[h])
    width = max(len(r) for r in rows[h:h + 50]) if rows[h:h + 50] else len(hdr)
    hdr = hdr + [None] * (width - len(hdr))
    # header gộp 2 dòng: dòng trên điền vào ô trống của dòng dưới
    if h > 0:
        up = list(rows[h - 1]) + [None] * width
        for j in range(width):
            if _is_blank(hdr[j]) and not _is_blank(up[j]):
                hdr[j] = up[j]
    cols, seen = [], defaultdict(int)
    for j, c in enumerate(hdr):
        name = " ".join(str(c).split()) if not _is_blank(c) else f"col_{j}"
        seen[name] += 1
        if seen[name] > 1:
            name = f"{name}_{seen[name]}"
        cols.append(name)
    return cols, width


def _rows_to_df(rows):
    rows = [r for r in rows if r is not None]
    while rows and all(_is_blank(v) for v in rows[-1]):
        rows.pop()
    if not rows:
        return None
    h = _detect_header(rows)
    cols, width = _make_columns(rows, h)
    data = []
    hdr_key = [key_text(c) for c in cols]
    for r in rows[h + 1:]:
        r = list(r) + [None] * (width - len(r))
        r = r[:width]
        if all(_is_blank(v) for v in r):
            continue
        # dòng header lặp lại
        if sum(1 for a, b in zip(r, hdr_key) if isinstance(a, str) and key_text(a) == b) >= max(2, len(cols) // 2):
            continue
        data.append([None if _is_blank(v) else v for v in r])
    df = pd.DataFrame(data, columns=cols)
    # bỏ cột hoàn toàn trống, tên tự sinh
    drop = [c for c in df.columns if c.startswith("col_") and df[c].isna().all()]
    return df.drop(columns=drop)


_YEAR_RX = re.compile(r"(20\d\d)")


def fix_mojibake(name: str) -> str:
    """Tên file bị hỏng mã hoá khi giải nén zip ('Danh s├ích' -> 'Danh sách')."""
    try:
        fixed = name.encode("cp437").decode("utf-8")
        return fixed if fixed != name else name
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def _year_of(name):
    m = _YEAR_RX.findall(str(name))
    return int(m[-1]) if m else None


def _stem_group(stem):
    """'BanHang_T1_2025' -> 'BanHang', 'So_chi_tiet_ban_hang_1' -> 'So_chi_tiet_ban_hang'."""
    s = re.sub(r"([_\- ]?(T|Thang|Thg|thang)?\d{1,2})?[_\- ]?(20\d\d)$", "", stem)
    s = re.sub(r"[_\- ]\d{1,2}$", "", s)
    return s or stem


_MONTHY_SHEET = re.compile(r"^(sheet\d*|t\d{1,2}.*|th(a|á)ng.*|\d{1,2}[._\- ]\d{4}|\d{4}[._\- ]\d{1,2}|.*20\d\d.*)$", re.I)


# ----------------------------------------------------------------------------
# Hậu xử lý theo nhóm đơn
# ----------------------------------------------------------------------------
_ORDER_KEYS = ("ma don", "ma hoa don", "ma hd", "so hd", "don so", "so don", "ma bill", "bill", "ma chung tu",
               "so chung tu", "order", "hoa don", "invoice", "ma phieu ban", "stt don", "ma giao dich")


def find_order_col(df):
    best = None
    for c in df.columns:
        k = col_key(c)
        if k in ("hd", "stt") or any(w in k for w in _ORDER_KEYS):
            if "nhap" in k or "thu" in k.split() or "tra hang" in k or "phieu thu" in k:
                continue
            s = df[c]
            if s.dtype == object and s.notna().mean() > 0.5:
                vals = s.dropna().astype(str)
                if vals.nunique() < len(vals):  # có lặp -> bảng dòng hàng
                    return c
                best = best or c
            elif k == "stt" and pd.api.types.is_numeric_dtype(s) and s.notna().mean() > 0.5 and s.nunique() < len(s):
                return c
    return best


def _postprocess(df, notes, tname):
    oc = find_order_col(df)
    if oc is None:
        return df
    n0 = len(df)
    if df[oc].dropna().astype(str).nunique() < df[oc].notna().sum():
        df = df.drop_duplicates(keep="first").reset_index(drop=True)
        if len(df) < n0:
            notes.append(f"[{tname}] bỏ {n0 - len(df)} dòng trùng hoàn toàn trong cùng đơn (cột đơn '{oc}', lỗi xuất file, rulebook §8).")
    # điền ô trống ở các dòng sau của cùng đơn (chỉ cột chữ / ngày)
    g = df[oc]
    if g.notna().sum() == 0:
        return df
    filled = []
    for c in df.columns:
        if c == oc or c.startswith("_"):
            continue
        s = df[c]
        if not s.isna().any() or s.notna().sum() == 0:
            continue
        if not (s.dtype == object or pd.api.types.is_datetime64_any_dtype(s)):
            continue
        sub = pd.DataFrame({"g": g, "v": s}).dropna(subset=["g"])
        nun = sub.groupby("g")["v"].nunique()
        if (nun <= 1).all():
            first = sub.dropna(subset=["v"]).groupby("g")["v"].first()
            new = s.copy()
            mask = s.isna() & g.notna()
            new[mask] = g[mask].map(first)
            nfill = int((new.notna() & s.isna()).sum())
            if nfill:
                df[c] = new
                filled.append(f"{c}({nfill})")
    if filled:
        notes.append(f"[{tname}] điền ô trống theo dòng cùng đơn '{oc}': " + ", ".join(filled[:12]))
    return df


# ----------------------------------------------------------------------------
# README: bảng quy đổi ghi trong README
# ----------------------------------------------------------------------------
_CONV_RX = re.compile(r"^\s*[-*]\s*(.+?):\s*1\s+(.+?)\s*=\s*([\d.,]+)\s+(.+?)\s*$")


def parse_readme_conversions(text):
    rows = []
    for line in text.splitlines():
        m = _CONV_RX.match(line)
        if m:
            f = parse_number(m.group(3))
            if not np.isnan(f):
                rows.append({"ten_hang": m.group(1).strip(), "don_vi_lon": m.group(2).strip(),
                             "he_so": f, "don_vi_co_ban": m.group(4).strip()})
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["he_so"] = df["he_so"].astype(int) if (df["he_so"] % 1 == 0).all() else df["he_so"]
    return df


# ----------------------------------------------------------------------------
# API chính
# ----------------------------------------------------------------------------

def _clean_df(df, sheet_years=None):
    kinds = {}
    for c in list(df.columns):
        newc, kind = infer_and_convert(df[c].astype(object), c, sheet_years=sheet_years)
        df[c] = newc
        kinds[c] = kind
    return df, kinds


def load_business_raw(biz_dir):
    """Đọc + làm sạch toàn bộ. Trả (tables: dict, meta: dict)."""
    t0 = time.time()
    files = sorted(os.listdir(biz_dir))
    pieces = []  # dict(stem_group, sheet, sig, df, file)
    sqlite_tables = OrderedDict()
    readme = ""
    file_sigs = defaultdict(set)
    for fn_raw in files:
        p = os.path.join(biz_dir, fn_raw)
        fn = fix_mojibake(fn_raw)
        stem, ext = os.path.splitext(fn)
        ext = ext.lower()
        if fn.lower() == "readme.md":
            readme = open(p, encoding="utf-8", errors="replace").read()
            continue
        try:
            if ext in (".csv", ".tsv", ".txt"):
                df = _rows_to_df(_read_csv_raw(p))
                if df is not None:
                    pieces.append(dict(group=_stem_group(stem), sheet=None, df=df, file=fn))
            elif ext in (".xlsx", ".xlsm", ".xls"):
                sheets = _read_excel_raw(p)
                for sh, rows in sheets.items():
                    d = _rows_to_df(rows)
                    if d is not None and len(d.columns) > 0 and len(d) > 0:
                        pieces.append(dict(group=_stem_group(stem), sheet=sh.strip(), df=d, file=fn))
            elif ext in (".sqlite", ".db", ".sqlite3"):
                con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
                names = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
                for t in names:
                    d = pd.read_sql_query(f'select * from "{t}"', con)
                    d = d.astype(object).where(d.notna(), None)
                    sqlite_tables[t] = (d, fn)
                con.close()
        except Exception as e:  # file lỗi -> bỏ qua, ghi chú
            pieces.append(dict(group="_error_" + stem, sheet=None, df=pd.DataFrame({"error": [repr(e)]}), file=fn))
    for pc in pieces:
        pc["sig"] = tuple(key_text(c) for c in pc["df"].columns)
        file_sigs[pc["file"]].add(pc["sig"])

    notes = []
    # gộp các mảnh cùng nhóm file + cùng cấu trúc (mỗi tháng một sheet, file tách _1/_2026...)
    groups = OrderedDict()
    for pc in pieces:
        groups.setdefault((pc["group"], pc["sig"]), []).append(pc)
    used = defaultdict(int)
    tables = OrderedDict()
    kinds_all = {}
    sources = {}
    for (grp, sig), lst in groups.items():
        sheets = {pc["sheet"] for pc in lst}
        only_sig = all(len(file_sigs[pc["file"]]) == 1 for pc in lst)
        if len(sheets) > 1 or only_sig or not lst[0]["sheet"]:
            name = grp
        elif re.match(r"^sheet\d*$", lst[0]["sheet"], re.I):
            name = f"{grp}_{lst[0]['sheet']}"
        else:
            name = lst[0]["sheet"]
        used[name] += 1
        tname = name if used[name] == 1 else f"{name}_{used[name]}"
        frames = []
        multi = len(lst) > 1
        for pc in lst:
            df = pc["df"].copy()
            if multi:
                df["_file"] = pc["file"]
                df["_sheet"] = pc["sheet"] or ""
            df["__year"] = _year_of(pc["sheet"]) or _year_of(pc["file"])
            frames.append(df)
        df = pd.concat(frames, ignore_index=True)
        years = df.pop("__year")
        df, kinds = _clean_df(df, sheet_years=years if years.notna().any() else None)
        df = _postprocess(df, notes, tname)
        tables[tname] = df
        kinds_all[tname] = kinds
        sources[tname] = [pc["file"] + (f" [sheet {pc['sheet']}]" if pc["sheet"] else "") for pc in lst][:40]
        if multi:
            notes.append(f"[{tname}] gộp {len(lst)} sheet/file cùng cấu trúc; cột `_file`, `_sheet` ghi nguồn.")
    for t, (d, fn) in sqlite_tables.items():
        d, kinds = _clean_df(d)
        d = _postprocess(d, notes, t)
        tables[t] = d
        kinds_all[t] = kinds
        sources[t] = [f"{fn}:{t}"]
    conv = parse_readme_conversions(readme)
    if conv is not None:
        tables["_readme_quydoi"] = conv
        kinds_all["_readme_quydoi"] = {c: ("number" if c == "he_so" else "text") for c in conv.columns}
        sources["_readme_quydoi"] = ["README.md (danh sách 'Quy đổi đơn vị')"]
        notes.append("[_readme_quydoi] bảng quy đổi đơn vị trích từ README (ten_hang, don_vi_lon, he_so, don_vi_co_ban).")
    meta = {"readme": readme, "kinds": kinds_all, "sources": sources, "notes": notes,
            "load_seconds": round(time.time() - t0, 2), "biz_dir": os.path.abspath(biz_dir)}
    return tables, meta


def _dir_signature(biz_dir):
    h = hashlib.md5(CACHE_VERSION.encode())
    for fn in sorted(os.listdir(biz_dir)):
        p = os.path.join(biz_dir, fn)
        st = os.stat(p)
        h.update(f"{fn}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8", "replace"))
    h.update(os.path.abspath(biz_dir).encode("utf-8", "replace"))
    return h.hexdigest()[:16]


def default_cache_dir():
    return os.environ.get("DATAMATE_CACHE", os.path.join(os.environ.get("TMPDIR", "/tmp") if os.name != "nt" else os.environ.get("TEMP", "."), "datamate_cache"))


def cache_path_for(biz_dir, cache_dir=None):
    cache_dir = cache_dir or default_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{os.path.basename(os.path.normpath(biz_dir))}_{_dir_signature(biz_dir)}.pkl")


def load_business(biz_dir, cache_dir=None):
    """Nạp có cache. Trả (tables, meta)."""
    cp = cache_path_for(biz_dir, cache_dir)
    if os.path.exists(cp):
        try:
            with open(cp, "rb") as f:
                return pickle.load(f)
        except Exception:
            pass
    tables, meta = load_business_raw(biz_dir)
    tmp = cp + f".tmp{os.getpid()}"
    with open(tmp, "wb") as f:
        pickle.dump((tables, meta), f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, cp)
    return tables, meta

"""Deterministic expansion of shop-owner shorthand whose model rewrite is error-prone.

Measured on public1000 v9 logs: the 9B rewrite turned "đh" (đơn hàng) into "doanh thu" or
"điện thoại", and "cất hàng" / "đánh hàng về" (buying stock) were read as sales revenue by both
the rule parser and the LLM intent. Only unambiguous whole-word forms are expanded; the original
question is always kept in the log.
"""
import re

_WORD = r'(?<![0-9A-Za-zÀ-ỹ])'
_END = r'(?![0-9A-Za-zÀ-ỹ])'
_DH = re.compile(_WORD + r'(đh|dh|ĐH|DH|Đh)' + _END)
_PURCHASE = re.compile(_WORD + r'(cất hàng|cat hang|đánh hàng|danh hang)' + _END,re.IGNORECASE)
_ENTITY_DH = re.compile(r'(?:sản phẩm|san pham|mã|ma|model|loại|loai)\s*$',re.IGNORECASE)
_PURCHASE_CUES = re.compile(r'\b(?:tiệm|tiem|quán|quan|shop|cửa hàng|cua hang|nhập|nhap|về|ve|hết|het|bao nhiêu|bao nhieu|tiền|tien)\b',re.IGNORECASE)


def expand_shorthand(text: str) -> str:
    def order(match):
        return match.group(0) if _ENTITY_DH.search(text[:match.start()]) else 'đơn hàng'
    out=_DH.sub(order,text)
    if _PURCHASE_CUES.search(out):
        out=_PURCHASE.sub('nhập hàng',out)
    return out

# PLAN: sales book rows carry the base-unit quantity in "Số lượng lẻ"; keep rows of the item
# PLAN: "Thép cuộn phi 8 Hòa Phát" dated 2026-01-01..2026-01-31, drop cancelled and returned rows, sum kg.
import unicodedata
def fold(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', str(text).casefold()) if unicodedata.category(ch) != 'Mn').strip()
book = tables['SoBanHang'].copy()
book['Ngày mua'] = pd.to_datetime(book['Ngày mua'], errors='coerce')
print(book['Ghi chú TT'].value_counts(dropna=False).to_dict())
print(tables['_readme_quydoi'].to_string())
item = book[book['Mặt hàng'].map(fold).str.contains('thep cuon phi 8 hoa phat', regex=False)]
period = item[item['Ngày mua'].between(pd.Timestamp('2026-01-01'), pd.Timestamp('2026-01-31'))]
status = period['Ghi chú TT'].map(fold)
kept = period[~status.str.contains('huy|tra', regex=True)]
print(kept.groupby(['Mặt hàng', 'DonVi'])[['SL bán', 'Số lượng lẻ']].sum().to_dict())
answer('number', int(pd.to_numeric(kept['Số lượng lẻ'], errors='raise').sum()))

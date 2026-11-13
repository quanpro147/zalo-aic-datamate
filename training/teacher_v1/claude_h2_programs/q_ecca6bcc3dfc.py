# PLAN: the question needs công nợ, số tiền khách đã trả; list every released table and its columns.
# PLAN: if no table records it, the shop does not track this information -> unanswerable, not 0.
schema = {name: list(frame.columns) for name, frame in tables.items()}
for name, cols in schema.items():
    print(name, cols)
keywords = ['debt', 'nợ', 'paid', 'đã trả', 'payment']
hits = {name: [c for c in cols if any(k in str(c).lower() for k in keywords)] for name, cols in schema.items()}
hits = {k: v for k, v in hits.items() if v}
print({'matching_columns': hits})
populated = False
for name, cols in hits.items():
    frame = tables[name]
    for col in cols:
        if frame[col].astype(str).str.strip().replace({'nan': '', 'None': ''}).ne('').any():
            populated = True
print({'populated': populated})
if not populated:
    unanswerable('Dữ liệu của cửa hàng không ghi công nợ, số tiền khách đã trả')

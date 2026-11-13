# PLAN: the question needs địa chỉ khách hàng; inspect every table for a column holding that attribute.
# PLAN: if the shop never records it, the question is unanswerable, not 0.
keywords = ['address', 'địa chỉ', 'dia chi', 'đường']
found = {}
for name, frame in tables.items():
    for col in frame.columns:
        if any(k in str(col).lower() for k in keywords):
            values = frame[col].astype(str).str.strip().replace({'nan': '', 'None': ''})
            found[name + '.' + str(col)] = int(values.ne('').sum())
print({'candidate_columns_non_empty_rows': found})
if not any(found.values()):
    unanswerable('Dữ liệu của cửa hàng không ghi địa chỉ khách hàng')

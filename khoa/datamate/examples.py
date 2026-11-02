"""Executable, schema-neutral few-shot patterns; fixtures are synthetic, never train IDs."""

SALES = '''
# Example schema: sales(order_id, placed_at, status, amount, qty, product_id).
# Map these illustrative names to actual profile columns before solving.
df = tables['sales']
period = P.this_month()
valid = valid_orders(df, 'order_id', status_col='status', qty_col='qty')
selected = valid.loc[period.mask(valid['placed_at'])]
print('period', period, 'rows', len(selected), 'orders', selected['order_id'].nunique())
'''

EXAMPLES = {
    'revenue': SALES + "answer('number', round_money(selected['amount'].sum()))",
    'order_count': SALES + "answer('number', int(selected['order_id'].nunique()))",
    'avg_order': SALES + "answer('number', round_money(selected['amount'].sum()/selected['order_id'].nunique()))",
    'cancel': '''
df = tables['sales']
period = P.this_month()
# Status must be consistent per order; aggregate flags before counting rows.
flags = order_flags(df, 'order_id', status_col='status', qty_col='qty')
orders = df.drop_duplicates('order_id')
ids = orders.loc[period.mask(orders['placed_at']), 'order_id']
print('all orders', len(ids), 'cancelled', flags.loc[ids, 'is_cancel'].sum())
answer('percent', pct(flags.loc[ids, 'is_cancel'].sum(), len(ids)))
''',
}


def examples_for(tags):
    return [{'category':t, 'code':EXAMPLES[t]} for t in tags if t in EXAMPLES][:2]

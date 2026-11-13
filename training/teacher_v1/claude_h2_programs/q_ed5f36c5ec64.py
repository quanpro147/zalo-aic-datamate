# PLAN: "hôm qua" = the day before today; count distinct orders (bills) placed that day
# PLAN: that are not cancelled and not returned.
orders = tables['dm_orders'].copy()
orders['order_date'] = pd.to_datetime(orders['order_date'], errors='coerce')
day = pd.Timestamp(AS_OF) - pd.Timedelta(days=1)
that_day = orders[orders['order_date'].dt.normalize().eq(day)]
print({'day': str(day.date()), 'all_orders': int(that_day['order_id'].nunique()), 'by_status': that_day['status_kind'].value_counts().to_dict()})
answer('number', int(that_day.loc[that_day['is_valid_sale'].fillna(False), 'order_id'].nunique()))

"""Typed SQL request compilation and deterministic output formatting.

The model supplies a query, not executable Python or a computed numeric answer.
DuckDB performs the SQL parse/bind checks inside the sandbox.
"""
import datetime
import json
import math
import re
from decimal import Decimal

import numpy as np
import pandas as pd

from .helpers import round_money,round2

TYPES=('number','percent','string','date','boolean','list','table','unanswerable','abstain')
SQL_SCHEMA={'type':'object','properties':{
    'query':{'type':'string'},'type':{'type':'string','enum':list(TYPES)},
    'rounding':{'type':'string','enum':['money','decimal','none']},'reason':{'type':'string'}},
    'required':['query','type','rounding','reason'],'additionalProperties':False}

SQL_TASK='''Return SQL request JSON only: query, type, rounding, reason. Use DuckDB SQL dialect.
Generate ONE read-only SELECT or WITH ... SELECT. No Python, imports, answer(), DDL or DML.
Use exact quoted identifiers from the runtime schema. No fabricated tables or literal final answers.
Reason through scan, row filters, joins, grouping, ordering and projection within SQL CTEs/comments.
Print no prose outside JSON. If required data is demonstrably absent, type=unanswerable,
query="", reason explains the missing source. Uncertain binding: type=abstain, query="".
Return scalar types as one cell; list as one ordered column OR one ordered row of requested
measures; table as entity label first followed by requested measures. Preserve requested order.
rounding=money for VND, decimal for averages/quantities, none for identifiers or integer counts.
Percent returns 100*numerator/denominator (not a fraction); NULLIF guards denominator zero.
Sales runtime tables already restore flat continuation fields. dm_sales/dm_orders, when listed,
are audited canonical views. Filter is_valid_sale=true for revenue, not for cancel-rate denominator.
Keep pending deliveries; exclude entire returned orders. Use line_amount for revenue and qty*cost_unit
(SOLD quantity, never qty_base) for COGS. LEFT JOIN for exclusions, keeping unmapped non-excluded
products. Aggregate payments per invoice before any customer join, using dated payments at cutoff.
For debt exclude COD/marketplace/cancelled, retain returns, clip positive debt per invoice before
grouping customer. A date/order-status filter MUST NOT remove continuation lines before restoration.
Fix failed queries using the supplied DuckDB error and exact available schema. Never change the
requested metric or omit a requested filter to make the query run.'''
SQL_TASK+='''
Interpret "compared with the preceding month, revenue in month M/Y" with M/Y as
the numerator and its immediately preceding month as baseline, not today's month.
Use product codes across aliases; spelling variants on sales lines must not drop
rows of the same SKU. Expiry product lists sort by earliest remaining qualifying
expiry per product, then product code; monetary/period lists preserve question order.
When listed, use dm_lots.qty_base (remaining stock) and cost_base for expiring-lot
cost; dm_inventory.snapshot_date must match the requested inventory date. Never
use a current snapshot for a historical date or cumulative returns for past lots.'''
SQL_TASK+='''
SUM silently skips NULLs. Before COGS, weighted averages or inventory valuation,
check every included numeric input is populated and finite (e.g. COUNT(*) equals
COUNT(cost_unit)); an incomplete cost column is not zero cost. Before a dimension
join, prove its key is unique; before a filtered quantity sum, bind a real SKU and
requested unit. Do not turn missing product/receipt/snapshot matches into zero.'''


def compile_request(value):
    if not isinstance(value,dict) or set(value)!=set(SQL_SCHEMA['required']):
        raise ValueError('SQL request needs query,type,rounding,reason only')
    if value['type'] not in TYPES or value['rounding'] not in ('money','decimal','none'):
        raise ValueError('Invalid SQL answer type/rounding')
    if not isinstance(value['query'],str) or not isinstance(value['reason'],str):
        raise ValueError('SQL query/reason must be strings')
    if value['type'] in ('abstain','unanswerable'):
        if value['query'].strip() or not value['reason'].strip():
            raise ValueError('Decline requires empty query and explicit reason')
        if value['type']=='abstain':
            return 'print('+repr('__ANSWER__'+json.dumps({'type':'abstain','reason':value['reason']},ensure_ascii=False))+')'
        return 'unanswerable('+repr(value['reason'])+')'
    if not value['query'].strip(): raise ValueError('Empty SQL query')
    return ('# Typed SQL request; serialization is provided by the runtime.\n'
            'result = sql('+repr(value['query'])+')\n'
            'print({"rows":len(result),"columns":list(result.columns)})\n'
            'print(result.head(10).to_string(index=False))\n'
            'sql_result_answer(result, '+repr(value['type'])+', '+repr(value['rounding'])+')')


def format_result(frame,typ,rounding='none'):
    if typ=='percent': rounding='decimal'
    def cell(value):
        if pd.isna(value): raise ValueError('SQL returned NULL; do not turn missing data into zero')
        if isinstance(value,np.generic): value=value.item()
        if isinstance(value,(pd.Timestamp,datetime.date,datetime.datetime)):
            return pd.Timestamp(value).strftime('%Y-%m-%d')
        if isinstance(value,Decimal): value=float(value)
        if isinstance(value,(int,float)) and not isinstance(value,bool):
            if not math.isfinite(value): raise ValueError('Nonfinite SQL result')
            if rounding=='money': return round_money(value)
            if rounding=='decimal': return round2(value)
        return value
    if typ=='table':
        return {'columns':list(map(str,frame.columns)),
                'rows':[[cell(x) for x in row] for row in frame.itertuples(index=False,name=None)]}
    if typ=='list':
        if len(frame)>1 and len(frame.columns)>1:
            raise ValueError('List requires one ordered row or one ordered column')
        return [cell(x) for row in frame.itertuples(index=False,name=None) for x in row]
    if frame.shape!=(1,1): raise ValueError('Scalar SQL answer requires exactly one row and one column')
    value=cell(frame.iloc[0,0])
    if typ in ('number','percent'):
        if isinstance(value,bool) or not isinstance(value,(int,float)):
            raise ValueError('SQL numeric answer must be numeric')
        return round2(value) if typ=='percent' else value
    if typ=='boolean':
        if not isinstance(value,bool): raise ValueError('SQL boolean answer requires TRUE/FALSE, not integer')
        return value
    if typ=='date':
        if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}(?:-\d{2})?',value):
            raise ValueError('SQL date requires ISO YYYY-MM or YYYY-MM-DD')
        return value
    if typ=='string':
        if not isinstance(value,str): raise ValueError('SQL string answer requires a text label')
        return value
    raise ValueError('Unsupported SQL result type')

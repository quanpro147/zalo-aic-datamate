"""Strict, bounded read-only inspection protocol. No generated Python/SQL is accepted."""
import json

import pandas as pd

from .data_context import key_stats, join_stats


CHECK_FIELDS = {'op', 'table', 'columns', 'right_table', 'right_columns', 'value', 'limit'}
# Single source for the probe contract: the wire schema, the prompt text and the local
# validator are all derived from this table, so a schema-valid plan is never rejected
# locally for a column count. op: (min left columns, max left columns, join, search value)
OPS = {'describe': (1, 3, False, False), 'key': (1, 3, False, False), 'join': (1, 3, True, False),
       'date_bounds': (1, 1, False, False), 'find_values': (1, 1, False, True)}
MAX_CHECKS, NAME_LEN, VALUE_LEN = 3, 160, 80


def _names(low, high):
    return {'type': 'array', 'items': {'type': 'string', 'maxLength': NAME_LEN}, 'minItems': low, 'maxItems': high}


def _variant(op, low, high, join=False, search=False):
    return {'type': 'object', 'properties': {
        'op': {'type': 'string', 'enum': [op]},
        'table': {'type': 'string', 'maxLength': NAME_LEN},
        'columns': _names(low, high),
        'right_table': {'type': 'string', 'maxLength': NAME_LEN} if join else {'type': 'null'},
        'right_columns': _names(low, high) if join else _names(0, 0),
        'value': {'anyOf': [{'type': 'string', 'maxLength': VALUE_LEN}, {'type': 'null'}]} if search else {'type': 'null'},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 5}},
        'required': sorted(CHECK_FIELDS), 'additionalProperties': False}


# A join is split per key count so both sides are forced to the same number of columns.
PROBE_SCHEMA = {'type': 'object', 'properties': {'checks': {'type': 'array', 'maxItems': MAX_CHECKS,
    'items': {'anyOf': [variant for op, (low, high, join, search) in OPS.items()
                        for variant in ([_variant(op, n, n, join=True) for n in range(low, high+1)] if join
                                        else [_variant(op, low, high, search=search)])]}}},
    'required': ['checks'], 'additionalProperties': False}


def contract_text():
    def cols(low, high): return f'exactly {low} column' if low == high else f'{low}..{high} distinct columns'
    rules = [f'{op}: {cols(low, high)}' + ('; right_table plus the same number of right_columns' if join else '; right_table null, right_columns []')
             + ('; value null or a literal substring' if search else '; value null') for op, (low, high, join, search) in OPS.items()]
    return 'Per-op contract: ' + ' | '.join(rules) + '.'


def validate_plan(plan, tables=None):
    if not isinstance(plan, dict) or set(plan) != {'checks'} or not isinstance(plan['checks'], list) or len(plan['checks']) > MAX_CHECKS:
        raise ValueError('Probe needs {checks: [...]} with at most three checks')
    for check in plan['checks']:
        if not isinstance(check, dict) or set(check) != CHECK_FIELDS:
            raise ValueError('Invalid probe fields')
        op, cols = check['op'], check['columns']
        if op not in OPS:
            raise ValueError('Unsupported probe operation')
        low, high, join, search = OPS[op]
        if not isinstance(check['table'], str) or not 1 <= len(check['table']) <= NAME_LEN:
            raise ValueError('Invalid probe table')
        for columns in (cols, check['right_columns']):
            if not isinstance(columns, list) or len(columns) > high or any(
                    not isinstance(c, str) or not 1 <= len(c) <= NAME_LEN for c in columns):
                raise ValueError(f'{op} takes {low}..{high} columns')
            if len(set(columns)) != len(columns):
                raise ValueError('Probe columns must be distinct')
        if len(cols) < low or type(check['limit']) is not int or not 1 <= check['limit'] <= 5:
            raise ValueError('Invalid probe size')
        if join:
            if not isinstance(check['right_table'], str) or not 1 <= len(check['right_table']) <= NAME_LEN or len(check['right_columns']) != len(cols):
                raise ValueError('Join needs explicit right table and equally sized keys')
        elif check['right_table'] is not None or check['right_columns']:
            raise ValueError('Right table/columns only apply to joins')
        if not search and check['value'] is not None:
            raise ValueError('Search value only applies to find_values')
        if check['value'] is not None and (not isinstance(check['value'], str) or len(check['value']) > VALUE_LEN):
            raise ValueError('Invalid probe search')
        if tables is not None:
            for name, names in [(check['table'], cols)]+(
                    [(check['right_table'], check['right_columns'])] if op == 'join' else []):
                if name not in tables or any(c not in tables[name].columns for c in names):
                    raise ValueError('Unknown probe table/column')
    return plan


def execute_probes(tables, plan):
    validate_plan(plan, tables)
    observations = []
    for check in plan['checks']:
        df, cols, op = tables[check['table']], check['columns'], check['op']
        if op == 'key':
            data = key_stats(df, cols)
        elif op == 'join':
            data = join_stats(df, tables[check['right_table']], cols, check['right_columns'])
        elif op == 'describe':
            data = {'rows': len(df), 'columns': {c: {'dtype': str(df[c].dtype),
                    'nulls': int(df[c].isna().sum()), 'distinct_nonnull': int(df[c].nunique())} for c in cols}}
        elif op == 'date_bounds':
            dates = pd.to_datetime(df[cols[0]], errors='coerce')
            data = {'min': str(dates.min()), 'max': str(dates.max()), 'valid_rows': int(dates.notna().sum()),
                    'invalid_or_null_rows': int(dates.isna().sum()),
                    'warning': 'Observed range does not establish data completeness.'}
        else:
            values = df[cols[0]].dropna().astype(str)
            if check['value'] is not None:
                values = values.loc[values.str.casefold().str.contains(check['value'].casefold(), regex=False)]
            counts = values.value_counts().sort_index()
            data = {'matching_rows': len(values), 'distinct_values': len(counts),
                    'values': [{'value': v[:128], 'count': int(n), 'text_truncated': len(v) > 128}
                               for v, n in counts.head(check['limit']).items()],
                    'omitted_values': max(0, len(counts)-check['limit'])}
        observations.append({'request': check, 'evidence': data})
    report = {'observations': observations, 'scope': 'local read-only full-row checks, bounded output'}
    # Preserve explicit omission evidence rather than returning invalid/truncated JSON.
    while len(json.dumps(report, ensure_ascii=False, default=str)) > 6000 and report['observations']:
        report['observations'].pop()
        report['omitted_checks'] = len(plan['checks'])-len(report['observations'])
    return report

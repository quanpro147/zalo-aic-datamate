"""Measured structural evidence, not inferred business definitions or foreign keys."""
from itertools import combinations

import pandas as pd

from .cleaning import col_key


def key_stats(df, columns):
    columns = list(columns)
    if not columns or len(set(columns)) != len(columns):
        raise ValueError('Key needs distinct columns')
    values = df[columns]
    missing = values.isna().any(axis=1)
    complete = values.loc[~missing]
    distinct = len(complete.drop_duplicates())
    return {'columns': columns, 'rows': len(df), 'null_rows': int(missing.sum()),
            'distinct_nonnull': distinct, 'duplicate_nonnull_rows': len(complete)-distinct,
            'unique_nonnull': bool(len(df) and not missing.any() and distinct == len(df))}


def join_stats(left, right, left_on, right_on):
    """SQL-like NULL exclusion; report multiplicity without materializing the join."""
    if not left_on or len(left_on) != len(right_on):
        raise ValueError('Join needs equally sized nonempty keys')
    a = left[list(left_on)].dropna().copy()
    b = right[list(right_on)].dropna().copy()
    a.columns = b.columns = list(range(len(left_on)))
    # No fuzzy coercion: ID 1 and string '1' remain different keys.
    ac = a.value_counts(sort=False).rename('left_count')
    bc = b.value_counts(sort=False).rename('right_count')
    counts = ac.to_frame().join(bc, how='inner')
    matched_left = int(counts.left_count.sum())
    matched_right = int(counts.right_count.sum())
    lu, ru = bool(not ac.empty and ac.max() == 1), bool(not bc.empty and bc.max() == 1)
    return {'left_on': list(left_on), 'right_on': list(right_on),
            'left_rows': len(left), 'right_rows': len(right),
            'left_null_rows': len(left)-len(a), 'right_null_rows': len(right)-len(b),
            'matched_left_rows': matched_left, 'matched_right_rows': matched_right,
            'unmatched_left_nonnull_rows': len(a)-matched_left,
            'unmatched_right_nonnull_rows': len(b)-matched_right,
            'inner_rows': int((counts.left_count*counts.right_count).sum()),
            'cardinality': ('1' if lu else 'many')+':'+('1' if ru else 'many'),
            'empty_side': bool(a.empty or b.empty), 'comparison': 'exact values, nulls excluded'}


def structural_context(tables):
    """Bound discovery breadth, measure selected candidates on ALL input rows."""
    result = {'provenance': 'full-row measurements of bounded schema candidates',
              'warning': 'Uniqueness does not prove event meaning, completeness or a foreign key. '
                         'Grain below is a structural hypothesis; resolve meaning using runtime README/rulebook.',
              'limits': {'candidate_columns_per_table': 8, 'joins': 32}, 'tables': {}, 'joins': []}
    candidates = {}
    for name in sorted(tables):
        df = tables[name]
        # Restrict discovery to identifier-like names. Unknown names are available through probe.
        cols = sorted(c for c in df.columns if any(t in col_key(c).split()
                      for t in ('id', 'code', 'ma', 'key', 'lot', 'batch')) and not str(c).startswith('_'))
        chosen = cols[:8]
        singles = [key_stats(df, [c]) for c in chosen]
        keys = [x for x in singles if x['unique_nonnull']]
        pairs = []
        if not keys:
            pairs = [key_stats(df, pair) for pair in combinations(chosen, 2)]
            keys = [x for x in pairs if x['unique_nonnull']][:3]
        result['tables'][name] = {'rows': len(df), 'key_checks': singles,
                                  'candidate_keys': keys[:3],
                                  'grain_hypothesis': [x['columns'] for x in keys[:3]] or 'unresolved',
                                  'pair_checks': len(pairs), 'omitted_identifier_columns': len(cols)-len(chosen)}
        candidates[name] = chosen
    possible = 0
    for ln, rn in combinations(sorted(tables), 2):
        for lc in candidates[ln]:
            for rc in candidates[rn]:
                if col_key(lc) != col_key(rc):
                    continue
                possible += 1
                if len(result['joins']) < 32:
                    result['joins'].append({'left': ln, 'right': rn,
                        **join_stats(tables[ln], tables[rn], [lc], [rc])})
    result['omitted_join_candidates'] = max(0, possible-32)
    return result

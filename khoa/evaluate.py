"""Offline PA evaluator. Aliases are reference-only and never passed to inference."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
import json
import math
from pathlib import Path

from datamate.cleaning import norm_text
from datamate.sop import classify


def read_jsonl(path):
    rows = []
    with open(path, encoding='utf-8-sig') as f:
        for i, line in enumerate(f, 1):
            if not line.strip(): continue
            try: rows.append(json.loads(line))
            except ValueError as exc: raise ValueError(f'{path}:{i}: {exc}') from exc
    return rows


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def scalar_match(pred, gold, aliases=None, percent=False):
    if isinstance(gold, bool): return isinstance(pred, bool) and pred == gold
    if numeric(gold):
        if not numeric(pred): return False
        if percent:
            rounded = lambda x: Decimal(str(x)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
            return rounded(pred) == rounded(gold)
        return math.isclose(pred, gold, rel_tol=0, abs_tol=1e-7)
    if isinstance(gold, str):
        allowed = [gold] + (aliases if isinstance(aliases, list) else [])
        return isinstance(pred, str) and norm_text(pred) in [norm_text(x) for x in allowed if isinstance(x,str)]
    return pred is None and gold is None


def validate_prediction(row):
    typ = row.get('type')
    if typ not in {'number','percent','string','date','boolean','list','table','unanswerable','abstain'}: return False
    if 'reason' in row and not isinstance(row['reason'], str): return False
    if typ in {'unanswerable','abstain'}: return True
    value = row.get('answer')
    if typ in {'number','percent'}: return numeric(value)
    if typ == 'boolean': return isinstance(value, bool)
    if typ in {'string','date'}: return isinstance(value, str)
    if typ == 'list': return isinstance(value, list) and all(isinstance(x,str) or numeric(x) for x in value)
    return (isinstance(value, dict) and isinstance(value.get('columns'),list)
            and all(isinstance(x,str) for x in value['columns']) and isinstance(value.get('rows'),list)
            and all(isinstance(r,list) and len(r)==len(value['columns']) for r in value['rows']))


def matches(pred, gold):
    if not validate_prediction(pred) or pred['type'] != gold['type']: return False
    typ = gold['type']
    if typ == 'unanswerable': return True
    value, expected, aliases = pred.get('answer'), gold.get('answer'), gold.get('alias', [])
    if typ == 'date': return value == expected
    if typ == 'list':
        return len(value)==len(expected) and all(scalar_match(x,y,aliases[i] if i<len(aliases) else [])
                                                for i,(x,y) in enumerate(zip(value,expected)))
    if typ == 'table':
        if len(value['columns'])!=len(expected['columns']) or len(value['rows'])!=len(expected['rows']): return False
        pc, gc = list(map(norm_text,value['columns'])), list(map(norm_text,expected['columns']))
        order = [pc.index(c) for c in gc] if len(set(pc))==len(pc) and set(pc)==set(gc) else list(range(len(gc)))
        # Bipartite matching handles overlapping aliases without greedy misassignment.
        edges = []
        for i, row in enumerate(expected['rows']):
            edges.append([j for j, other in enumerate(value['rows']) if all(
                scalar_match(other[order[k]], cell, aliases[i] if k==0 and i<len(aliases) else [])
                for k,cell in enumerate(row))])
        assigned = {}
        def augment(i, seen):
            for j in edges[i]:
                if j in seen: continue
                seen.add(j)
                if j not in assigned or augment(assigned[j], seen): assigned[j]=i; return True
            return False
        return all(augment(i,set()) for i in range(len(edges)))
    return scalar_match(value, expected, aliases, percent=typ=='percent')


def evaluate(gold_rows, predictions, questions=None):
    by_id = {}
    for row in predictions:
        if row['id'] in by_id: raise ValueError('Duplicate prediction ID: '+row['id'])
        by_id[row['id']] = row
    questions = {q['id']:q for q in (questions or [])}
    groups = defaultdict(Counter)
    details = []
    for gold in gold_rows:
        pred = by_id.get(gold['id'], {'type':'abstain'})
        outcome = 'abstain' if pred.get('type')=='abstain' else 'correct' if matches(pred,gold) else 'wrong'
        for key in ['all', 'type:'+gold['type'], 'category:'+classify(questions.get(gold['id'],{}).get('question',''))['category']]:
            groups[key][outcome] += 1
        details.append({'id':gold['id'],'outcome':outcome})
    report = {}
    for key, counts in sorted(groups.items()):
        n = sum(counts.values())
        report[key] = {**counts, 'n':n, 'PA':(counts['correct']-counts['wrong'])/n if n else 0}
    return {'metrics':report, 'details':details}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--answers',required=True); parser.add_argument('--predictions',required=True)
    parser.add_argument('--questions'); parser.add_argument('--report')
    args = parser.parse_args()
    result = evaluate(read_jsonl(args.answers),read_jsonl(args.predictions),read_jsonl(args.questions) if args.questions else None)
    print(json.dumps(result['metrics'], ensure_ascii=False,indent=2))
    if args.report: Path(args.report).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__': main()

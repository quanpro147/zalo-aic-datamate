"""Paired validation comparison on frozen IDs, only after GPU inference ends."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import evaluate, matches, read_jsonl
from analyze_pilot_run import score_phase, logs_by_id


def paired_report(questions, gold, baseline, current):
    ids = [q['id'] for q in questions]
    if len(ids) != len(set(ids)) or any(set(ids) - set(x) for x in (gold, baseline, current)):
        raise ValueError('Missing or duplicate paired IDs')
    transitions = Counter()
    details, business_deltas = [], {}
    def outcome(pred, target):
        return 'abstain' if pred['type'] == 'abstain' else 'correct' if matches(pred, target) else 'wrong'
    points = {'correct': 1, 'wrong': -1, 'abstain': 0}
    for q in questions:
        qid = q['id']
        old, new = outcome(baseline[qid], gold[qid]), outcome(current[qid], gold[qid])
        delta = points[new]-points[old]
        transitions[old+'->'+new] += 1
        business_deltas.setdefault(q['business_id'], []).append(delta)
        if old != new or baseline[qid] != current[qid]:
            details.append({'id': qid, 'business_id': q['business_id'], 'baseline': old,
                            'adapter': new, 'delta_points': delta,
                            'baseline_prediction': baseline[qid], 'adapter_prediction': current[qid]})
    rng = random.Random(20261108)
    businesses = sorted(business_deltas)
    draws = []
    for _ in range(4000):
        values = [v for b in rng.choices(businesses, k=len(businesses)) for v in business_deltas[b]]
        draws.append(sum(values)/len(values))
    draws.sort()
    return {'n': len(ids), 'transitions': dict(transitions), 'changed': details,
            'delta_PA': sum(sum(v) for v in business_deltas.values())/len(ids),
            'business_cluster_bootstrap_95_percentile': [draws[100], draws[3899]],
            'businesses': len(businesses),
            'uncertainty_note': 'Only six validation businesses; bootstrap is descriptive, not proof of generalization.'}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', required=True, type=Path)
    p.add_argument('--package', required=True, type=Path)
    p.add_argument('--reference_predictions', type=Path,
                   help='Optional full631 reference (for example adapter-v1)')
    a = p.parse_args()
    if json.loads((a.run_dir/'eval_workflow_status.json').read_text())['status'] != 'completed':
        raise ValueError('Inference not completed; do not score a partial run')
    questions = read_jsonl(a.package/'validation_full/questions.jsonl')
    gold_rows = read_jsonl(a.package/'validation_full/answers.jsonl')
    current_rows = read_jsonl(a.run_dir/'validation/submission.jsonl')
    baseline_rows = read_jsonl(a.package/'baseline_predictions.jsonl')
    gold, baseline, current = ({r['id']: r for r in rows} for rows in (gold_rows, baseline_rows, current_rows))
    expected = {q['id'] for q in questions}
    if any(len(rows) != 631 or len({r['id'] for r in rows}) != 631 or {r['id'] for r in rows} != expected
           for rows in (gold_rows, baseline_rows, current_rows)):
        raise ValueError('Full631 IDs differ')
    groups = json.loads((a.package/'fixed_groups.json').read_text(encoding='utf-8'))
    reference=None
    if a.reference_predictions:
        reference_rows=read_jsonl(a.reference_predictions)
        if len(reference_rows)!=631 or {r['id'] for r in reference_rows}!=expected:
            raise ValueError('Reference IDs differ from full631')
        reference={r['id']:r for r in reference_rows}
    report = {'scope': 'Merged adapter at all stages; compare snapshot/source hashes and inference policy before attributing differences', 'groups': {}}
    logs = logs_by_id(a.run_dir/'validation')
    for index, (name, ids) in enumerate(groups.items(), 1):
        subset = [q for q in questions if q['id'] in set(ids)]
        report['groups'][name] = {
            'baseline': evaluate([gold[q['id']] for q in subset], [baseline[q['id']] for q in subset], subset)['metrics']['all'],
            'adapter': evaluate([gold[q['id']] for q in subset], [current[q['id']] for q in subset], subset)['metrics']['all'],
            'paired': paired_report(subset, gold, baseline, current)}
        if reference is not None:
            report['groups'][name]['reference'] = evaluate([gold[q['id']] for q in subset],
                [reference[q['id']] for q in subset],subset)['metrics']['all']
            report['groups'][name]['reference_paired'] = paired_report(subset,gold,reference,current)
        print(f'[{index}/{len(groups)}] paired analysis {name}', flush=True)
    phase = score_phase('full631', a.run_dir/'validation', a.package/'validation_full')
    report['current_routes_and_candidates'] = phase
    # Fixed baseline code-bearing IDs remain fixed even if the adapter changes routing.
    code_ids = set(groups['baseline_code139'])
    report['fixed_code139_candidate_oracle'] = {
        'questions': len(code_ids),
        'with_any_correct_candidate': sum(any(matches(p['answer'], gold[qid])
            for p in (logs[qid].get('code_vote') or {}).get('programs', []) if p.get('answer')) for qid in code_ids)}
    report['smoke'] = score_phase('smoke20', a.run_dir/'smoke', a.package/'smoke20')
    output = a.run_dir/'analysis'
    output.mkdir(exist_ok=True)
    (output/'lora_eval_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, values in report['groups'].items():
        print(name, json.dumps({k: values[k] for k in ('baseline', 'adapter')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

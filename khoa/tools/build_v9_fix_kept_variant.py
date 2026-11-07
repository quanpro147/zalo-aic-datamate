"""Build one label-free diagnostic submission from a frozen public run.

Only pure-code answers retained under a final `fix` review are changed to abstain.
This is a retrospective policy ablation, not a replay of a different generator.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_submission import canonical_prediction


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines()
            if line.strip()]


def build(run_dir, base_path, questions_path, out_dir):
    rows = read_rows(base_path)
    run_rows = read_rows(run_dir / 'submission.jsonl')
    if rows != run_rows:
        raise ValueError('Base differs from the frozen run submission')
    manifest = json.loads((run_dir / 'submission_manifest.json').read_text(encoding='utf-8'))
    if digest(base_path) != manifest['submission_sha256']:
        raise ValueError('Base hash differs from the run manifest')
    if digest(questions_path) != manifest['questions_sha256']:
        raise ValueError('Question hash differs from the run manifest')
    question_ids = [q['id'] for q in read_rows(questions_path)]
    if len(question_ids) != 1000 or len(set(question_ids)) != 1000:
        raise ValueError('Expected 1000 unique questions')
    if [row['id'] for row in rows] != question_ids:
        raise ValueError('Base ID order differs from questions')

    output, changed, mechanisms = [], [], Counter()
    paths, plan_failures, resolutions = Counter(), Counter(), Counter()
    log_hashes = {}
    for raw in rows:
        row = canonical_prediction(raw)
        log_path = run_dir / 'logs' / (row['id'] + '.json')
        log = json.loads(log_path.read_text(encoding='utf-8'))
        log_hashes[row['id']] = digest(log_path)
        if canonical_prediction(log['final']) != row:
            raise ValueError('Log final differs from base: ' + row['id'])
        paths[log.get('path', 'missing')] += 1
        record = log.get('fast_disagree')
        if record:
            resolutions[record.get('resolution', 'missing')] += 1
        plan = log.get('compute_plan')
        if plan:
            reason = str(plan.get('reason') or plan.get('error') or '')
            category = ('validated' if plan.get('status') == 'validated' else
                        'truncated' if 'truncated' in reason else
                        'context_overflow' if 'maximum context' in reason else
                        'timeout' if 'Timeout' in reason else 'validation_error')
            plan_failures[category] += 1
        candidates = log.get('code_candidates') or []
        candidate = candidates[0] if candidates else {}
        review = candidate.get('review') or {}
        selected = (row['type'] != 'abstain' and log.get('path') == 'code'
                    and review.get('verdict') == 'fix' and bool(review.get('kept_after')))
        if selected:
            if len(candidates) != 1:
                raise ValueError('Ambiguous accepted candidates: ' + row['id'])
            answer = candidate.get('execution', {}).get('answer')
            if not answer or canonical_prediction({'id': row['id'], **answer}) != row:
                raise ValueError('Selected candidate differs from base: ' + row['id'])
            attempt = candidate.get('attempt')
            if attempt not in (1, 2):
                raise ValueError('Unexpected kept attempt')
            mechanism = ('first_answer_retained_after_failed_repair' if attempt == 1 else
                         'second_attempt_answer_retained_despite_fix')
            mechanisms[mechanism] += 1
            changed.append({'id': row['id'], 'original': row, 'path': 'code',
                            'attempt': attempt, 'mechanism': mechanism,
                            'review': review})
            row = {'id': row['id'], 'type': 'abstain'}
        output.append(canonical_prediction(row))

    # Freeze this specific diagnostic group; don't silently create another experiment.
    if len(changed) != 132 or sorted(mechanisms.values()) != [48, 84]:
        raise ValueError('Unexpected cohort; inspect run before changing the experiment')
    if out_dir.exists():
        raise FileExistsError('Refusing to overwrite diagnostic artifacts: ' + str(out_dir))
    out_dir.mkdir(parents=True)
    target = out_dir / 'submission_no_fix_kept.jsonl'
    target.write_bytes(b''.join((json.dumps(row, ensure_ascii=False, allow_nan=False,
                                          separators=(',', ':')) + '\n').encode('utf-8')
                               for row in output))
    types = dict(sorted(Counter(row['type'] for row in output).items()))
    receipt = {
        'purpose': 'Retrospective policy ablation: abstain on pure-code final fix-kept answers',
        'run_dir': str(run_dir.resolve()), 'base_file': str(base_path.resolve()),
        'base_sha256': digest(base_path), 'base_portal_pa_user_reported': 0.262,
        'questions_sha256': digest(questions_path),
        'submission_file': target.name, 'submission_sha256': digest(target),
        'questions': 1000, 'predictions': len(output), 'missing': 0, 'extra': 0,
        'changed': len(changed), 'original_abstain': 230,
        'variant_abstain': types.get('abstain', 0), 'types': types,
        'cohort_rule': "base.type != abstain AND log.path == code AND accepted.review.verdict == fix AND accepted.review.kept_after is nonempty",
        'cohort_mechanisms': dict(mechanisms),
        'changed_ids': [entry['id'] for entry in changed],
        'changed_records': changed,
        'run_paths': dict(paths), 'run_compute_plans': dict(plan_failures),
        'run_m1_resolutions': dict(resolutions),
        'log_sha256': log_hashes,
        'gold_read': False, 'model_calls': 0, 'portal_submitted': False,
        'score_interpretation': {
            'assumption': 'Portal scores all 1000 questions using PA=(correct-wrong)/1000',
            'delta': 'P_variant - 0.262 = (wrong_removed - correct_removed)/1000',
            'correct_removed': '(132 - 1000*(P_variant-0.262))/2',
            'wrong_removed': '(132 + 1000*(P_variant-0.262))/2',
            'possible_pa_min': 0.130, 'possible_pa_max': 0.394,
            'limitation': 'Measures this final-answer cohort, not the causal effect of a new online repair policy; no per-question labels are inferred.'
        }
    }
    (out_dir / 'diagnostic_manifest.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: receipt[key] for key in (
        'submission_file', 'submission_sha256', 'questions', 'changed',
        'variant_abstain', 'cohort_mechanisms', 'run_compute_plans')},
        ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run_dir', type=Path, default=Path('khoa/results/public1000_g4_20261105_103654_087587'))
    parser.add_argument('--base', type=Path, default=Path('submit_public_v9/submission.jsonl'))
    parser.add_argument('--questions', type=Path, default=Path('data_raw/public_test/questions.jsonl'))
    parser.add_argument('--out_dir', type=Path, default=Path('submit_public_v9/diagnostic_no_fix_kept'))
    args = parser.parse_args()
    build(args.run_dir, args.base, args.questions, args.out_dir)

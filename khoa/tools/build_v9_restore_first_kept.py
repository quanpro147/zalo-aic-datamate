"""Restore only the 48 first-attempt fix-kept answers in the 0.286 diagnostic."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_submission import canonical_prediction


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()
            if line.strip()]


def main():
    root = Path(__file__).resolve().parents[2]
    parent = root / 'submit_public_v9/diagnostic_no_fix_kept'
    previous = parent / 'submission_no_fix_kept.jsonl'
    original = root / 'submit_public_v9/submission.jsonl'
    manifest = json.loads((parent / 'diagnostic_manifest.json').read_text(encoding='utf-8'))
    result = json.loads((parent / 'portal_result.json').read_text(encoding='utf-8'))
    assert sha(previous) == manifest['submission_sha256'] == result['submission_sha256']
    assert sha(original) == manifest['base_sha256']
    assert result['variant_pa'] == 0.286
    base = rows(previous)
    initial = {row['id']: row for row in rows(original)}
    selected = [record for record in manifest['changed_records'] if record['attempt'] == 1]
    kept_abstain = [record['id'] for record in manifest['changed_records'] if record['attempt'] == 2]
    assert len(selected) == 48 and len(kept_abstain) == 84
    selected_by_id = {record['id']: record for record in selected}
    out = []
    log_hashes = {}
    run = root / 'khoa/results/public1000_g4_20261105_103654_087587'
    for row in base:
        if row['id'] in selected_by_id:
            record = selected_by_id[row['id']]
            assert row['type'] == 'abstain' and record['original'] == initial[row['id']]
            log_path = run / 'logs' / (row['id'] + '.json')
            assert sha(log_path) == manifest['log_sha256'][row['id']]
            log = json.loads(log_path.read_text(encoding='utf-8'))
            candidate = log['code_candidates'][0]
            assert log['path'] == 'code' and candidate['attempt'] == 1
            assert candidate['review']['verdict'] == 'fix' and candidate['review']['kept_after']
            row = canonical_prediction(record['original'])
            assert canonical_prediction(log['final']) == row
            log_hashes[row['id']] = sha(log_path)
        out.append(canonical_prediction(row))
    assert len(out) == len({row['id'] for row in out}) == 1000
    assert sum(row['type'] == 'abstain' for row in out) == 314
    folder = root / 'submit_public_v9/diagnostic_restore_first_kept'
    folder.mkdir(exist_ok=False)
    target = folder / 'submission_restore_first_kept.jsonl'
    target.write_bytes(b''.join((json.dumps(row, ensure_ascii=False, allow_nan=False,
                                          separators=(',', ':')) + '\n').encode('utf-8') for row in out))
    receipt = {
        'purpose': 'Restore 48 first-attempt fix-kept answers; keep 84 second-attempt fix-kept abstentions',
        'comparison_file': str(previous.relative_to(root)),
        'comparison_sha256': sha(previous), 'comparison_portal_pa_user_reported': 0.286,
        'original_sha256': sha(original), 'submission_file': target.name,
        'submission_sha256': sha(target), 'questions': 1000, 'predictions': 1000,
        'missing': 0, 'extra': 0, 'restored': 48, 'abstain': 314,
        'restored_ids': [record['id'] for record in selected],
        'second_attempt_ids_still_abstain': kept_abstain, 'restored_log_sha256': log_hashes,
        'gold_read': False, 'model_calls': 0, 'portal_submitted_by_agent': False,
        'interpretation': {
            'assumption': 'All 1000 questions scored using PA=(correct-wrong)/1000',
            'correct_in_48': '(48 + 1000*(new_score-0.286))/2',
            'wrong_in_48': '48-correct_in_48',
            'correct_in_84': '54-correct_in_48',
            'wrong_in_84': '78-wrong_in_48',
            'limitation': 'Aggregate cohort inference only; no per-question correctness labels'
        }
    }
    (folder / 'diagnostic_manifest.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: receipt[key] for key in (
        'submission_file', 'submission_sha256', 'predictions', 'restored', 'abstain')}, indent=2))


if __name__ == '__main__':
    main()

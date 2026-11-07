"""Diagnostic: test whether v9's stricter intent selector cost points by moving questions off the fast path.

Base: v9 no-fix-kept submission (portal 0.286). Group: questions on the fast path in the 04/11 run
(path == 'fast') that v9 routed to pure code (path == 'code'). Group membership comes from the two
runs' logs only (no gold, no question content). Each group row is replaced by the 04/11 run's
submitted row (that run's base scored 0.286; fast rows are unaffected by its zero_guard variant).

Reading: delta_PA * 1000 = net(old fast answers on group) - net(current base rows on group).

Run from repo root: python khoa/tools/build_v9_restore_old_fast.py
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'khoa'))
from evaluate import read_jsonl, validate_prediction  # noqa: E402

OLD_RUN = ROOT / 'khoa/results/public1000_20261104_043027_524594'
NEW_RUN = ROOT / 'khoa/results/public1000_g4_20261105_103654_087587'
BASE = ROOT / 'submit_public_v9/diagnostic_no_fix_kept/submission_no_fix_kept.jsonl'
OLD_SUB = OLD_RUN / 'submission.jsonl'
OUT_DIR = ROOT / 'submit_public_v9/diagnostic_restore_old_fast'
EXPECTED = {BASE: '3f73643367dedd882f6684473c48d1e7007da329e18c89caf3a0ab67fb9016f7',
            OLD_SUB: 'a3476a8d7958b9dcfa343be3430351f441faf80073edf6ba22b595f46ac72119'}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def logs(run: Path) -> dict:
    out = {}
    for path in (run / 'logs').glob('*.json'):
        log = json.loads(path.read_text(encoding='utf-8'))
        out[log['id']] = log
    return out


def canon(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False)


def main():
    for path, digest in EXPECTED.items():
        if sha(path) != digest:
            raise SystemExit(f'checksum mismatch: {path}')
    if OUT_DIR.exists():
        raise SystemExit(f'{OUT_DIR} exists; refusing to overwrite')
    base, old = read_jsonl(BASE), {r['id']: r for r in read_jsonl(OLD_SUB)}
    old_logs, new_logs = logs(OLD_RUN), logs(NEW_RUN)
    assert len(base) == 1000 and set(old) == {r['id'] for r in base} == set(old_logs) == set(new_logs)
    group = [r['id'] for r in base if old_logs[r['id']]['path'] == 'fast' and new_logs[r['id']]['path'] == 'code']
    group_set = set(group)
    out, changes = [], Counter()
    for row in base:
        if row['id'] in group_set:
            new = old[row['id']]
            assert new['type'] != 'abstain', new
            kind = ('abstain->answer' if row['type'] == 'abstain'
                    else 'same' if canon(row) == canon(new) else 'answer->other_answer')
            changes[kind] += 1
            row = new
        assert validate_prediction(row), row
        out.append(row)
    text = ''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in out)
    OUT_DIR.mkdir(parents=True)
    sub = OUT_DIR / 'submission_restore_old_fast.jsonl'
    sub.write_text(text, encoding='utf-8')
    manifest = {
        'rule': "rows with old_run path=='fast' and v9 path=='code' -> old run submitted row",
        'base': {'file': str(BASE.relative_to(ROOT)), 'sha256': EXPECTED[BASE], 'portal_pa': 0.286},
        'old_submission': {'file': str(OLD_SUB.relative_to(ROOT)), 'sha256': EXPECTED[OLD_SUB], 'portal_pa': 0.286},
        'group_size': len(group), 'changes': dict(changes), 'group_ids': group,
        'output': {'file': str(sub.relative_to(ROOT)), 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                   'abstain': sum(r['type'] == 'abstain' for r in out)},
        'reading': 'delta_PA*1000 = net(old fast answers on group) - net(base rows on group); '
                   'abstain->answer rows add (correct-wrong) of old answers; answer->other rows swap two answers',
    }
    (OUT_DIR / 'diagnostic_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'group_ids'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

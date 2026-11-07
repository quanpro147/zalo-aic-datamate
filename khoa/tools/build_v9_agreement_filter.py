"""Diagnostic: is agreement between two independent code generations a better release signal than the 4B?

Base: v9 no-fix-kept submission (portal 0.286). Group: v9 pure-code (path == 'code') released answers
whose answer does NOT match the 04/11 run's submitted answer for the same question (either a different
answer or the old run abstained). Those rows -> abstain. Membership uses only the two runs' outputs
(no gold, no question content); agreement uses datamate.agent.same_answer.

Reading: delta_PA * 1000 = wrong - correct among the abstained rows. Positive => non-agreeing code
answers are below 50% precision, i.e. agreement filters errors (supports sample-and-vote code path).

Run from repo root: python khoa/tools/build_v9_agreement_filter.py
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
from datamate.agent import same_answer  # noqa: E402

NEW_RUN = ROOT / 'khoa/results/public1000_g4_20261105_103654_087587'
BASE = ROOT / 'submit_public_v9/diagnostic_no_fix_kept/submission_no_fix_kept.jsonl'
OLD_SUB = ROOT / 'khoa/results/public1000_20261104_043027_524594/submission.jsonl'
OUT_DIR = ROOT / 'submit_public_v9/diagnostic_agreement_filter'
EXPECTED = {BASE: '3f73643367dedd882f6684473c48d1e7007da329e18c89caf3a0ab67fb9016f7',
            OLD_SUB: 'a3476a8d7958b9dcfa343be3430351f441faf80073edf6ba22b595f46ac72119'}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def agree(a: dict, b: dict) -> bool:
    if a['type'] == 'abstain' or b['type'] == 'abstain':
        return False
    try:
        return bool(same_answer(a, b))
    except Exception:
        return a == b


def main():
    for path, digest in EXPECTED.items():
        if sha(path) != digest:
            raise SystemExit(f'checksum mismatch: {path}')
    if OUT_DIR.exists():
        raise SystemExit(f'{OUT_DIR} exists; refusing to overwrite')
    base, old = read_jsonl(BASE), {r['id']: r for r in read_jsonl(OLD_SUB)}
    paths = {}
    for path in (NEW_RUN / 'logs').glob('*.json'):
        log = json.loads(path.read_text(encoding='utf-8'))
        paths[log['id']] = log['path']
    assert len(base) == 1000 and set(old) == set(paths) == {r['id'] for r in base}
    out, group, kinds = [], [], Counter()
    for row in base:
        if row['type'] != 'abstain' and paths[row['id']] == 'code':
            if agree(row, old[row['id']]):
                kinds['kept_agree'] += 1
            else:
                kinds['abstain_old_abstained' if old[row['id']]['type'] == 'abstain' else 'abstain_disagree'] += 1
                group.append(row['id'])
                row = {'id': row['id'], 'type': 'abstain'}
        assert validate_prediction(row), row
        out.append(row)
    text = ''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in out)
    OUT_DIR.mkdir(parents=True)
    sub = OUT_DIR / 'submission_agreement_filter.jsonl'
    sub.write_text(text, encoding='utf-8')
    manifest = {
        'rule': "v9 pure-code released answer not equal (same_answer) to 04/11 run answer -> abstain",
        'base': {'file': str(BASE.relative_to(ROOT)), 'sha256': EXPECTED[BASE], 'portal_pa': 0.286},
        'reference': {'file': str(OLD_SUB.relative_to(ROOT)), 'sha256': EXPECTED[OLD_SUB]},
        'counts': dict(kinds), 'abstained_ids': group,
        'output': {'file': str(sub.relative_to(ROOT)), 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                   'abstain': sum(r['type'] == 'abstain' for r in out)},
        'reading': 'delta_PA*1000 = wrong - correct among abstained rows',
    }
    (OUT_DIR / 'diagnostic_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'abstained_ids'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

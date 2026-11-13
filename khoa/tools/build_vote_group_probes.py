"""Group-level public probes on code-derived answers of one run (no gold).

Each probe = the run's submission with ONE disjoint group of code-path answers turned into abstain.
(PA_probe - PA_base) * 1000 = -(correct - wrong) of that group.
Groups use only runtime properties (vote count, whether the fast engine had audited sales views),
so a resulting policy carries over to private.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from prepare_submission import prepare  # noqa: E402


def group(log):
    if log.get('path') != 'code':
        return None
    clusters = (log.get('code_vote') or {}).get('clusters') or []
    if not clusters:
        return None
    votes = max(c['votes'] for c in clusters)
    view = 'noview' if str(log.get('fast_fallback')).startswith('No audited sales views') else 'view'
    return f'code_v{min(votes, 3)}_{view}'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', type=Path, required=True)
    p.add_argument('--base_pa', type=float, required=True)
    p.add_argument('--questions', type=Path, default=ROOT.parent/'data_raw/public_test/questions.jsonl')
    p.add_argument('--out_dir', type=Path, required=True)
    a = p.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=False)
    base = [json.loads(l) for l in (a.run_dir/'submission.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
    members = collections.defaultdict(list)
    for row in base:
        if row['type'] == 'abstain':
            continue
        g = group(json.loads((a.run_dir/'logs'/f"{row['id']}.json").read_text(encoding='utf-8')))
        if g:
            members[g].append(row['id'])
    summary = {}
    for g, ids in sorted(members.items()):
        drop = set(ids)
        rows = [{'id': r['id'], 'type': 'abstain', 'reason': f'probe {g}'} if r['id'] in drop else r for r in base]
        d = a.out_dir/f'probe_abstain_{g}'; d.mkdir()
        w = d/'working.jsonl'; w.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows), encoding='utf-8')
        prepare(a.questions, w, d/'submission.jsonl', len(base)); w.unlink()
        (d/'ids.json').write_text(json.dumps(sorted(drop)), encoding='utf-8')
        summary[g] = {'abstained': len(drop), 'submission': str(d/'submission.jsonl'),
                      'sha256': hashlib.sha256((d/'submission.jsonl').read_bytes()).hexdigest(),
                      'reading': f'correct-wrong of group = ({a.base_pa} - PA_probe)*1000'}
    manifest = {'version': 'vote-group-probes-v1', 'source_run': a.run_dir.name, 'base_pa': a.base_pa,
                'groups': summary, 'gold_read': False}
    (a.out_dir/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({g: s['abstained'] for g, s in summary.items()}, indent=2))


if __name__ == '__main__':
    main()

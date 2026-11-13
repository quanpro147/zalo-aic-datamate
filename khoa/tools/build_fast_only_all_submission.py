"""Public ablation: answer every question the fast/extended-fast engine could compute, no code answers.

From an existing run's logs (no rerun, no gold):
- path fast / extended_fast: keep the final answer.
- path fast+code: use the fast intent answer that the fast engine computed (fast_disagree.candidates),
  ignoring the code vote. Two different intent answers: prefer a non-zero answer, then the LLM intent.
- anything else (fast engine produced no answer): abstain.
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
from datamate.agent import zero_like  # noqa: E402
from prepare_submission import prepare  # noqa: E402


def choose(candidates):
    order = [k for k in ('llm', 'rules') if k in candidates] + [k for k in candidates if k not in ('llm', 'rules')]
    nonzero = [k for k in order if not zero_like(candidates[k])]
    key = (nonzero or order)[0]
    return key, candidates[key]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', type=Path, default=ROOT/'results/public1000_lora_cont102_c0102_20261110_132406_452761')
    p.add_argument('--questions', type=Path, default=ROOT.parent/'data_raw/public_test/questions.jsonl')
    p.add_argument('--out_dir', type=Path, default=ROOT.parent/'submit_public_fast_only_all_v1')
    a = p.parse_args()
    a.out_dir.mkdir(parents=True, exist_ok=False)
    ids = [json.loads(l)['id'] for l in a.questions.read_text(encoding='utf-8-sig').splitlines() if l.strip()]
    base = {json.loads(l)['id']: json.loads(l) for l in (a.run_dir/'submission.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()}
    rows, stats, changed = [], collections.Counter(), collections.Counter()
    for qid in ids:
        log = json.loads((a.run_dir/'logs'/f'{qid}.json').read_text(encoding='utf-8'))
        path = log.get('path')
        if path in ('fast', 'extended_fast'):
            row = {'id': qid, **{k: v for k, v in log['final'].items() if k != 'id'}}
            stats[path] += 1
        else:
            cands = (log.get('fast_disagree') or {}).get('candidates') or {}
            if cands:
                key, ans = choose(cands)
                row = {'id': qid, **ans}
                stats[f'{path}:fast_{key}' + ('_of2' if len(cands) > 1 else '')] += 1
            else:
                row = {'id': qid, 'type': 'abstain', 'reason': 'fast engine produced no answer'}
                stats[f'{path}:abstain'] += 1
        b = base.get(qid, {})
        same = {k: v for k, v in b.items() if k != 'reason'} == {k: v for k, v in row.items() if k != 'reason'}
        changed['same_as_0.609' if same else ('new_answer_vs_0.609_abstain' if b.get('type') == 'abstain' else
                ('abstain_vs_0.609_answer' if row['type'] == 'abstain' else 'different_answer_vs_0.609'))] += 1
        rows.append(row)
    working = a.out_dir/'working.jsonl'
    working.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows), encoding='utf-8')
    receipt = prepare(a.questions, working, a.out_dir/'submission.jsonl', len(ids))
    working.unlink()
    manifest = {'version': 'fast-only-all-v1', 'source_run': a.run_dir.name,
                'policy': __doc__.strip(), 'routes': dict(stats), 'vs_0609': dict(changed),
                'answered': sum(r['type'] != 'abstain' for r in rows), 'abstain': sum(r['type'] == 'abstain' for r in rows),
                'submission_sha256': hashlib.sha256((a.out_dir/'submission.jsonl').read_bytes()).hexdigest(),
                'types': receipt['types'], 'gold_read': False}
    (a.out_dir/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'policy'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

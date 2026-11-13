"""Break down abstains of a run from its per-question logs (no gold).

For each abstained question: why the vote did not release, how many code slots executed with an
answer, the top-cluster vote count, whether an intent/fast candidate existed, and (optionally)
whether a reference submission (e.g. base PA0.560) answered it and matches some cluster.

Usage: python tools/analyze_abstain.py --run_dir RUN [--submission FILE] [--reference BASE_SUBMISSION]
"""
from __future__ import annotations
import argparse
import collections
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.agent import same_answer  # noqa: E402


def read_jsonl(path):
    return {r['id']: r for r in (json.loads(x) for x in Path(path).read_text(encoding='utf-8').splitlines() if x.strip())}


def is_abstain(row):
    return row is None or row.get('type') == 'abstain'


def analyze(run_dir, submission=None, reference=None):
    logs = {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in (run_dir/'logs').glob('*.json')}
    sub = read_jsonl(submission) if submission else {qid: log.get('final') for qid, log in logs.items()}
    ref = read_jsonl(reference) if reference else {}
    rows = []
    for qid, final in sub.items():
        if not is_abstain(final):
            continue
        log = logs.get(qid)
        if log is None:
            rows.append({'id': qid, 'category': 'no_log'}); continue
        cv = log.get('code_vote') or {}
        programs = cv.get('programs') or []
        clusters = cv.get('clusters') or []
        executed = sum(1 for p in programs if p.get('answer'))
        errors = collections.Counter(p.get('error_kind') or 'none' for p in programs if not p.get('answer'))
        resolution = (log.get('fast_disagree') or {}).get('resolution')
        if not cv:
            category = 'no_code_vote'
        elif cv.get('decision') == 'release' and resolution == 'winning_cluster_matches_no_intent':
            category = 'vote_ok_but_mismatch_intent'
        elif cv.get('decision') == 'release':
            category = 'vote_ok_other'
        else:
            category = cv.get('reason') or 'unknown'
        candidates = (log.get('fast_disagree') or {}).get('candidates') or {}
        base = ref.get(qid)
        rows.append({
            'id': qid, 'business': (log.get('question') or {}).get('business_id'), 'path': log.get('path'),
            'category': category, 'executed_slots': executed, 'slots': len(programs),
            'clusters': len(clusters), 'top_votes': clusters[0]['votes'] if clusters else 0,
            'slot_errors': dict(errors), 'intent_candidates': len(candidates),
            'reference_answered': bool(base) and not is_abstain(base),
            'reference_in_clusters': bool(base) and not is_abstain(base)
                and any(same_answer(c['answer'], base) for c in clusters),
            'reference_matches_intent': bool(base) and not is_abstain(base)
                and any(same_answer(c, base) for c in candidates.values()),
            'seconds': log.get('seconds'),
        })
    return rows


def summarize(rows):
    def count(key):
        return dict(collections.Counter(r.get(key) for r in rows).most_common())
    has_result = [r for r in rows if r.get('executed_slots', 0) >= 1]
    out = {
        'abstain': len(rows),
        'by_category': count('category'),
        'with_at_least_one_executed_answer': len(has_result),
        'without_any_executed_answer': len(rows) - len(has_result),
        'executed_slots_hist': count('executed_slots'),
        'clusters_hist': count('clusters'),
        'top_votes_hist': count('top_votes'),
        'slot_errors_total': dict(sum((collections.Counter(r.get('slot_errors') or {}) for r in rows), collections.Counter())),
        'by_business': count('business'),
    }
    if any('reference_answered' in r for r in rows):
        out['reference_answered'] = sum(bool(r.get('reference_answered')) for r in rows)
        out['reference_answer_in_some_cluster'] = sum(bool(r.get('reference_in_clusters')) for r in rows)
        out['reference_answer_matches_intent'] = sum(bool(r.get('reference_matches_intent')) for r in rows)
    cross = collections.Counter((r['category'], r.get('executed_slots', 0), r.get('clusters', 0)) for r in rows)
    out['category_x_executed_x_clusters'] = {f'{c} | exec={e} | clusters={k}': n for (c, e, k), n in cross.most_common()}
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', required=True, type=Path)
    p.add_argument('--submission', type=Path, help='Default: final answers in logs')
    p.add_argument('--reference', type=Path, help='Another submission to compare against (e.g. base PA0.560)')
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    rows = analyze(a.run_dir, a.submission, a.reference)
    summary = summarize(rows)
    text = json.dumps({'summary': summary, 'rows': rows}, ensure_ascii=False, indent=2)
    if a.out:
        a.out.write_text(text, encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

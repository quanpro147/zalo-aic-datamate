"""Offline M0 comparison of several runs on the same split (reads gold only after inference).

Usage: python khoa/tools/compare_m0.py --split_dir khoa/samples100_v2 --out DIR name=RUN_DIR [name=RUN_DIR ...]
The first run is the paired baseline. Writes DIR/m0_comparison.json and DIR/m0_comparison.md.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import evaluate, matches, read_jsonl  # noqa: E402


def load_logs(run_dir: Path) -> dict:
    logs = {}
    for path in (run_dir / 'logs').glob('*.json'):
        log = json.loads(path.read_text(encoding='utf-8'))
        qid = (log.get('question') or {}).get('id') or path.stem
        logs[qid] = log
    return logs


def first_answer(log: dict):
    """Answer of the first successfully executed code candidate (attempt A or the first that ran)."""
    for event in log.get('events', []):
        if event.get('stage') == 'execute' and event.get('answer') and not event.get('error'):
            return event['answer'], event.get('attempt')
    return None, None


def percentile(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 3) if values else None


def summarize(run_dir: Path, gold: dict, questions: list) -> dict:
    predictions = read_jsonl(run_dir / 'submission.jsonl')
    report = evaluate(list(gold.values()), predictions, questions)
    outcome = {d['id']: d['outcome'] for d in report['details']}
    logs = load_logs(run_dir)
    paths, verify, fallback, raw_a, final_attempt = Counter(), Counter(), Counter(), Counter(), Counter()
    seconds = []
    for qid, row in gold.items():
        log = logs.get(qid, {})
        path = log.get('path', 'missing_log')
        paths[(path, outcome[qid])] += 1
        if isinstance(log.get('seconds'),(int,float)):
            seconds.append(log['seconds'])
        for event in log.get('events', []):
            if event.get('stage') == 'verify':
                verify['calls'] += 1
                if event.get('llm_info', {}) and event['llm_info'].get('finish_reason') == 'length':
                    verify['truncated'] += 1
            elif event.get('stage') == 'verify_unreviewed':
                verify['unreviewed'] += 1
        for candidate in log.get('code_candidates') or []:
            verify['accepted_' + str((candidate.get('review') or {}).get('verdict'))] += 1
        if log.get('code_fallback'):
            fallback[log['code_fallback'][:80]] += 1
        if path in ('code', 'fast+code'):
            answer, attempt = first_answer(log)
            raw_a['no_executed_answer' if answer is None else ('correct' if matches(answer, row) else 'wrong')] += 1
            accepted = log.get('code_candidates') or []
            if accepted: final_attempt['attempt_' + str(accepted[0].get('attempt'))] += 1
    status_path = run_dir / 'run_status.json'
    status = json.loads(status_path.read_text(encoding='utf-8')) if status_path.exists() else {}
    snapshot_path = run_dir / 'public_run_snapshot.json'
    snapshot = json.loads(snapshot_path.read_text(encoding='utf-8')) if snapshot_path.exists() else {}
    return {
        'run_dir': str(run_dir), 'agent_config': snapshot.get('agent_config'),
        'metrics': report['metrics']['all'],
        'by_category': {k[9:]: v for k, v in report['metrics'].items() if k.startswith('category:')},
        'path_outcome': {f'{p}|{o}': n for (p, o), n in sorted(paths.items())},
        'code_raw_first_answer': dict(raw_a), 'code_accepted_from': dict(final_attempt),
        'verify': dict(verify), 'code_fallback': dict(fallback.most_common()),
        'seconds_per_question': {'p50': percentile(seconds, .5), 'p95': percentile(seconds, .95),
                                 'max': max(seconds) if seconds else None,
                                 'observed_logs':len(seconds)},
        'run_status': {k: status.get(k) for k in ('elapsed_seconds', 'inference_seconds', 'status') if k in status},
        'outcomes': outcome,
    }


def main():
    # Windows terminals often inherit cp1252; comparison files always remain UTF-8.
    if hasattr(sys.stdout,'reconfigure'):
        try: sys.stdout.reconfigure(encoding='utf-8',errors='replace')
        except (LookupError,ValueError): pass
    parser = argparse.ArgumentParser()
    parser.add_argument('--split_dir', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('runs', nargs='+', help='name=RUN_DIR; first is the paired baseline')
    args = parser.parse_args()
    gold = {row['id']: row for row in read_jsonl(args.split_dir / 'answers.jsonl')}
    questions = read_jsonl(args.split_dir / 'questions.jsonl')
    runs = {}
    for item in args.runs:
        name, _, path = item.partition('=')
        if (Path(path) / 'submission.jsonl').exists():
            runs[name] = summarize(Path(path), gold, questions)
        else:
            print('skip (no submission.jsonl):', item)
    if not runs: raise SystemExit('no finished runs')
    base_name = next(iter(runs))
    base = runs[base_name]['outcomes']
    for name, summary in runs.items():
        moves = Counter(f'{base[q]}->{o}' for q, o in summary['outcomes'].items() if base[q] != o)
        summary['paired_vs_' + base_name] = dict(moves)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'm0_comparison.json').write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding='utf-8')

    lines = ['# M0 comparison', '', f'Split: `{args.split_dir}` ({len(gold)} câu). Baseline cặp: `{base_name}`.', '',
             '| Config | Đúng | Sai | Abstain | PA | verify calls | unreviewed | A đầu đúng/sai/không chạy | p50/p95 s |',
             '|---|---:|---:|---:|---:|---:|---:|---|---|']
    for name, s in runs.items():
        m, v, a, t = s['metrics'], s['verify'], s['code_raw_first_answer'], s['seconds_per_question']
        lines.append(f"| {name} | {m.get('correct', 0)} | {m.get('wrong', 0)} | {m.get('abstain', 0)} | {m['PA']:.3f} | "
                     f"{v.get('calls', 0)} | {v.get('unreviewed', 0)} | {a.get('correct', 0)}/{a.get('wrong', 0)}/"
                     f"{a.get('no_executed_answer', 0)} | {t['p50']}/{t['p95']} |")
    lines += ['', '## Chuyển đổi so với baseline', '']
    for name, s in runs.items():
        if name != base_name:
            lines.append(f"- **{name}**: " + (', '.join(f'{k} {v}' for k, v in sorted(s['paired_vs_' + base_name].items())) or 'không đổi'))
    lines += ['', 'Với n=100, chênh PA dưới khoảng 0.05 nằm trong nhiễu sampling; ưu tiên đọc số câu chuyển đổi.']
    (args.out / 'm0_comparison.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()

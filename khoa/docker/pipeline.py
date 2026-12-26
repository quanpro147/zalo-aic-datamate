"""Docker entry pipeline: /data -> /result/submission.jsonl + /result/logs/ (offline, fixed settings).

1. Precache business tables (CPU) in /tmp.
2. 9B (Qwen3.5-9B + LoRA round-4 c0414, merged BF16) served by vLLM on GPU 0 runs the agent with the
   frozen public-0.636 policy: fast contracts -> intent -> K=3 chase code vote, min 2 votes from
   2 route families, zero-like answers need 3 votes, max 2 repairs per slot, no 4B in the loop.
   A watcher copies every finished answer to /result/submission.jsonl while the run progresses.
3. After the 9B server stops, the Qwen3.5-4B verifier (LoRA merged) on GPU 1 scores the executed
   candidates of abstained questions only; an abstain is replaced when the best P(Yes) >= 0.95.
4. One log record per question in /result/logs/<id>.json with id, answer, elapsed_ms, thinking,
   code, output (plus the full agent trace under "trace").
No gold is read and no logic depends on question or business IDs.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

STARTED = time.monotonic()
TOTAL_LIMIT = 6 * 3600
SAFETY = 15 * 60                  # leave room for the 4B stage, log export and slack
SELECTOR_THRESHOLD = 0.95
SELECTOR_MIN_SECONDS = 12 * 60    # skip the 4B stage when less time than this remains

CODE = Path(os.environ.get('DATAMATE_CODE', '/code'))
SRC = CODE / 'src'
MODELS = CODE / 'models'
CODER = MODELS / 'qwen35_9b_datamate'
VERIFIER = MODELS / 'qwen35_4b_verifier_merged'
DATA = Path(os.environ.get('DATAMATE_DATA', '/data'))
RESULT = Path(os.environ.get('DATAMATE_RESULT', '/result'))
WORK = Path(os.environ.get('DATAMATE_WORK', '/tmp/datamate_run'))
LIMIT = int(os.environ['DATAMATE_LIMIT']) if os.environ.get('DATAMATE_LIMIT') else None   # local smoke only


def elapsed():
    return time.monotonic() - STARTED


def log(msg):
    print(f'[pipeline {elapsed():7.1f}s] {msg}', flush=True)


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass   # a line being written right now
    return rows


def write_atomic(path, rows):
    tmp = Path(str(path) + '.tmp')
    tmp.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    os.replace(tmp, path)


def run(command, logfile, env=None, check=True):
    log('$ ' + ' '.join(str(c) for c in command))
    with open(logfile, 'a', encoding='utf-8') as fh:
        proc = subprocess.run([str(c) for c in command], stdout=fh, stderr=subprocess.STDOUT,
                              env={**os.environ, **(env or {})}, cwd=str(SRC))
    if check and proc.returncode:
        raise RuntimeError(f'{command[1] if len(command) > 1 else command[0]} failed ({proc.returncode}); see {logfile}')
    return proc.returncode


# ---------------------------------------------------------------- submission + logs
def answer_of(row):
    return {k: v for k, v in row.items() if k != 'id'}


def export_log(qid, answer, trace, extra_ms=0, extra=None):
    """Required fields first; the complete agent trace is kept under 'trace'."""
    trace = trace or {}
    calls, code, output = [], [], []
    for event in trace.get('events', []):
        info = event.get('llm_info') or {}
        if 'response' in event and event.get('role'):
            calls.append(info.get('reasoning') or None)
        if event.get('stage') in ('execute', 'execute_B') and event.get('code'):
            code.append(event['code'])
            output.append({'answer': event.get('answer'), 'error': event.get('error'),
                           'stdout': event.get('stdout')})
    thinking = [c or '' for c in calls] if any(calls) else None
    record = {'id': qid, 'answer': answer,
              'elapsed_ms': max(0, int(round(1000 * float(trace.get('seconds') or 0)))) + int(extra_ms),
              'thinking': thinking,
              'code': code if len(code) != 1 else code[0],
              'output': output if len(output) != 1 else output[0]}
    if not code:
        record['code'] = None; record['output'] = None
    if extra:
        record.update(extra)
    record['trace'] = trace
    (RESULT / 'logs' / f'{qid}.json').write_text(json.dumps(record, ensure_ascii=False, default=str), encoding='utf-8')


def sync(questions, run_dir, final=False):
    """Copy finished answers to /result (abstain for the rest only at the end) and export their logs."""
    done = {r['id']: r for r in read_jsonl(run_dir / 'working_submission.jsonl')}
    if final and (run_dir / 'submission.jsonl').exists():
        done.update({r['id']: r for r in read_jsonl(run_dir / 'submission.jsonl')})
    rows = [done[q['id']] for q in questions if q['id'] in done]
    if final:
        rows = [done.get(q['id'], {'id': q['id'], 'type': 'abstain'}) for q in questions]
    write_atomic(RESULT / 'submission.jsonl', rows)
    for row in rows:
        target = RESULT / 'logs' / f"{row['id']}.json"
        source = run_dir / 'logs' / f"{row['id']}.json"
        if final or not target.exists():
            trace = json.loads(source.read_text(encoding='utf-8')) if source.exists() else None
            export_log(row['id'], answer_of(row), trace)
    return rows


def watcher(questions, run_dir, stop):
    while not stop.wait(30):
        try:
            sync(questions, run_dir)
        except Exception as exc:  # noqa: BLE001 - keep the main run alive
            log(f'watcher: {type(exc).__name__}: {exc}')


# ---------------------------------------------------------------- stages
def stage_9b(questions, run_dir):
    businesses = sorted({q['business_id'] for q in questions})
    run([sys.executable, 'precache.py', '--data_dir', DATA / 'data', '--workers', '4', '--only', *businesses,
         '--report', '--execution_check'], RESULT / 'precache.log', check=False)
    split = DATA
    if LIMIT:   # local smoke test only: the graders run without DATAMATE_LIMIT
        split = WORK / 'split_limit'; split.mkdir(parents=True, exist_ok=True)
        for name in ('rulebook.md', 'calendar.csv'):
            shutil.copy2(DATA / name, split / name)
        write_atomic(split / 'questions.jsonl', questions)
    budget = int(TOTAL_LIMIT - elapsed() - SAFETY - SELECTOR_MIN_SECONDS)
    command = [sys.executable, 'colab_public_workflow.py', '--split_dir', split, '--data_dir', DATA / 'data',
               '--run_dir', run_dir, '--coder_model', CODER, '--profile', 'conservative', '--lora_eval_profile',
               '--workers', '4', '--expected_questions', str(len(questions)),
               '--total_budget', str(budget), '--time_budget', '360', '--max_retries', '2',
               '--repair_policy', 'fallback', '--fast_disagree', 'code',
               '--code_vote', '--code_vote_k', '3', '--code_vote_min', '2', '--code_vote_zero_min', '3',
               '--code_vote_strategy', 'chase', '--code_vote_min_families', '2', '--code_vote_repair_cap', '90',
               '--no_verifier']
    return run(command, RESULT / 'workflow.log', env={'CUDA_VISIBLE_DEVICES': '0'}, check=False)


def stage_4b(questions, run_dir, base_rows):
    sel = WORK / 'selector4b'; sel.mkdir(parents=True, exist_ok=True)
    write_atomic(sel / 'questions.jsonl', questions)
    base = sel / 'base_submission.jsonl'; write_atomic(base, base_rows)
    shutil.copy2(base, run_dir / 'submission.jsonl')   # selector_public_items reads <run>/submission.jsonl
    run([sys.executable, 'tools/selector_public_items.py', '--run_dir', run_dir, '--out', sel / 'items.jsonl'],
        RESULT / 'selector.log')
    if not read_jsonl(sel / 'items.jsonl'):
        log('no abstained question has executed candidates; 4B stage skipped'); return base_rows, {}
    t0 = time.monotonic()
    gpu = '1' if os.environ.get('DATAMATE_SINGLE_GPU') != '1' else '0'
    run([sys.executable, 'selector4b.py', 'score', '--items', sel / 'items.jsonl', '--model', VERIFIER,
         '--out', sel / 'scores.jsonl'], RESULT / 'selector.log', env={'CUDA_VISIBLE_DEVICES': gpu})
    (sel / 'threshold.json').write_text(json.dumps({'threshold': SELECTOR_THRESHOLD, 'threshold_source': 'fixed'}),
                                        encoding='utf-8')
    run([sys.executable, 'selector4b.py', 'merge', '--base', base, '--scores', sel / 'scores.jsonl',
         '--calibration', sel / 'threshold.json', '--questions', sel / 'questions.jsonl', '--out_dir', sel / 'merged',
         '--extra_thresholds'], RESULT / 'selector.log')
    name = f'submission_selector_t{int(round(SELECTOR_THRESHOLD * 1000)):03d}'
    merged = read_jsonl(sel / 'merged' / name / 'submission.jsonl')
    released = {r['id']: r for r in read_jsonl(sel / 'merged' / name / 'released.jsonl')}
    per_item_ms = int(1000 * (time.monotonic() - t0) / max(1, len(read_jsonl(sel / 'items.jsonl'))))
    return merged, {qid: {'p_yes': r['p_yes'], 'ms': per_item_ms} for qid, r in released.items()}


def main():
    RESULT.mkdir(parents=True, exist_ok=True); (RESULT / 'logs').mkdir(exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    questions = read_jsonl(DATA / 'questions.jsonl')
    if LIMIT:
        questions = questions[:LIMIT]
    log(f'{len(questions)} questions; coder={CODER.name}; verifier={VERIFIER.name}')
    # Placeholder file first: a stopped run still leaves a valid submission.
    write_atomic(RESULT / 'submission.jsonl', [])
    run_dir = WORK / 'run'
    stop = threading.Event()
    thread = threading.Thread(target=watcher, args=(questions, run_dir, stop), daemon=True); thread.start()
    code = None
    try:
        code = stage_9b(questions, run_dir)
    except Exception as exc:  # noqa: BLE001
        log(f'9B stage error: {type(exc).__name__}: {exc}')
    finally:
        stop.set(); thread.join(timeout=60)
    rows = sync(questions, run_dir, final=True)
    log(f'9B stage done (code={code}); answered={sum(r["type"] != "abstain" for r in rows)}/{len(rows)}')
    released = {}
    if TOTAL_LIMIT - elapsed() > SELECTOR_MIN_SECONDS and any(r['type'] == 'abstain' for r in rows):
        try:
            merged, released = stage_4b(questions, run_dir, rows)
            if len(merged) == len(questions):
                write_atomic(RESULT / 'submission.jsonl', merged)
                by_id = {r['id']: r for r in merged}
                for qid, info in released.items():
                    source = run_dir / 'logs' / f'{qid}.json'
                    trace = json.loads(source.read_text(encoding='utf-8')) if source.exists() else None
                    export_log(qid, answer_of(by_id[qid]), trace, extra_ms=info['ms'],
                               extra={'selector_4b': {'p_yes': info['p_yes'], 'threshold': SELECTOR_THRESHOLD,
                                                      'model': VERIFIER.name}})
        except Exception as exc:  # noqa: BLE001 - keep the 9B submission
            log(f'4B stage skipped after error: {type(exc).__name__}: {exc}')
    final = read_jsonl(RESULT / 'submission.jsonl')
    log(f'done: {len(final)} rows, released by 4B={len(released)}, total {elapsed():.0f}s')


if __name__ == '__main__':
    main()

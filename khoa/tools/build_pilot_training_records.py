"""Extract all eligible pilot300 records without imposing a 200-record cap.

Gold-match and structural checks are necessary, not semantic proof. Outputs are
explicitly provisional: use review_status before promoting to a training release.
Gold, execution answers and correctness labels never enter messages.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datamate.llm import strip_thinking
from datamate.prompts import TASKS
from datamate.sql_route import SQL_TASK
from evaluate import matches, read_jsonl


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n' for row in rows), encoding='utf-8')


def code_context(log):
    context = log['context']
    marker = '\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'
    structure = '\nMEASURED DATA STRUCTURE:\n'
    if context.count(marker) != 1 or context.count(structure) != 1:
        raise ValueError('Cannot reconstruct code context unambiguously')
    before, after = context.split(marker, 1)
    return before + structure + after.split(structure, 1)[1]


def messages_for(log, event, system, rulebook):
    payload = event['payload']
    sql = payload['route_family'] == 'sql_plan'
    task = SQL_TASK if sql else TASKS['code']
    if payload.get('strategy_instruction'):
        task += '\nINDEPENDENT STRATEGY: ' + payload['strategy_instruction']
    wire = {k: v for k, v in payload.items() if k != 'primitive_registry'} if sql else payload
    user = code_context(log) + '\n' + task + '\n' + json.dumps(wire, ensure_ascii=False)
    system = 'RUNTIME RULEBOOK:\n'+rulebook+'\nYou generate DuckDB SELECT queries over supplied runtime tables.' if sql else system
    response = event.get('response')
    if not isinstance(response, str) or not strip_thinking(response):
        raise ValueError('Missing assistant completion')
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user},
            {'role': 'assistant', 'content': strip_thinking(response)}]


def structural_flags(code, prediction, qid, business):
    flags = []
    tree = ast.parse(code)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    for call in calls:
        name = call.func.id if isinstance(call.func, ast.Name) else ''
        if name == 'answer' and len(call.args) > 1:
            try:
                ast.literal_eval(call.args[1])
                flags.append('literal_final_answer')
            except (ValueError, TypeError):
                pass
    if qid in code or business in code:
        flags.append('source_identifier_in_code')
    if prediction.get('type') == 'unanswerable':
        flags.append('unanswerable_needs_source_evidence')
    if prediction.get('answer') in ('', None, [], {}):
        flags.append('empty_output_needs_review')
    # Definitions/sample-row reconstructions and literal SQL projections need
    # review even when the resulting number happens to match the gold answer.
    if 'DataFrame(' in code or 'read_csv(' in code or 'read_excel(' in code:
        flags.append('input_construction_or_file_read')
    return sorted(set(flags))


def build(run, pool, out):
    if out.exists():
        raise FileExistsError(out)
    snapshot = json.loads((run/'pilot_run_snapshot.json').read_text(encoding='utf-8'))
    for name, digest in snapshot['source_hashes'].items():
        if sha(ROOT/name) != digest:
            raise ValueError('Source differs from archived run; cannot reconstruct prompts: '+name)
    for name, digest in snapshot['split_hashes']['train'].items():
        if sha(pool/name) != digest:
            raise ValueError('Training input mismatch: '+name)
    questions = read_jsonl(pool/'questions.jsonl')
    gold = {row['id']: row for row in read_jsonl(pool/'answers.jsonl')}
    if len(questions) != 300 or len(gold) != 300:
        raise ValueError('Expected frozen pilot300')
    system = (run/'train/system_prompt.txt').read_text(encoding='utf-8')
    rulebook = (pool/'rulebook.md').read_text(encoding='utf-8-sig')
    records, pending, negatives, inventory = [], [], [], []
    seen = set()
    for index, question in enumerate(questions, 1):
        qid, business = question['id'], question['business_id']
        path = run/'train/logs'/f'{qid}.json'
        log = json.loads(path.read_text(encoding='utf-8'))
        if log.get('question') != question or not log.get('code_only'):
            raise ValueError('Log not from the expected code-only question: '+qid)
        executions = {(e['member'], e['attempt']): e for e in log['events'] if e.get('stage') == 'execute'}
        generations = defaultdict(list)
        for event in log['events']:
            if event.get('stage') == 'code':
                payload = event.get('payload') or {}
                attempt = (payload.get('feedback') or {}).get('attempt', 0) + 1
                generations[(payload.get('route_family'), attempt)].append(event)
        programs = (log.get('code_vote') or {}).get('programs', [])
        question_stats = Counter()
        for program in programs:
            family = program['route_family']
            for attempt_info in program.get('attempts', []):
                attempt = attempt_info['attempt']
                execution = executions.get((program['member'], attempt))
                if not execution or not execution.get('code'):
                    continue
                prediction = execution.get('answer')
                code = execution['code']
                if hashlib.sha256(code.encode()).hexdigest() != attempt_info.get('code_hash'):
                    raise ValueError('Execution code hash mismatch: '+qid)
                provenance = {
                    'source_id': qid, 'business_id': business, 'family': family,
                    'member': program['member'], 'attempt': attempt,
                    'log_sha256': sha(path), 'code_sha256': attempt_info['code_hash'],
                }
                if execution.get('error') or not prediction or not matches(prediction, gold[qid]):
                    negatives.append({**provenance, 'code': code, 'prediction': prediction,
                                      'execution_error': execution.get('error'),
                                      'status': 'execution_error' if execution.get('error') else 'gold_mismatch_not_semantically_verified'})
                    continue
                question_stats['gold_matching'] += 1
                events = generations[(family, attempt)]
                flags = structural_flags(code, prediction, qid, business)
                if len(events) != 1:
                    flags.append('ambiguous_generation_event')
                duplicate_key = (qid, family, attempt_info['code_hash'], 'repair' if attempt > 1 else 'generation')
                if duplicate_key in seen:
                    question_stats['duplicates_removed'] += 1
                    continue
                seen.add(duplicate_key)
                record = {
                    'record_id': hashlib.sha256(repr(duplicate_key).encode()).hexdigest()[:24],
                    'task': 'repair' if attempt > 1 else 'generation',
                    'provenance': provenance,
                    'gold_type': gold[qid]['type'],
                    'code': code,
                    'execution_evidence': {k: execution.get(k) for k in ('stdout', 'tool_audit', 'independent_evidence', 'helper_trace')},
                    'quality': {'gold_match': True, 'execution_error': None, 'flags': flags,
                                'semantic_verified': False, 'status': 'pending_review' if flags else 'provisional'},
                }
                try:
                    if len(events) != 1:
                        raise ValueError('Ambiguous generation event')
                    record['messages'] = messages_for(log, events[0], system, rulebook)
                    record['request_metadata'] = {k: events[0].get(k) for k in ('request_stage', 'sampling', 'llm_info')}
                except (ValueError, KeyError) as exc:
                    record['quality']['flags'].append('prompt_reconstruction: '+str(exc))
                    record['quality']['status'] = 'pending_review'
                (pending if record['quality']['flags'] else records).append(record)
                question_stats['pending' if record['quality']['flags'] else 'provisional'] += 1
        inventory.append({'source_id': qid, 'business_id': business, **question_stats})
        if index % 25 == 0 or index == len(questions):
            print(f'[{index}/{len(questions)}] extracted; provisional={len(records)} pending={len(pending)}', flush=True)
    per_source = Counter(record['provenance']['source_id'] for record in records)
    for record in records:
        record['source_weight'] = 1.0/per_source[record['provenance']['source_id']]
    out.mkdir(parents=True)
    write_jsonl(out/'records_provisional.jsonl', records)
    write_jsonl(out/'records_pending_review.jsonl', pending)
    write_jsonl(out/'negative_attempts.jsonl', negatives)
    write_jsonl(out/'question_inventory.jsonl', inventory)
    # Keep training-ready message shape convenient, with no audit labels/gold in
    # messages. It is still provisional and is not a semantically approved release.
    write_jsonl(out/'sft_provisional.jsonl', [
        {'record_id': r['record_id'], 'source_id': r['provenance']['source_id'],
         'business_id': r['provenance']['business_id'], 'source_weight': r['source_weight'],
         'task': r['task'], 'messages': r['messages']} for r in records
    ])
    manifest = {
        'version': 'pilot-training-records-v1', 'run': str(run.resolve()), 'pool': str(pool.resolve()),
        'record_cap': None, 'training_release_approved': False,
        'source_questions': len(questions), 'gold_matching_attempts': sum(r.get('gold_matching', 0) for r in inventory),
        'provisional_records': len(records), 'pending_records': len(pending),
        'provisional_sources': len(per_source),
        'tasks': dict(Counter(r['task'] for r in records)),
        'families': dict(Counter(r['provenance']['family'] for r in records)),
        'gold_types': dict(Counter(r['gold_type'] for r in records)),
        'pending_flags': dict(Counter(flag for r in pending for flag in r['quality']['flags'])),
        'negative_attempts': len(negatives),
        'snapshot_sha256': sha(run/'pilot_run_snapshot.json'),
        'pool_hashes': {name: sha(pool/name) for name in ('questions.jsonl', 'answers.jsonl', 'rulebook.md', 'calendar.csv')},
        'limitations': [
            'Execution and gold match are checks on one database state, not a semantic proof.',
            'Provisional records need replay/counterfactual or reference review before final training approval.',
            'Unanswerable and literal final outputs are held for source-evidence review.',
            'No validation/test logs or answers were used to build records.',
            'Source weights require trainer support or source-balanced sampling; JSON weights alone have no effect.',
        ],
    }
    manifest['artifacts'] = {p.name: {'sha256': sha(p), 'bytes': p.stat().st_size} for p in sorted(out.glob('*.jsonl'))}
    (out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k not in ('artifacts', 'pool_hashes', 'limitations')}, ensure_ascii=False, indent=2))
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, default=ROOT/'results/pilot760_g4_9b_20261107_165207_203906')
    parser.add_argument('--pool', type=Path, default=ROOT.parent/'training/train_pilot_pool_v1')
    parser.add_argument('--out', type=Path, default=ROOT.parent/'training/pilot_records_v1')
    args = parser.parse_args()
    build(args.run, args.pool, args.out)

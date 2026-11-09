"""Replay all provisional records on CPU; preserve failed records for review.

This validates reproducibility on the original database, not semantic correctness
on unseen databases. No LLM calls are made.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import sys
import importlib.metadata

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from datamate.contracts import contract_instruction
from evaluate import read_jsonl, matches
from build_pilot_training_records import sha, write_jsonl


def replay(records_dir, pool, data_dir, workers=2, finalize_only=False, resume=False):
    report_dir = records_dir/'replay'
    if report_dir.exists() and not finalize_only and not resume:
        raise FileExistsError(report_dir)
    records = read_jsonl(records_dir/'records_provisional.jsonl')
    questions = {row['id']: row for row in read_jsonl(pool/'questions.jsonl')}
    gold = {row['id']: row for row in read_jsonl(pool/'answers.jsonl')}
    rules = (pool/'rulebook.md').read_text(encoding='utf-8-sig')
    calendar = pd.read_csv(pool/'calendar.csv')
    grouped = defaultdict(list)
    for record in records:
        grouped[record['provenance']['business_id']].append(record)
    report_dir.mkdir(exist_ok=bool(finalize_only or resume))

    def business_job(business, batch):
        sandbox = None
        results = []
        try:
            sandbox = Sandbox(data_dir/business, calendar, rules)
            for record in batch:
                qid = record['provenance']['source_id']
                question = questions[qid]
                result = sandbox.run(record['code'], question['as_of_date'], timeout=30,
                                     evidence_hints=parse_time_expr(question['question'], question['as_of_date'], calendar))
                ok = not result.get('error') and bool(result.get('answer')) and matches(result['answer'], gold[qid])
                results.append({'record_id': record['record_id'], 'source_id': qid, 'business_id': business,
                                'passed': bool(ok), 'answer': result.get('answer'),
                                'error': result.get('error'), 'seconds': result.get('seconds'),
                                'stdout': result.get('stdout', ''), 'tool_audit': result.get('tool_audit', [])})
        except Exception as exc:
            done = {row['record_id'] for row in results}
            results.extend({'record_id': record['record_id'], 'source_id': record['provenance']['source_id'],
                            'business_id': business, 'passed': False,
                            'error': f'Business replay failed: {type(exc).__name__}: {exc}'}
                           for record in batch if record['record_id'] not in done)
        finally:
            if sandbox:
                sandbox.close()
        return results

    results = read_jsonl(report_dir/'results.jsonl') if finalize_only else (
        read_jsonl(report_dir/'results_partial.jsonl') if resume and (report_dir/'results_partial.jsonl').exists() else [])
    if not finalize_only:
        done_ids={row['record_id'] for row in results}
        if len(done_ids)!=len(results) or not done_ids <= {record['record_id'] for record in records}:
            raise ValueError('Invalid partial replay IDs')
        grouped={business:[record for record in batch if record['record_id'] not in done_ids]
                 for business,batch in grouped.items()}
        grouped={business:batch for business,batch in grouped.items() if batch}
    if not finalize_only:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(business_job, business, batch) for business, batch in sorted(grouped.items())]
            for future in as_completed(futures):
                batch = future.result()
                results.extend(batch)
                partial=report_dir/'results_partial.jsonl'
                temporary=report_dir/'results_partial.tmp'
                write_jsonl(temporary,results)
                temporary.replace(partial)
                print(f'[{len(results)}/{len(records)}] CPU replay; passed={sum(row["passed"] for row in results)}', flush=True)
    by_id = {row['record_id']: row for row in results}
    if set(by_id) != {record['record_id'] for record in records}:
        raise ValueError('Replay result IDs do not match extracted records')
    passed = [record for record in records if by_id[record['record_id']]['passed']]
    per_source = Counter(record['provenance']['source_id'] for record in passed)
    for record in passed:
        # LocalLLM appends this contract after Agent builds its system prompt.
        # The extraction artifact stores Agent-level messages; the SFT export
        # must include the same suffix the model saw on the HTTP wire.
        stage = 'sql' if record['provenance']['family'] == 'sql_plan' else 'code'
        suffix = '\n'+contract_instruction(stage)
        if not record['messages'][0]['content'].endswith(suffix):
            record['messages'][0]['content'] += suffix
        record['quality']['replay_passed'] = True
        record['quality']['status'] = 'replayed_original_data_pending_semantic_review'
        record['source_weight'] = 1.0/per_source[record['provenance']['source_id']]
    write_jsonl(report_dir/'records_passed.jsonl', passed)
    write_jsonl(report_dir/'sft_replayed.jsonl', [
        {'record_id': r['record_id'], 'source_id': r['provenance']['source_id'],
         'business_id': r['provenance']['business_id'], 'source_weight': r['source_weight'],
         'task': r['task'], 'messages': r['messages']} for r in passed
    ])
    write_jsonl(report_dir/'results.jsonl', [by_id[record['record_id']] for record in records])
    manifest = {
        'records': len(records), 'passed': len(passed), 'failed': len(records)-len(passed),
        'sources': len(per_source), 'model_calls': 0,
        'tasks': dict(Counter(r['task'] for r in passed)),
        'semantic_verification_complete': False,
        'system_contract_suffix_included': True,
        'local_versions': {name: importlib.metadata.version(name) for name in ('duckdb', 'pandas', 'numpy')},
        'archived_run_versions': {'duckdb': '2.0.0', 'pandas': '2.3.3'},
        'replay_failures_policy': 'Hold for matching-environment replay; a local dependency/parser difference is not proof that the archived candidate is semantically wrong.',
        'meaning': 'Original-data execution replay only; counterfactual/reference review still required for semantic claims.',
        'input_records_sha256': sha(records_dir/'records_provisional.jsonl'),
        'artifacts': {p.name: {'sha256': sha(p), 'bytes': p.stat().st_size} for p in sorted(report_dir.glob('*.jsonl'))},
    }
    (report_dir/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'artifacts'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--records', type=Path, default=ROOT.parent/'training/pilot_records_v1')
    parser.add_argument('--pool', type=Path, default=ROOT.parent/'training/train_pilot_pool_v1')
    parser.add_argument('--data_dir', type=Path, default=ROOT.parent/'data_raw/train/data')
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--finalize_only', action='store_true', help='Re-export messages using existing completed replay results; no execution')
    parser.add_argument('--resume', action='store_true', help='Resume existing results_partial.jsonl with unchanged inputs')
    args = parser.parse_args()
    replay(args.records, args.pool, args.data_dir, args.workers, args.finalize_only,args.resume)

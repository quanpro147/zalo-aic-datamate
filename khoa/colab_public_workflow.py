"""One resumable, cleanup-safe evaluation workflow for Colab A100/G4."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

from prepare_submission import prepare
from runtime_profiles import PROFILES
from stop_servers import stop


def source_hashes(root: Path) -> dict:
    names = ['run.py', 'start_servers.py', 'runtime_profiles.py',
             'prepare_submission.py', 'colab_public_workflow.py']
    names += sorted(str(p.relative_to(root)) for p in (root / 'datamate').glob('*.py'))
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}


def run_logged(command: list[str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as log:
        log.write('$ ' + repr(command) + '\n'); log.flush()
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding='utf-8', errors='replace', bufsize=1)
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end='', flush=True)
            log.write(line); log.flush()
        code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


def valid_smoke(logs: list[dict]) -> bool:
    """Require at least one real result path, not merely three empty mock-like logs."""
    return any((log.get('fast_answer') and log.get('path') in ('fast', 'fast+code', 'extended_fast')) or
               any(event.get('stage') in ('execute', 'execute_B') for event in log.get('events', []))
               for log in logs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--split_dir', required=True, type=Path)
    parser.add_argument('--data_dir', required=True, type=Path)
    parser.add_argument('--run_dir', required=True, type=Path)
    parser.add_argument('--coder_model', required=True, type=Path)
    parser.add_argument('--verifier_model', type=Path)
    parser.add_argument('--profile', choices=['a10040', 'a10080', 'g4', 'g4_coder', 'conservative'], default='a10040')
    parser.add_argument('--workers', type=int, default=None,
                        help='Override question concurrency and maximum in-flight model requests')
    parser.add_argument('--expected_questions', type=int, default=1000)
    parser.add_argument('--total_budget', type=float, default=19800)
    parser.add_argument('--stop_on_budget', action='store_true',
                        help='Keep partial outputs for resume when the session budget expires')
    parser.add_argument('--time_budget', type=float, default=300)
    parser.add_argument('--max_retries', type=int, default=1, help='Maximum code repairs per slot')
    parser.add_argument('--smoke_limit', type=int, default=3)
    parser.add_argument('--diagnostic_answers', action='store_true',
                        help='Allow answers.jsonl to coexist for offline scoring; run.py still never reads it')
    parser.add_argument('--repair_policy', choices=['verify', 'accept', 'fallback'], default='fallback')
    parser.add_argument('--first_code_thinking', action='store_true')
    parser.add_argument('--fast_disagree', choices=['release', 'code'], default='code')
    parser.add_argument('--no_zero_guard', action='store_true')
    parser.add_argument('--code_vote', action='store_true')
    parser.add_argument('--code_vote_k', type=int, default=4)
    parser.add_argument('--code_vote_min', type=int, default=2)
    parser.add_argument('--code_vote_zero_min', type=int, default=3)
    parser.add_argument('--code_vote_strategy', choices=['sampling', 'prompt', 'hybrid', 'routes', 'chase'], default='hybrid')
    parser.add_argument('--code_vote_min_families', type=int, default=1)
    parser.add_argument('--no_verifier', action='store_true')
    parser.add_argument('--code_vote_sequential', action='store_true')
    parser.add_argument('--code_vote_repair_cap', type=float, default=90)
    parser.add_argument('--code_vote_fast_strict', action='store_true')
    parser.add_argument('--code_only', action='store_true', help='Diagnostic: run model code without fast releases')
    parser.add_argument('--lora_eval_profile', action='store_true',
                        help='Coder-only server settings used by validation631 LoRA eval (same KV/pool/workers)')
    args = parser.parse_args()
    agent_args = (['--repair_policy', args.repair_policy, '--fast_disagree', args.fast_disagree]
                  + (['--first_code_thinking'] if args.first_code_thinking else [])
                  + (['--no_zero_guard'] if args.no_zero_guard else [])
                  + (['--code_vote', '--code_vote_k', str(args.code_vote_k),
                      '--code_vote_min', str(args.code_vote_min), '--code_vote_zero_min', str(args.code_vote_zero_min),
                      '--code_vote_strategy', args.code_vote_strategy,
                      '--code_vote_min_families', str(args.code_vote_min_families),
                      '--code_vote_repair_cap', str(args.code_vote_repair_cap)]
                     + (['--code_vote_sequential'] if args.code_vote_sequential else [])
                     + (['--code_vote_fast_strict'] if args.code_vote_fast_strict else []) if args.code_vote else [])
                  + (['--no_verifier'] if args.no_verifier else [])
                  + (['--code_only'] if args.code_only else []))
    if args.no_verifier and not args.code_vote:
        parser.error('--no_verifier requires --code_vote')
    if not args.no_verifier and args.verifier_model is None:
        parser.error('--verifier_model required unless --no_verifier')
    if args.profile=='g4_coder' and not args.no_verifier:
        parser.error('--profile g4_coder requires --no_verifier')
    if not 1<=args.code_vote_min_families<=args.code_vote_k:
        parser.error('--code_vote_min_families must be in 1..code_vote_k')
    if args.workers is not None and args.workers < 1:
        parser.error('--workers must be positive')
    if not 0 <= args.max_retries <= 2:
        parser.error('--max_retries must be in 0..2')

    root = Path(__file__).resolve().parent
    args.run_dir.mkdir(parents=True, exist_ok=True)
    server_logs = args.run_dir / 'server_logs'
    working = args.run_dir / 'working_submission.jsonl'
    final = args.run_dir / 'submission.jsonl'
    if args.lora_eval_profile:
        if not args.no_verifier:
            parser.error('--lora_eval_profile requires --no_verifier')
        from colab_lora_eval_workflow import evaluation_settings
        profile = evaluation_settings(args.profile)
    else:
        profile = PROFILES[args.profile]
    workers = args.workers if args.workers is not None else profile['workers']
    questions = args.split_dir / 'questions.jsonl'
    question_count = sum(bool(line.strip()) for line in questions.read_text(encoding='utf-8-sig').splitlines())
    if question_count != args.expected_questions:
        raise ValueError(f'Expected {args.expected_questions} questions, found {question_count}')
    if (args.split_dir / 'answers.jsonl').exists() and not args.diagnostic_answers:
        raise ValueError('Public workflow refuses a split containing answers.jsonl')
    if args.diagnostic_answers and not (args.split_dir / 'answers.jsonl').exists():
        raise ValueError('--diagnostic_answers requires answers.jsonl')

    snapshot = {
        'client_date': '2026-11-04',
        'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'profile': args.profile,
        'profile_settings': profile,
        'effective_workers': workers,
        'max_retries': args.max_retries,
        'code_only': args.code_only,
        'lora_eval_profile': args.lora_eval_profile,
        'coder_model': str(args.coder_model),
        'expected_questions': args.expected_questions,
        'split_dir': str(args.split_dir.resolve()),
        'data_dir': str(args.data_dir.resolve()),
        'inference_reads_gold': False,
        'diagnostic_answers_present':bool(args.diagnostic_answers),
        'source_sha256': source_hashes(root),
        'agent_config': {'repair_policy': args.repair_policy, 'first_code_thinking': args.first_code_thinking,
                         'fast_disagree': args.fast_disagree, 'zero_guard': not args.no_zero_guard,
                         'code_vote': args.code_vote, 'code_vote_k': args.code_vote_k,
                         'code_vote_min': args.code_vote_min, 'code_vote_zero_min': args.code_vote_zero_min,
                         'code_vote_strategy': args.code_vote_strategy,
                         'code_vote_min_families': args.code_vote_min_families, 'no_verifier': args.no_verifier},
    }
    snapshot_path = args.run_dir / 'public_run_snapshot.json'
    if args.stop_on_budget:
        snapshot['stop_on_budget'] = True
    if snapshot_path.exists():
        previous = json.loads(snapshot_path.read_text(encoding='utf-8'))
        comparable = {k: snapshot[k] for k in snapshot if k != 'started_utc'}
        old = {k: previous.get(k) for k in comparable}
        if old != comparable:
            raise ValueError('Resume source/config mismatch; use a new run directory')
    else:
        snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')

    start = [sys.executable, str(root / 'start_servers.py'), '--profile', args.profile, '--offline',
             '--coder_model', str(args.coder_model),
             '--coder_gpu_memory', str(profile['coder_gpu_memory']),
             '--verifier_gpu_memory', str(profile['verifier_gpu_memory']),
             '--coder_pool_gib', str(profile['coder_pool_gib']),
             '--verifier_pool_gib', str(profile['verifier_pool_gib']),
             '--max_model_len', str(profile['max_model_len']),
             '--max_num_seqs', str(profile['max_num_seqs']),
             '--coder_max_num_batched_tokens', str(profile['coder_max_num_batched_tokens']),
             '--verifier_max_num_batched_tokens', str(profile['verifier_max_num_batched_tokens']),
             '--startup_reserve_mib', str(profile['startup_reserve_mib']),
             '--runtime_reserve_mib', str(profile['runtime_reserve_mib']),
             '--warmup_concurrency', str(profile['warmup_concurrency']),
             '--warmup_prompt_chars', str(profile['warmup_prompt_chars']),
             '--coder_kv_gib', str(profile['coder_kv_gib']),
             '--verifier_kv_gib', str(profile['verifier_kv_gib']),
             '--log_dir', str(server_logs)]
    if args.lora_eval_profile and 'device_limit_gib' in profile:
        start += ['--device_limit_gib', str(profile['device_limit_gib'])]
    if args.no_verifier:
        start.append('--coder_only')
    else:
        start+=['--verifier_model',str(args.verifier_model)]
    if args.code_vote:
        start.append('--code_vote')
        if args.code_vote_strategy=='chase': start.append('--chase_vote')
    status = {'status': 'running', 'questions': question_count, 'profile': args.profile}
    begun = time.monotonic()
    servers_started = False
    try:
        completed = args.run_dir / 'run_status.json'
        if not completed.exists():
            run_logged(start, args.run_dir / 'start_servers.log')
            servers_started = True
            if not working.exists():
                smoke = args.run_dir / 'smoke' / 'submission.jsonl'
                run_logged([sys.executable, str(root / 'run.py'), '--split_dir', str(args.split_dir),
                            '--data_dir', str(args.data_dir), '--out', str(smoke),
                            '--concurrency', str(min(workers, args.smoke_limit)),
                            '--model_max_inflight', str(workers), '--limit', str(args.smoke_limit),
                            '--time_budget', str(args.time_budget), '--max_retries', str(args.max_retries),
                            '--total_budget', '900', *agent_args],
                           args.run_dir / 'smoke.log')
                smoke_logs = [json.loads(path.read_text(encoding='utf-8'))
                              for path in (args.run_dir / 'smoke' / 'logs').glob('*.json')]
                if not valid_smoke(smoke_logs):
                    raise RuntimeError('Smoke has neither a metric result nor code execution')
            command = [sys.executable, str(root / 'run.py'), '--split_dir', str(args.split_dir),
                       '--data_dir', str(args.data_dir), '--out', str(working),
                       '--concurrency', str(workers),
                       '--model_max_inflight', str(workers),
                       '--time_budget', str(args.time_budget), '--max_retries', str(args.max_retries),
                       '--total_budget', str(args.total_budget), *agent_args]
            if args.stop_on_budget:
                command.append('--stop_on_budget')
            if working.exists():
                command.append('--resume')
            run_logged(command, args.run_dir / 'inference.log')
        receipt = prepare(questions, working, final, args.expected_questions)
        status.update(status='completed', submission_manifest=receipt)
    except BaseException as exc:
        status.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        if servers_started:
            try:
                status['server_cleanup'] = stop(server_logs)
            except BaseException as exc:
                status['server_cleanup_error'] = f'{type(exc).__name__}: {exc}'
        else:
            status['server_cleanup'] = {'status': 'not_started_in_this_invocation'}
        status['workflow_seconds'] = round(time.monotonic() - begun, 3)
        status['finished_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (args.run_dir / 'public_workflow_status.json').write_text(
            json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

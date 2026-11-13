"""Frozen-policy pilot adapter evaluation: code-bearing smoke20 then full631."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from colab_pilot_workflow import run_logged, sha256
from prepare_submission import prepare
from runtime_profiles import PROFILES
from stop_servers import stop


AGENT_ARGS = ['--max_retries', '2', '--time_budget', '360', '--code_vote',
              '--code_vote_k', '3', '--code_vote_min', '2', '--code_vote_zero_min', '3',
              '--code_vote_strategy', 'chase', '--code_vote_min_families', '2',
              '--code_vote_repair_cap', '90', '--no_verifier', '--repair_policy', 'fallback',
              '--fast_disagree', 'code']


def evaluation_settings(profile):
    settings = PROFILES[profile].copy()
    if profile == 'a10040':
        # Dedicated 9B server: use some of the VRAM formerly reserved for 4B.
        # Static estimate ~30.5 GiB; enforce 34 GiB process/model limit.
        settings.update(coder_gpu_memory=.86, verifier_gpu_memory=.01,
            coder_pool_gib=34.0, verifier_pool_gib=1.0,
            coder_kv_gib=10.0, verifier_kv_gib=0.0,
            device_limit_gib=34.0,
            startup_reserve_mib=1024, runtime_reserve_mib=4096,
            workers=4, max_num_seqs=6, warmup_concurrency=4,
            coder_max_num_batched_tokens=2048)
    elif profile == 'conservative':
        # Grading machine (2 x RTX 5090 32GB): dedicated 9B server on one card, same
        # workers/sequences/prefill as the a10040 public runs; KV and limits sized for 32 GB
        # (9B BF16 weights+non-torch 18.95 GiB + KV 7 + activation/graphs ~2 < 30 GiB).
        settings.update(coder_gpu_memory=.93, verifier_gpu_memory=.01,
            coder_pool_gib=29.5, verifier_pool_gib=1.0,
            coder_kv_gib=7.0, verifier_kv_gib=0.0,
            device_limit_gib=30.5,
            startup_reserve_mib=768, runtime_reserve_mib=1024,
            workers=4, max_num_seqs=6, warmup_concurrency=4,
            coder_max_num_batched_tokens=2048)
    return settings


def server_command(root, model, server_logs, profile_name):
    profile = evaluation_settings(profile_name)
    command = [sys.executable, str(root/'start_servers.py'), '--profile', profile_name,
               '--offline', '--coder_model', str(model), '--coder_only', '--code_vote', '--chase_vote',
               '--log_dir', str(server_logs)]
    for key in ('coder_gpu_memory', 'verifier_gpu_memory', 'coder_pool_gib', 'verifier_pool_gib',
                'max_model_len', 'max_num_seqs', 'coder_max_num_batched_tokens',
                'verifier_max_num_batched_tokens', 'startup_reserve_mib', 'runtime_reserve_mib',
                'warmup_concurrency', 'warmup_prompt_chars', 'coder_kv_gib', 'verifier_kv_gib',
                'device_limit_gib'):
        command.extend(['--'+key, str(profile[key])])
    return command


def check_complete(phase, count):
    status = json.loads((phase/'run_status.json').read_text(encoding='utf-8'))
    if status['status'] != 'completed' or status['questions_written'] != count:
        raise RuntimeError(f'{phase.name}: incomplete or infrastructure/question errors: {status}')
    for path in (phase/'logs').glob('*.json'):
        row = json.loads(path.read_text(encoding='utf-8'))
        if 'global time budget exhausted' in json.dumps(row, ensure_ascii=False):
            raise RuntimeError('Budget exhausted; do not treat placeholders as model results')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--package', required=True, type=Path)
    p.add_argument('--data_dir', required=True, type=Path)
    p.add_argument('--model', required=True, type=Path)
    p.add_argument('--run_dir', required=True, type=Path)
    p.add_argument('--total_budget', type=float, default=14400)
    p.add_argument('--profile', choices=['a10040', 'g4_coder'], default='a10040')
    p.add_argument('--updated_sources', type=Path,
                   help='Pinned source manifest for an explicitly changed inference flow')
    p.add_argument('--diagnostic_only', action='store_true')
    a = p.parse_args()
    root = Path(__file__).resolve().parent
    a.run_dir.mkdir(parents=True, exist_ok=True)
    frozen = json.loads((a.package/'baseline_snapshot.json').read_text(encoding='utf-8'))
    sources = {name: sha256(root/name) for name in frozen['source_hashes'] if name == 'run.py' or name.startswith('datamate/')}
    reference=frozen['source_hashes']
    if a.updated_sources:
        reference=json.loads(a.updated_sources.read_text(encoding='utf-8'))['source_hashes']
    if set(sources)!=set(reference) & set(sources) or any(value != reference[name] for name, value in sources.items()):
        raise ValueError('Inference source differs from the pinned run manifest')
    receipt = json.loads((a.run_dir/'merge_receipt.json').read_text(encoding='utf-8'))
    if json.loads((a.model/'merge_complete.json').read_text(encoding='utf-8')) != receipt:
        raise ValueError('Model directory and merge receipt differ')
    profile = evaluation_settings(a.profile)
    config = {'version': 2, 'sources': sources, 'agent_args': AGENT_ARGS,
              'profile_name': a.profile, 'profile': profile, 'merge': receipt, 'total_budget': a.total_budget,
              'diagnostic_only':a.diagnostic_only,
              'splits': {str(f.relative_to(a.package)): sha256(f)
                         for split in (('diagnostic',) if a.diagnostic_only else ('smoke20', 'validation_full'))
                         for f in (a.package/split).iterdir() if f.name != 'answers.jsonl'}}
    snapshot = a.run_dir/'eval_snapshot.json'
    if snapshot.exists() and json.loads(snapshot.read_text(encoding='utf-8')) != config:
        raise ValueError('Resume configuration/source/model mismatch; choose fresh run')
    snapshot.write_text(json.dumps(config, indent=2), encoding='utf-8')
    server_logs = a.run_dir/'server_logs'
    server_logs.mkdir(exist_ok=True)
    start = server_command(root, a.model, server_logs, a.profile)
    status = {'status': 'running', 'phases': {}}
    try:
        run_logged(start, a.run_dir/'start_servers.log')
        deadline = time.monotonic()+a.total_budget
        phases=(('diagnostic','diagnostic',sum(bool(x.strip()) for x in (a.package/'diagnostic/questions.jsonl').read_text(encoding='utf-8-sig').splitlines())),) if a.diagnostic_only else (('smoke','smoke20',20),('validation','validation_full',631))
        for index, (name, split, count) in enumerate(phases, 1):
            phase = a.run_dir/name
            phase.mkdir(exist_ok=True)
            working = phase/'working_submission.jsonl'
            if not (phase/'run_status.json').exists():
                remaining = deadline-time.monotonic()
                if remaining < 60:
                    raise TimeoutError('Inference budget exhausted')
                # run.py includes total_budget in its resume identity. Preserve
                # the original phase budget so a new session resumes identical
                # metadata instead of failing on a different remaining value.
                metadata = working.with_suffix(working.suffix+'.run.json')
                if working.exists() and metadata.exists():
                    remaining = json.loads(metadata.read_text(encoding='utf-8'))['total_budget']
                cmd = [sys.executable, str(root/'run.py'), '--split_dir', str(a.package/split),
                       '--data_dir', str(a.data_dir), '--out', str(working), '--concurrency', str(profile['workers']),
                       '--model_max_inflight', str(profile['workers']), '--total_budget', str(remaining), *AGENT_ARGS]
                if working.exists():
                    cmd.append('--resume')
                run_logged(cmd, phase/'inference.log')
            check_complete(phase, count)
            prepare(a.package/split/'questions.jsonl', working, phase/'submission.jsonl', count)
            status['phases'][name] = {'questions': count, 'status': 'completed'}
            print(f'[{index}/{len(phases)}] {name} complete; gold has not been read', flush=True)
        status['status'] = 'completed'
    except BaseException as exc:
        status.update(status='failed', error=str(exc))
        raise
    finally:
        try:
            status['cleanup'] = stop(server_logs)
        finally:
            (a.run_dir/'eval_workflow_status.json').write_text(json.dumps(status, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

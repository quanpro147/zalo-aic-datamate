"""End-to-end smoke test without GPU, model weights or competition data.

python scripts/smoke_test.py [--out smoke_out]

Writes synthetic shops, runs the agent on them with the mock language model and checks that the output is a
complete, valid submission. It tests the plumbing (loading, agent loop, sandbox, writer), not answer quality.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'khoa' / 'validation'))
from synthetic_shops import write_mock_split

QUESTIONS = 20
POLICY = ['--code_vote', '--code_vote_k', '3', '--code_vote_min', '2', '--code_vote_zero_min', '3',
          '--code_vote_strategy', 'chase', '--code_vote_min_families', '2', '--max_retries', '2', '--no_verifier']


def read_ids(path: Path) -> list[str]:
    return [json.loads(line)['id'] for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT / 'smoke_out')
    out = parser.parse_args().out.resolve()
    split, submission = out / 'data', out / 'result' / 'submission.jsonl'
    if submission.exists():
        raise SystemExit(f'{submission} already exists: choose another --out')
    write_mock_split(split, QUESTIONS)
    subprocess.run([sys.executable, str(ROOT / 'khoa' / 'run.py'), '--split_dir', str(split), '--out', str(submission),
                    '--backend', 'mock', '--concurrency', '2', *POLICY], check=True)
    if sorted(read_ids(submission)) != sorted(read_ids(split / 'questions.jsonl')):
        raise SystemExit('FAILED: submission does not cover every question exactly once')
    print(f'OK: {QUESTIONS} questions answered or abstained -> {submission}')


if __name__ == '__main__':
    main()

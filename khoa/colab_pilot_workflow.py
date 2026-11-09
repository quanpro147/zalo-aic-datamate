"""Run validation baseline then train candidate generation under one 9B server.

The validation residual uses the production full flow. The train pilot uses
--code_only so every source question attempts all three code-vote families.
Servers are restored by the notebook and started/stopped exactly once here.
"""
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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def split_hashes(split: Path) -> dict[str, str]:
    # Hash inference inputs only. Gold is deliberately untouched until the
    # notebook's post-inference analyze_pilot_run step.
    return {name: sha256(split / name) for name in (
        "questions.jsonl", "rulebook.md", "calendar.csv"
    )}


def source_hashes(root: Path) -> dict[str, str]:
    names = [
        "run.py", "start_servers.py", "runtime_profiles.py", "prepare_submission.py",
        "evaluate.py", "colab_pilot_workflow.py",
    ]
    names += sorted(str(path.relative_to(root)) for path in (root / "datamate").glob("*.py"))
    return {name: sha256(root / name) for name in names}


def run_logged(command: list[str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write("$ " + repr(command) + "\n")
        log.flush()
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        assert process.stdout is not None
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
            log.flush()
        code = process.wait()
    if code:
        raise subprocess.CalledProcessError(code, command)


def question_count(split: Path) -> int:
    return sum(bool(line.strip()) for line in (split / "questions.jsonl").read_text(
        encoding="utf-8-sig"
    ).splitlines())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--validation_split", required=True, type=Path)
    parser.add_argument("--train_split", required=True, type=Path)
    parser.add_argument("--data_dir", required=True, type=Path)
    parser.add_argument("--run_dir", required=True, type=Path)
    parser.add_argument("--coder_model", required=True, type=Path)
    parser.add_argument("--profile", choices=["g4_coder"], default="g4_coder")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--validation_questions", type=int, default=460)
    parser.add_argument("--train_questions", type=int, default=300)
    parser.add_argument("--total_budget", type=float, default=25200,
                        help="Shared inference ceiling in seconds; actual billing follows wall time used")
    parser.add_argument("--time_budget", type=float, default=360)
    parser.add_argument("--max_retries", type=int, default=2)
    parser.add_argument("--code_vote_repair_cap", type=float, default=90)
    args = parser.parse_args()
    if args.workers is not None and args.workers < 1:
        parser.error("--workers must be positive")
    if not 0 <= args.max_retries <= 2:
        parser.error("--max_retries must be in 0..2")
    if not 10 <= args.code_vote_repair_cap <= 300:
        parser.error("--code_vote_repair_cap must be in 10..300")

    root = Path(__file__).resolve().parent
    validation_split = args.validation_split.resolve()
    train_split = args.train_split.resolve()
    data_dir = args.data_dir.resolve()
    run_dir = args.run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    profile = PROFILES[args.profile]
    workers = args.workers or profile["workers"]
    counts = {
        "validation": question_count(validation_split),
        "train": question_count(train_split),
    }
    expected = {"validation": args.validation_questions, "train": args.train_questions}
    if counts != expected:
        raise ValueError(f"Question counts differ: expected={expected}, actual={counts}")
    for name, split in (("validation", validation_split), ("train", train_split)):
        if not (split / "answers.jsonl").exists():
            raise ValueError(f"Diagnostic split requires answers.jsonl: {name} {split}")

    config = {
        "version": "pilot-workflow-v1",
        "profile": args.profile,
        "profile_settings": profile,
        "workers": workers,
        "counts": counts,
        "validation_split": str(validation_split),
        "train_split": str(train_split),
        "data_dir": str(data_dir),
        "model": str(args.coder_model.resolve()),
        "max_retries": args.max_retries,
        "time_budget": args.time_budget,
        "total_budget": args.total_budget,
        "code_vote_repair_cap": args.code_vote_repair_cap,
        "validation_mode": "full flow",
        "train_mode": "code_only",
        "agent_config": {
            "code_vote_k": 3, "code_vote_min": 2, "code_vote_zero_min": 3,
            "code_vote_strategy": "chase", "code_vote_min_families": 2,
            "no_verifier": True, "parallel_slots": True,
        },
        "split_hashes": {
            "validation": split_hashes(validation_split),
            "train": split_hashes(train_split),
        },
        "source_hashes": source_hashes(root),
        "inference_reads_gold": False,
    }
    snapshot_path = run_dir / "pilot_run_snapshot.json"
    if snapshot_path.exists():
        previous = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if previous != config:
            raise ValueError("Resume source/config mismatch; use a new run directory")
    else:
        snapshot_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    server_logs = run_dir / "server_logs"
    start_command = [
        sys.executable, str(root / "start_servers.py"), "--profile", args.profile, "--offline",
        "--coder_model", str(args.coder_model),
        "--coder_gpu_memory", str(profile["coder_gpu_memory"]),
        "--verifier_gpu_memory", str(profile["verifier_gpu_memory"]),
        "--coder_pool_gib", str(profile["coder_pool_gib"]),
        "--verifier_pool_gib", str(profile["verifier_pool_gib"]),
        "--max_model_len", str(profile["max_model_len"]),
        "--max_num_seqs", str(profile["max_num_seqs"]),
        "--coder_max_num_batched_tokens", str(profile["coder_max_num_batched_tokens"]),
        "--verifier_max_num_batched_tokens", str(profile["verifier_max_num_batched_tokens"]),
        "--startup_reserve_mib", str(profile["startup_reserve_mib"]),
        "--runtime_reserve_mib", str(profile["runtime_reserve_mib"]),
        "--warmup_concurrency", str(profile["warmup_concurrency"]),
        "--warmup_prompt_chars", str(profile["warmup_prompt_chars"]),
        "--coder_kv_gib", str(profile["coder_kv_gib"]),
        "--verifier_kv_gib", str(profile["verifier_kv_gib"]),
        "--log_dir", str(server_logs), "--coder_only", "--code_vote", "--chase_vote",
    ]
    common_agent_args = [
        "--max_retries", str(args.max_retries),
        "--time_budget", str(args.time_budget),
        "--code_vote", "--code_vote_k", "3", "--code_vote_min", "2",
        "--code_vote_zero_min", "3", "--code_vote_strategy", "chase",
        "--code_vote_min_families", "2", "--code_vote_repair_cap", str(args.code_vote_repair_cap),
        "--no_verifier", "--repair_policy", "fallback", "--fast_disagree", "code",
    ]

    status = {
        "status": "running", "counts": counts, "profile": args.profile,
        "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "phases": {},
    }
    workflow_started = time.monotonic()
    servers_started = False
    inference_deadline: float | None = None

    def run_phase(name: str, split: Path, code_only: bool) -> None:
        nonlocal inference_deadline
        phase_dir = run_dir / name
        phase_dir.mkdir(parents=True, exist_ok=True)
        working = phase_dir / "working_submission.jsonl"
        final = phase_dir / "submission.jsonl"
        phase_status = phase_dir / "run_status.json"
        started = time.monotonic()
        if not phase_status.exists():
            assert inference_deadline is not None
            remaining = inference_deadline - time.monotonic()
            if remaining < 60:
                raise TimeoutError(
                    f"Shared inference budget exhausted before {name}; resume this run in a new G4 session"
                )
            command = [
                sys.executable, str(root / "run.py"), "--split_dir", str(split),
                "--data_dir", str(data_dir), "--out", str(working),
                "--concurrency", str(workers), "--model_max_inflight", str(workers),
                "--total_budget", str(remaining), *common_agent_args,
            ]
            if code_only:
                command.append("--code_only")
            if working.exists():
                command.append("--resume")
            run_logged(command, phase_dir / "inference.log")
        receipt = prepare(split / "questions.jsonl", working, final, counts[name])
        status["phases"][name] = {
            "mode": "code_only" if code_only else "full_flow",
            "seconds_this_invocation": round(time.monotonic() - started, 3),
            "submission_manifest": receipt,
        }
        print(f"[{len(status['phases'])}/2] {name} inference complete: {receipt['types']}", flush=True)

    try:
        phases_complete = all((run_dir / name / "run_status.json").exists() for name in counts)
        if not phases_complete:
            # start_servers may launch a process and then fail during warmup; mark
            # ownership before the call so finally still attempts PID cleanup.
            servers_started = True
            run_logged(start_command, run_dir / "start_servers.log")
            # Warmup in start_servers and precache in the notebook already exercise
            # model JSON and sandbox preparation. Skip a duplicate inference smoke.
            inference_deadline = time.monotonic() + args.total_budget
        else:
            inference_deadline = time.monotonic() + args.total_budget
        run_phase("validation", validation_split, code_only=False)
        run_phase("train", train_split, code_only=True)
        status["status"] = "completed"
    except BaseException as exc:
        status.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if servers_started:
            try:
                status["server_cleanup"] = stop(server_logs)
            except BaseException as exc:
                status["server_cleanup_error"] = f"{type(exc).__name__}: {exc}"
        else:
            status["server_cleanup"] = {"status": "not_started_in_this_invocation"}
        status["workflow_seconds"] = round(time.monotonic() - workflow_started, 3)
        status["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (run_dir / "pilot_workflow_status.json").write_text(
            json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    main()

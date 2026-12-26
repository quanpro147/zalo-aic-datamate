"""Run the frozen c0414 inference policy on Private Test V2 in Colab."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import traceback
from zoneinfo import ZoneInfo


CODE = Path(__file__).resolve().parent
TRAIN_RUN = "round4_molab_20261115_from0160"
ADAPTER = "checkpoint-0414"
SELECTOR = "selector4b_20261110_180828_112799"
CODER_REVISION = "c202236235762e1c871ad0ccb60c8ee5ba337b9a"
SELECTOR_REVISION = "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a"
EXPECTED_QUESTIONS = 500
WORKERS = 4
SPLIT_FILES = ("questions.jsonl", "rulebook.md", "calendar.csv")


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def save_json(path: Path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def inspect_split(root: Path, override: Path | None = None):
    if override is None:
        candidates = [root / base / "private_test_v2"
                      for base in ("data_raw", "raw_dataset", "raw_datasets", "")]
        candidates += [path / "private_test_v2" for path in candidates]
    else:
        candidates = [override]
    matches = {path.resolve() for path in candidates
               if all((path / name).is_file() for name in SPLIT_FILES) and (path / "data").is_dir()}
    if len(matches) != 1:
        raise ValueError(f"Expected one extracted private_test_v2 split. Found {sorted(map(str, matches))}. "
                         f"Set PRIVATE_TEST_V2_DIR to its exact Drive path. Checked: {candidates}")
    split = matches.pop()
    if (split / "answers.jsonl").exists():
        raise ValueError(f"Select an unlabeled evaluation split: {split}")
    rows = read_rows(split / "questions.jsonl")
    ids = [row["id"] for row in rows]
    if len(ids) != EXPECTED_QUESTIONS or len(set(ids)) != len(ids):
        raise ValueError(f"Expected {EXPECTED_QUESTIONS} unique IDs, got {len(set(ids))}/{len(ids)}")
    businesses = sorted({row["business_id"] for row in rows})
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in (*ids, *businesses)):
        raise ValueError("Invalid question or business ID")
    missing = [name for name in businesses if not (split / "data" / name).is_dir()]
    if missing:
        raise FileNotFoundError(f"Missing business folders in {split / 'data'}: {missing}")
    return split, ids, businesses


def validate_existing(path, ids):
    marker = path.with_name("submission_manifest.json")
    if not path.is_file() or not marker.is_file():
        return False
    receipt = read_json(marker)
    if (receipt["questions"] != len(ids) or receipt["submission_sha256"] != sha(path)
            or [row["id"] for row in read_rows(path)] != ids):
        raise ValueError(f"Existing submission is inconsistent: {path}")
    return True


def require_free_model_ports():
    for port in (8000, 8001):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Port {port} is busy. Resume in a fresh Colab runtime.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--split-dir", type=Path)
    parser.add_argument("--resume-run", default="")
    parser.add_argument("--inspect-only", action="store_true", help="Inspect the split without a GPU")
    args = parser.parse_args()
    root = args.root.resolve()
    split, ids, businesses = inspect_split(root, args.split_dir)
    print(f"Private v2: {len(ids)} questions across {len(businesses)} businesses | {split}", flush=True)
    if args.inspect_only:
        return

    bundle = read_json(CODE / "PRIVATE_V2_UPLOAD_MANIFEST.json")
    for name, expected in bundle["code_sha256"].items():
        if sha(CODE / name) != expected:
            raise ValueError(f"Code bundle hash mismatch: {name}. Upload the complete bundle again.")

    results = root / "khoa/results"
    train_run = results / TRAIN_RUN
    adapter = train_run / ADAPTER
    verifier = results / SELECTOR / "verifier/adapter_final"
    train_cfg = read_json(train_run / "train_config.json")
    state = read_json(adapter / "checkpoint_state.json")
    if train_cfg["revision"] != CODER_REVISION or state["global_step"] != 414 or state["config"] != train_cfg:
        raise ValueError("Expected the verified c0414 checkpoint and its matching train_config.json")
    adapter_files = [folder / name for folder in (adapter, verifier)
                     for name in ("adapter_config.json", "adapter_model.safetensors")]
    for path in adapter_files:
        if not path.is_file():
            raise FileNotFoundError(f"Missing trained adapter on Drive: {path}")
    assets = root.parent / "ZAIC_assets"
    if not assets.is_dir():
        raise FileNotFoundError(f"Missing reusable Colab assets: {assets}")
    gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total",
                                   "--format=csv,noheader,nounits"], text=True).splitlines()[0]
    gpu_name, gpu_memory = gpu.rsplit(",", 1)
    if "A100" not in gpu_name or int(gpu_memory) < 38000:
        raise RuntimeError(f"Select an A100 runtime. Current GPU: {gpu}")
    print(f"GPU {gpu} MiB | a10040 profile | {WORKERS} workers", flush=True)

    prefix = "private_test_v2_c0414_"
    if args.resume_run:
        if not re.fullmatch(prefix + r"[0-9]{8}_[0-9]{6}_[0-9]{6}", args.resume_run):
            raise ValueError("RESUME_RUN_NAME must be the printed private_test_v2_c0414_... folder name")
        run = results / args.resume_run
        if not run.is_dir():
            raise FileNotFoundError(run)
    else:
        run = results / (prefix + datetime.now(ZoneInfo("Asia/Bangkok")).strftime("%Y%m%d_%H%M%S_%f"))
        run.mkdir(parents=True, exist_ok=False)
    print(f"RESUME_RUN_NAME = {run.name}", flush=True)

    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    local = Path("/content/private_test_v2_runs") / run.name
    local.mkdir(parents=True, exist_ok=True)
    env.update(PYTHONNOUSERSITE="1", PYTHONUNBUFFERED="1", TOKENIZERS_PARALLELISM="false",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               NUMEXPR_NUM_THREADS="1", DATAMATE_SQL_THREADS="2",
               DATAMATE_CACHE=str(local / "cache"))

    def logged(name, python, *command):
        argv = list(map(str, (python, *command)))
        with (run / f"{name}.log").open("a", encoding="utf-8") as log:
            log.write("$ " + repr(argv) + "\n")
            log.flush()
            with subprocess.Popen(argv, cwd=CODE, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1) as process:
                for line in process.stdout:
                    print(line, end="", flush=True)
                    log.write(line)
                    log.flush()
                if process.wait():
                    raise subprocess.CalledProcessError(process.returncode, argv)

    def setup_merge_python(include_workflow_deps=False):
        python = Path("/content/zaic_private_v2_merge_env/bin/python")
        if not python.exists():
            logged("create_merge_env", sys.executable, "-m", "venv", "--without-pip",
                   "--system-site-packages", python.parent.parent)
        requirements = ["-r", CODE / "requirements-train.txt"]
        if include_workflow_deps:
            requirements += ["-r", CODE / "requirements.txt"]
        logged("install_merge", python, "-m", "pip", "install", "--progress-bar", "off", *requirements)
        return python

    setup_state = run / "setup_state.json"
    base_submission = run / "submission.jsonl"
    selector_dir = run / "selector4b"
    merged_submission = selector_dir / "merged/submission_selector_t950/submission.jsonl"
    provenance_path = run / "private_v2_run.json"
    project_python = None
    try:
        provenance = {
            "split": str(split), "input_sha256": {name: sha(split / name) for name in SPLIT_FILES},
            "businesses": businesses, "questions": len(ids), "gpu_profile": "a10040",
            "train_config_sha256": sha(train_run / "train_config.json"),
            "adapters": {str(path.relative_to(results)): sha(path) for path in adapter_files},
            "bundle_sha256": sha(CODE / "PRIVATE_V2_UPLOAD_MANIFEST.json"),
            "selector_threshold": 0.95, "selector_revision": SELECTOR_REVISION,
        }
        if provenance_path.exists() and read_json(provenance_path) != provenance:
            raise ValueError("Resume input, adapter or code changed. Start a new run.")
        if not provenance_path.exists():
            save_json(provenance_path, provenance)
        if validate_existing(merged_submission, ids):
            print(f"[4/4] Submission ready: {merged_submission}", flush=True)
            return

        merge_python = None
        if not validate_existing(base_submission, ids):
            print("[1/4] Restore runtime and stage private v2 data", flush=True)
            require_free_model_ports()
            logged("restore_assets", sys.executable, CODE / "setup_colab.py", "restore",
                   "--assets_dir", assets, "--state_file", setup_state, "--coder_only", "--profile", "a10040")
            setup = read_json(setup_state)
            project_python = setup["python"]
            if setup["model_revisions"]["coder"] != CODER_REVISION:
                raise ValueError("Restored base 9B revision differs from c0414")
            env.update(setup["environment_variables"])
            local_split = local / "split"
            local_split.mkdir(exist_ok=True)
            for name in SPLIT_FILES:
                shutil.copy2(split / name, local_split / name)
            tables = local / "data"
            logged("stage_data", sys.executable, CODE / "tools/stage_business_data.py",
                   "--source", split / "data", "--destination", tables,
                   "--businesses_json", json.dumps(businesses), "--workers", WORKERS)
            staged_hashes = {path.relative_to(tables).as_posix(): sha(path)
                             for path in sorted(tables.rglob("*")) if path.is_file()}
            tables_receipt = run / "tables_sha256.json"
            if tables_receipt.exists() and read_json(tables_receipt) != staged_hashes:
                raise ValueError("Resume would use different business tables. Start a new run.")
            save_json(tables_receipt, staged_hashes)
            logged("precache", project_python, CODE / "precache.py", "--data_dir", tables,
                   "--workers", WORKERS, "--only", *businesses, "--report", "--execution_check")
            merge_python = setup_merge_python()
            merged_model = local / "merged_9b"
            logged("merge_9b", merge_python, CODE / "tools/merge_pilot_lora.py",
                   "--training_run", train_run, "--adapter_subdir", ADAPTER,
                   "--base_model", setup["models"]["coder"], "--output", merged_model,
                   "--receipt", run / "merge_receipt.json")
            print(f"[2/4] Run 9B on {len(ids)} questions", flush=True)
            logged("workflow_9b", project_python, CODE / "colab_public_workflow.py",
                   "--split_dir", local_split, "--data_dir", tables, "--run_dir", run,
                   "--coder_model", merged_model, "--profile", "a10040", "--lora_eval_profile",
                   "--workers", WORKERS, "--expected_questions", len(ids), "--total_budget", 14400,
                   "--stop_on_budget", "--time_budget", 360, "--max_retries", 2,
                   "--repair_policy", "fallback", "--fast_disagree", "code", "--code_vote",
                   "--code_vote_k", 3, "--code_vote_min", 2, "--code_vote_zero_min", 3,
                   "--code_vote_strategy", "chase", "--code_vote_min_families", 2,
                   "--code_vote_repair_cap", 90, "--no_verifier")
        if not validate_existing(base_submission, ids):
            raise RuntimeError("9B has not produced a complete validated file")
        status = read_json(run / "run_status.json")
        if status.get("business_init_errors"):
            raise RuntimeError(f"Business initialization failed in 9B; inspect {run / 'inference.log'}")
        print(f"9B: {base_submission} | question errors: {status.get('question_errors', 0)}", flush=True)

        print("[3/4] Score 9B abstentions with 4B at 0.95", flush=True)
        selector_dir.mkdir(exist_ok=True)
        items = selector_dir / "abstain_items.jsonl"
        scores = selector_dir / "scores.jsonl"
        if project_python is None:
            merge_python = setup_merge_python(include_workflow_deps=True)
        verifier_workflow_python = project_python or merge_python
        logged("selector_items", verifier_workflow_python, CODE / "tools/selector_public_items.py",
               "--run_dir", run, "--out", items)
        if items.stat().st_size:
            require_free_model_ports()
            if merge_python is None:
                merge_python = setup_merge_python()
            selector_model = Path("/content/zaic_private_v2_qwen35_4b")
            logged("selector_download", merge_python, CODE / "setup_colab.py", "fetch-model",
                   "--repo", "Qwen/Qwen3.5-4B", "--revision", SELECTOR_REVISION, "--dest", selector_model)
            logged("selector_score", merge_python, CODE / "selector4b.py", "score", "--items", items,
                   "--model", selector_model, "--adapter", verifier, "--out", scores)
        else:
            scores.write_text("", encoding="utf-8")
        threshold = selector_dir / "threshold.json"
        save_json(threshold, {"threshold": 0.95, "revision_4b": SELECTOR_REVISION})
        logged("selector_merge", verifier_workflow_python, CODE / "selector4b.py", "merge",
               "--base", base_submission, "--scores", scores, "--calibration", threshold,
               "--questions", split / "questions.jsonl", "--out_dir", selector_dir / "merged",
               "--extra_thresholds")
        if not validate_existing(merged_submission, ids):
            raise RuntimeError("4B merge did not produce a validated submission")
        print(f"[4/4] Submission ready: {merged_submission}", flush=True)
    except BaseException:
        (run / "notebook_failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"RESUME_RUN_NAME = {run.name} | see {run / 'notebook_failure.txt'}", flush=True)
        raise
    finally:
        if project_python and setup_state.exists():
            try:
                logged("save_compiled", project_python, CODE / "setup_colab.py",
                       "save-compiled", "--state_file", setup_state)
            except Exception as exc:
                print(f"Could not save compile cache: {exc}", flush=True)


if __name__ == "__main__":
    main()

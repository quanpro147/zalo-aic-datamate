"""Score the two pilot phases and merge validation residual with direct answers."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluate import evaluate, matches, read_jsonl  # noqa: E402
from prepare_submission import prepare  # noqa: E402


def logs_by_id(directory: Path) -> dict[str, dict]:
    logs = {}
    for path in (directory / "logs").glob("*.json"):
        row = json.loads(path.read_text(encoding="utf-8"))
        qid = row.get("id") or (row.get("question") or {}).get("id") or path.stem
        logs[qid] = row
    return logs


def score_phase(name: str, phase_dir: Path, split: Path) -> dict:
    questions = read_jsonl(split / "questions.jsonl")
    gold_rows = read_jsonl(split / "answers.jsonl")
    predictions = read_jsonl(phase_dir / "submission.jsonl")
    gold = {row["id"]: row for row in gold_rows}
    prediction_by_id = {row["id"]: row for row in predictions}
    logs = logs_by_id(phase_dir)
    if set(gold) != set(prediction_by_id) or set(gold) != set(logs):
        raise ValueError(
            f"{name} ID mismatch: gold={len(gold)} predictions={len(prediction_by_id)} logs={len(logs)}"
        )
    metrics = evaluate(gold_rows, predictions, questions)
    paths: dict[str, Counter] = {}
    families: dict[str, Counter] = {}
    oracle = Counter()
    final_outcomes = Counter()
    for index, question in enumerate(questions, 1):
        qid = question["id"]
        prediction = prediction_by_id[qid]
        log = logs[qid]
        outcome = (
            "abstain" if prediction.get("type") == "abstain"
            else "correct" if matches(prediction, gold[qid]) else "wrong"
        )
        final_outcomes[outcome] += 1
        paths.setdefault(log.get("path", "missing"), Counter())[outcome] += 1
        record = log.get("code_vote") or {}
        programs = record.get("programs") or []
        if programs:
            oracle["questions"] += 1
            valid = [program for program in programs if program.get("answer")]
            if any(matches(program["answer"], gold[qid]) for program in valid):
                oracle["at_least_one_correct"] += 1
            else:
                oracle["none_correct"] += 1
            for program in programs:
                family = program.get("route_family", "unknown")
                counts = families.setdefault(family, Counter())
                counts["slots"] += 1
                if program.get("answer"):
                    counts["executed"] += 1
                    counts["correct" if matches(program["answer"], gold[qid]) else "wrong"] += 1
                else:
                    counts["no_answer"] += 1
        if index % 50 == 0 or index == len(questions):
            print(f"[{index}/{len(questions)}] analyzed {name}", flush=True)
    return {
        "questions": len(questions),
        "metrics": metrics,
        "final_outcomes": dict(final_outcomes),
        "paths": {key: dict(value) for key, value in sorted(paths.items())},
        "code_oracle": dict(oracle),
        "route_families": {key: dict(value) for key, value in sorted(families.items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run_dir", required=True, type=Path)
    parser.add_argument("--validation_residual", required=True, type=Path)
    parser.add_argument("--train_pool", required=True, type=Path)
    parser.add_argument("--validation_full", required=True, type=Path)
    parser.add_argument("--validation_direct", required=True, type=Path)
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    analysis_dir = run_dir / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)

    validation = score_phase("validation", run_dir / "validation", args.validation_residual)
    train = score_phase("train", run_dir / "train", args.train_pool)

    residual_predictions = read_jsonl(run_dir / "validation" / "submission.jsonl")
    direct_predictions = read_jsonl(args.validation_direct)
    combined = residual_predictions + direct_predictions
    combined_working = analysis_dir / "validation_full631_working.jsonl"
    combined_working.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in combined), encoding="utf-8"
    )
    combined_submission = analysis_dir / "validation_full631_submission.jsonl"
    receipt = prepare(
        args.validation_full / "questions.jsonl", combined_working, combined_submission, 631
    )
    full_evaluation = evaluate(
        read_jsonl(args.validation_full / "answers.jsonl"),
        read_jsonl(combined_submission),
        read_jsonl(args.validation_full / "questions.jsonl"),
    )
    (analysis_dir / "validation_full631_evaluation.json").write_text(
        json.dumps(full_evaluation, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report = {
        "version": "pilot760-analysis-v1",
        "run_dir": str(run_dir),
        "validation_residual": validation,
        "validation_full631": {
            "direct_predictions": len(direct_predictions),
            "residual_predictions": len(residual_predictions),
            "submission_manifest": receipt,
            "metrics": full_evaluation["metrics"],
        },
        "train_pool300": train,
        "notes": [
            "Validation residual uses the production full flow.",
            "Train pool uses code_only; its final PA is diagnostic, while candidate oracle/family outcomes drive record filtering.",
            "Gold is read only by this post-inference analysis.",
        ],
    }
    (analysis_dir / "pilot760_analysis.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "validation_residual": validation["metrics"]["metrics"]["all"],
        "validation_full631": full_evaluation["metrics"]["all"],
        "train_pool300": train["metrics"]["metrics"]["all"],
        "train_code_oracle": train["code_oracle"],
        "output": str(analysis_dir / "pilot760_analysis.json"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

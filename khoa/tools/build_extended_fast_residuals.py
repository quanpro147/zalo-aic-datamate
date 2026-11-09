"""Route deterministic extended_fast answers and write model-only residual splits.

Selection is completed for every requested split before any answers.jsonl is
opened. Gold is then used only to audit deterministic predictions and copied to
the residual split for offline evaluation. The locked test split is not included
by default.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from datamate.candidate_metrics import propose_all  # noqa: E402
from datamate.loader import load_business  # noqa: E402
from datamate.semantic import build_views  # noqa: E402
from datamate.shorthand import expand_shorthand  # noqa: E402
from evaluate import matches, read_jsonl, validate_prediction  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def json_safe(value):
    """Keep audit evidence readable without changing submission predictions."""
    try:
        json.dumps(value, ensure_ascii=False, allow_nan=False)
        return value
    except (TypeError, ValueError):
        if isinstance(value, dict):
            return {str(key): json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_safe(item) for item in value]
        return str(value)


def route_splits(split_root: Path, data_dir: Path, split_names: list[str]) -> tuple[dict, int]:
    """Route all questions without opening any answers files."""
    routed: dict[str, dict] = {}
    total = sum(len(read_jsonl(split_root / name / "questions.jsonl")) for name in split_names)
    processed = 0
    for split_name in split_names:
        split_dir = split_root / split_name
        questions = read_jsonl(split_dir / "questions.jsonl")
        rulebook = (split_dir / "rulebook.md").read_text(encoding="utf-8-sig")
        calendar = pd.read_csv(split_dir / "calendar.csv")
        grouped: dict[str, list[dict]] = defaultdict(list)
        for question in questions:
            grouped[question["business_id"]].append(question)
        selected: list[dict] = []
        residual: list[dict] = []
        for business_id, items in sorted(grouped.items()):
            tables, meta = load_business(data_dir / business_id)
            views = build_views(tables, meta)
            for question in items:
                expanded = {**question, "question": expand_shorthand(question["question"])}
                candidate, rejections = propose_all(
                    expanded, views, tables, rulebook, calendar, meta.get("readme", "")
                )
                if candidate is not None and candidate[1].get("release_direct"):
                    prediction, evidence = candidate
                    if not validate_prediction(prediction):
                        raise ValueError(f"Invalid direct prediction for {question['id']}: {prediction!r}")
                    selected.append({
                        "id": question["id"],
                        "business_id": business_id,
                        "question": question["question"],
                        "as_of_date": question["as_of_date"],
                        "prediction": prediction,
                        "metric": evidence.get("metric"),
                        "evidence": json_safe(evidence),
                        "question_expanded": expanded["question"] if expanded["question"] != question["question"] else None,
                        "rejections_before_match": json_safe(rejections),
                    })
                else:
                    residual.append(question)
                processed += 1
                if processed % 25 == 0 or processed == total:
                    print(
                        f"[{processed}/{total}] routed; split={split_name}; "
                        f"extended_fast={len(selected)} residual={len(residual)}",
                        flush=True,
                    )
        routed[split_name] = {
            "split_dir": split_dir,
            "questions": questions,
            "selected": selected,
            "residual": residual,
        }
    return routed, total


def build(args: argparse.Namespace) -> dict:
    split_root = args.split_root.resolve()
    data_dir = args.data_dir.resolve()
    out = args.out.resolve()
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite: {out}")
    if "test" in args.splits and not args.allow_test:
        raise ValueError("The internal test split is locked; pass --allow_test only after model selection")

    # Gold-separation invariant: route every split before opening any answers.
    routed, total = route_splits(split_root, data_dir, args.splits)
    gold_by_split: dict[str, dict[str, dict]] = {}
    for split_name in args.splits:
        answers = read_jsonl(routed[split_name]["split_dir"] / "answers.jsonl")
        gold_by_split[split_name] = {row["id"]: row for row in answers}

    out.mkdir(parents=True)
    summary: dict[str, dict] = {}
    for split_name in args.splits:
        source_dir: Path = routed[split_name]["split_dir"]
        split_out = out / split_name
        residual_out = split_out / "residual"
        residual_out.mkdir(parents=True)
        questions: list[dict] = routed[split_name]["questions"]
        selected: list[dict] = routed[split_name]["selected"]
        residual: list[dict] = routed[split_name]["residual"]
        gold = gold_by_split[split_name]

        question_order = {row["id"]: index for index, row in enumerate(questions)}
        selected.sort(key=lambda row: question_order[row["id"]])
        residual.sort(key=lambda row: question_order[row["id"]])
        audit_rows = []
        direct_predictions = []
        for row in selected:
            correct = matches(row["prediction"], gold[row["id"]])
            audit_rows.append({**row, "gold": gold[row["id"]], "correct": correct})
            direct_predictions.append({"id": row["id"], **row["prediction"]})
        residual_answers = [gold[row["id"]] for row in residual]

        write_jsonl(split_out / "extended_fast_predictions.jsonl", direct_predictions)
        (split_out / "extended_fast_audit.json").write_text(
            json.dumps(audit_rows, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        write_jsonl(residual_out / "questions.jsonl", residual)
        write_jsonl(residual_out / "answers.jsonl", residual_answers)
        for filename in ("rulebook.md", "calendar.csv"):
            shutil.copy2(source_dir / filename, residual_out / filename)

        correct_count = sum(row["correct"] for row in audit_rows)
        wrong_count = len(audit_rows) - correct_count
        type_stats: dict[str, Counter] = defaultdict(Counter)
        metric_stats: dict[str, Counter] = defaultdict(Counter)
        business_stats: dict[str, Counter] = defaultdict(Counter)
        for row in audit_rows:
            outcome = "correct" if row["correct"] else "wrong"
            type_stats[gold[row["id"]]["type"]][outcome] += 1
            metric_stats[str(row.get("metric") or "<unknown>")][outcome] += 1
            business_stats[row["business_id"]][outcome] += 1

        split_summary = {
            "source_split": str(source_dir),
            "source_questions": len(questions),
            "extended_fast": len(selected),
            "residual": len(residual),
            "correct": correct_count,
            "wrong": wrong_count,
            "precision": correct_count / len(selected) if selected else None,
            "pa_contribution_over_source": (correct_count - wrong_count) / len(questions),
            "selection_gold_read": False,
            "audit_gold_read_after_selection": True,
            "model_calls": 0,
            "by_gold_type": {key: dict(value) for key, value in sorted(type_stats.items())},
            "by_metric": {key: dict(value) for key, value in sorted(metric_stats.items())},
            "by_business": {key: dict(value) for key, value in sorted(business_stats.items())},
            "source_hashes": {
                filename: sha256(source_dir / filename)
                for filename in ("questions.jsonl", "answers.jsonl", "rulebook.md", "calendar.csv")
            },
            "artifacts": {
                "extended_fast_predictions": {
                    "path": "extended_fast_predictions.jsonl",
                    "sha256": sha256(split_out / "extended_fast_predictions.jsonl"),
                },
                "extended_fast_audit": {
                    "path": "extended_fast_audit.json",
                    "sha256": sha256(split_out / "extended_fast_audit.json"),
                },
                "residual_questions": {
                    "path": "residual/questions.jsonl",
                    "sha256": sha256(residual_out / "questions.jsonl"),
                },
                "residual_answers": {
                    "path": "residual/answers.jsonl",
                    "sha256": sha256(residual_out / "answers.jsonl"),
                },
            },
        }
        (split_out / "manifest.json").write_text(
            json.dumps(split_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        summary[split_name] = split_summary

    manifest = {
        "version": "extended-fast-residuals-v1",
        "purpose": "CPU deterministic answers plus residual splits requiring the model pipeline.",
        "split_root": str(split_root),
        "shared_data_dir": str(data_dir),
        "splits": args.splits,
        "locked_test_processed": "test" in args.splits,
        "total_questions": total,
        "selection": "propose_all after the same expand_shorthand step as Agent.solve; release_direct=true only",
        "gold_policy": "All route decisions completed before any answers.jsonl was opened; gold then used for audit/residual copy.",
        "runtime_source_hashes": {
            path.name: sha256(path) for path in sorted((ROOT / "datamate").glob("*.py"))
        },
        "results": summary,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[{total}/{total}] complete: {out}", flush=True)
    print(json.dumps({
        name: {key: value for key, value in result.items()
               if key in {"source_questions", "extended_fast", "residual", "correct", "wrong", "precision", "pa_contribution_over_source"}}
        for name, result in summary.items()
    }, ensure_ascii=False, indent=2))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split_root", type=Path, default=REPO / "training" / "splits_v1")
    parser.add_argument("--data_dir", type=Path, default=REPO / "data_raw" / "train" / "data")
    parser.add_argument("--out", type=Path, default=REPO / "training" / "extended_fast_v1")
    parser.add_argument("--splits", nargs="+", default=["train", "validation"])
    parser.add_argument("--allow_test", action="store_true")
    args = parser.parse_args()
    build(args)


if __name__ == "__main__":
    main()

"""Build deterministic train/validation/test splits with disjoint businesses.

The assignment balances question count, gold output types, advisory SOP categories,
and source-schema file count. Gold is used only to stratify/evaluate the training
corpus; production inference must never receive answers.jsonl.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import re
import shutil
import sys
import unicodedata


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from datamate.sop import classify  # noqa: E402


def read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding="utf-8-sig") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_no}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            rows.append(row)
    return rows


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def jsonl_text(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def template_key(question: str) -> str:
    """Advisory normalized template used only to report cross-split similarity."""
    text = unicodedata.normalize("NFKD", question.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"\b20\d{2}-\d{1,2}-\d{1,2}\b", "<date>", text)
    text = re.sub(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", "<date>", text)
    text = re.sub(r"\b\d+(?:[.,]\d+)?\b", "<num>", text)
    text = re.sub(r"[^a-z0-9<>]+", " ", text)
    return " ".join(text.split())


def business_features(
    questions: list[dict], answers: dict[str, dict], data_dir: Path
) -> tuple[dict[str, Counter], dict[str, dict]]:
    features: dict[str, Counter] = defaultdict(Counter)
    schema: dict[str, dict] = {}
    grouped: dict[str, list[dict]] = defaultdict(list)
    for question in questions:
        grouped[question["business_id"]].append(question)
        gold = answers[question["id"]]
        category = classify(question["question"])["category"]
        features[question["business_id"]].update(
            {"questions": 1, f"type:{gold['type']}": 1, f"category:{category}": 1}
        )
    for business_id in sorted(grouped):
        directory = data_dir / business_id
        if not directory.is_dir():
            raise FileNotFoundError(f"Missing business data: {directory}")
        files = sorted(path for path in directory.rglob("*") if path.is_file())
        table_files = [path for path in files if path.suffix.lower() in {".csv", ".xlsx", ".xls", ".parquet"}]
        features[business_id]["schema_files"] = len(table_files)
        schema[business_id] = {
            "question_count": len(grouped[business_id]),
            "table_file_count": len(table_files),
            "total_source_bytes": sum(path.stat().st_size for path in files),
            "extensions": dict(sorted(Counter(path.suffix.lower() or "<none>" for path in files).items())),
        }
    return dict(features), schema


def assignment_score(
    assignment: dict[str, list[str]], features: dict[str, Counter], ratios: dict[str, float]
) -> float:
    totals = sum(features.values(), Counter())
    score = 0.0
    for split_name, businesses in assignment.items():
        observed = sum((features[business] for business in businesses), Counter())
        ratio = ratios[split_name]
        for name, total in totals.items():
            target = total * ratio
            delta = observed[name] - target
            if name == "questions":
                weight = 5.0
            elif name == "schema_files":
                weight = 0.5
            elif name.startswith("type:"):
                weight = 3.0
            else:
                weight = 1.0
            score += weight * (delta * delta) / max(target, 1.0)
        if split_name != "train":
            # Evaluation must contain every output type that exists in enough
            # businesses to be represented without violating business isolation.
            for name, total in totals.items():
                if name.startswith("type:") and total and observed[name] == 0:
                    score += 1_000.0
    return score


def search_assignment(
    features: dict[str, Counter], sizes: dict[str, int], seed: int, trials: int
) -> tuple[dict[str, list[str]], float]:
    businesses = sorted(features)
    if sum(sizes.values()) != len(businesses):
        raise ValueError(f"Split sizes {sizes} do not cover {len(businesses)} businesses")
    if any(size <= 0 for size in sizes.values()):
        raise ValueError("Every split must contain at least one business")
    ratios = {name: size / len(businesses) for name, size in sizes.items()}
    order = list(sizes)
    rng = random.Random(seed)
    best: dict[str, list[str]] | None = None
    best_score = math.inf
    progress_every = max(1, trials // 10)
    for trial in range(1, trials + 1):
        shuffled = businesses.copy()
        rng.shuffle(shuffled)
        candidate: dict[str, list[str]] = {}
        offset = 0
        for name in order:
            candidate[name] = sorted(shuffled[offset : offset + sizes[name]])
            offset += sizes[name]
        score = assignment_score(candidate, features, ratios)
        signature = tuple(tuple(candidate[name]) for name in order)
        best_signature = None if best is None else tuple(tuple(best[name]) for name in order)
        if score < best_score or (math.isclose(score, best_score) and signature < best_signature):
            best, best_score = candidate, score
        if trial % progress_every == 0 or trial == trials:
            print(f"[{trial}/{trials}] assignment search; best_score={best_score:.6f}", flush=True)
    assert best is not None
    return best, best_score


def validate_source(questions: list[dict], answer_rows: list[dict]) -> dict[str, dict]:
    question_ids = [row.get("id") for row in questions]
    answer_ids = [row.get("id") for row in answer_rows]
    if len(question_ids) != len(set(question_ids)):
        raise ValueError("Duplicate question IDs in source")
    if len(answer_ids) != len(set(answer_ids)):
        raise ValueError("Duplicate answer IDs in source")
    if set(question_ids) != set(answer_ids):
        raise ValueError("Source question/answer IDs differ")
    required = {"id", "business_id", "question", "as_of_date"}
    for row in questions:
        if not required <= row.keys():
            raise ValueError(f"Question {row.get('id')} misses {sorted(required - row.keys())}")
    return {row["id"]: row for row in answer_rows}


def build(args: argparse.Namespace) -> dict:
    source = args.source.resolve()
    data_dir = args.data_dir.resolve()
    out = args.out.resolve()
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing split directory: {out}")
    questions = read_jsonl(source / "questions.jsonl")
    answer_rows = read_jsonl(source / "answers.jsonl")
    answers = validate_source(questions, answer_rows)
    features, schema = business_features(questions, answers, data_dir)
    sizes = {"train": args.train_businesses, "validation": args.validation_businesses,
             "test": args.test_businesses}
    assignment, score = search_assignment(features, sizes, args.seed, args.trials)

    rows_by_business: dict[str, list[dict]] = defaultdict(list)
    for row in questions:
        rows_by_business[row["business_id"]].append(row)
    source_order = {row["id"]: index for index, row in enumerate(questions)}
    split_ids: dict[str, set[str]] = {}
    written = 0
    for split_name, businesses in assignment.items():
        directory = out / split_name
        directory.mkdir(parents=True)
        selected = sorted(
            (row for business in businesses for row in rows_by_business[business]),
            key=lambda row: source_order[row["id"]],
        )
        selected_answers = [answers[row["id"]] for row in selected]
        (directory / "questions.jsonl").write_text(jsonl_text(selected), encoding="utf-8")
        (directory / "answers.jsonl").write_text(jsonl_text(selected_answers), encoding="utf-8")
        for filename in ("rulebook.md", "calendar.csv"):
            shutil.copy2(source / filename, directory / filename)
        split_ids[split_name] = {row["id"] for row in selected}
        written += len(selected)
        print(f"[{written}/{len(questions)}] wrote {split_name}: {len(selected)} questions", flush=True)

    split_sets = list(split_ids.values())
    overlap_ids = sum(len(left & right) for i, left in enumerate(split_sets) for right in split_sets[i + 1 :])
    business_sets = {name: set(items) for name, items in assignment.items()}
    overlap_businesses = sum(
        len(left & right) for i, left in enumerate(business_sets.values())
        for right in list(business_sets.values())[i + 1 :]
    )
    all_templates: dict[str, set[str]] = defaultdict(set)
    template_counts: dict[str, Counter] = defaultdict(Counter)
    id_to_split = {question_id: name for name, ids in split_ids.items() for question_id in ids}
    for row in questions:
        key = template_key(row["question"])
        split_name = id_to_split[row["id"]]
        all_templates[key].add(split_name)
        template_counts[split_name][key] += 1
    cross_templates = {key for key, names in all_templates.items() if len(names) > 1}

    split_summary: dict[str, dict] = {}
    for split_name, businesses in assignment.items():
        directory = out / split_name
        selected_questions = read_jsonl(directory / "questions.jsonl")
        selected_answers = read_jsonl(directory / "answers.jsonl")
        categories = Counter(classify(row["question"])["category"] for row in selected_questions)
        split_summary[split_name] = {
            "business_count": len(businesses),
            "business_ids": businesses,
            "question_count": len(selected_questions),
            "gold_types": dict(sorted(Counter(row["type"] for row in selected_answers).items())),
            "categories": dict(sorted(categories.items())),
            "schema": {business: schema[business] for business in businesses},
            "normalized_template_count": len(template_counts[split_name]),
            "cross_split_template_count": len(set(template_counts[split_name]) & cross_templates),
            "questions_sha256": sha256(directory / "questions.jsonl"),
            "answers_sha256": sha256(directory / "answers.jsonl"),
            "rulebook_sha256": sha256(directory / "rulebook.md"),
            "calendar_sha256": sha256(directory / "calendar.csv"),
        }
        (directory / "manifest.json").write_text(
            json.dumps(split_summary[split_name], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    manifest = {
        "version": "business-splits-v1",
        "purpose": "Business-disjoint splits for SFT development and offline evaluation.",
        "limitations": [
            "The original 3000 questions and rules were already used during system development; this is not a pristine holdout for the whole agent.",
            "Normalized question templates can recur across businesses; counts are reported rather than claimed absent.",
            "Gold answers are stored for offline training/evaluation only and must never be exposed to inference.",
        ],
        "source": str(source),
        "shared_data_dir": str(data_dir),
        "seed": args.seed,
        "search_trials": args.trials,
        "assignment_score": score,
        "selection": "Random deterministic search balancing question count, gold type, SOP category, and schema file count; business IDs are disjoint.",
        "source_question_count": len(questions),
        "source_business_count": len(features),
        "source_hashes": {
            filename: sha256(source / filename)
            for filename in ("questions.jsonl", "answers.jsonl", "rulebook.md", "calendar.csv")
        },
        "overlap_question_ids": overlap_ids,
        "overlap_business_ids": overlap_businesses,
        "normalized_templates_total": len(all_templates),
        "normalized_templates_crossing_splits": len(cross_templates),
        "splits": split_summary,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if overlap_ids or overlap_businesses or sum(len(ids) for ids in split_ids.values()) != len(questions):
        raise AssertionError("Generated split failed isolation/coverage checks")
    print(f"[{len(questions)}/{len(questions)}] complete: {out}", flush=True)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=REPO / "data_raw" / "train")
    parser.add_argument("--data_dir", type=Path, default=REPO / "data_raw" / "train" / "data")
    parser.add_argument("--out", type=Path, default=REPO / "training" / "splits_v1")
    parser.add_argument("--seed", type=int, default=20261107)
    parser.add_argument("--trials", type=int, default=100_000)
    parser.add_argument("--train_businesses", type=int, default=18)
    parser.add_argument("--validation_businesses", type=int, default=6)
    parser.add_argument("--test_businesses", type=int, default=6)
    args = parser.parse_args()
    manifest = build(args)
    print(json.dumps({
        "assignment_score": manifest["assignment_score"],
        "overlap_question_ids": manifest["overlap_question_ids"],
        "overlap_business_ids": manifest["overlap_business_ids"],
        "splits": {
            name: {key: value for key, value in summary.items()
                   if key in {"business_count", "business_ids", "question_count", "gold_types"}}
            for name, summary in manifest["splits"].items()
        },
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

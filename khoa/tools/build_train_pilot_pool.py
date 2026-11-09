"""Select a deterministic 300-question pilot pool from train residuals.

Selection uses no model outputs. It retains all hard and unanswerable questions,
retains every question in very small SOP categories, then balances output types,
businesses, categories, and normalized question templates. Gold is used only for
the explicit training-pool output-type quotas and is recorded in the manifest.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import sys
import unicodedata
import re


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from datamate.sop import classify  # noqa: E402
from evaluate import read_jsonl  # noqa: E402


TYPE_QUOTAS = {
    "number": 96,
    "percent": 50,
    "list": 45,
    "date": 40,
    "string": 30,
    "unanswerable": 39,
}
RARE_CATEGORY_MAX = 12


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def template_key(question: str) -> str:
    text = unicodedata.normalize("NFKD", question.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"\b20\d{2}-\d{1,2}-\d{1,2}\b", "<date>", text)
    text = re.sub(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", "<date>", text)
    text = re.sub(r"\b\d+(?:[.,]\d+)?\b", "<num>", text)
    text = re.sub(r"[^a-z0-9<>]+", " ", text)
    return " ".join(text.split())


def weighted_targets(capacities: Counter, total: int) -> dict[str, float]:
    """Square-root targets overrepresent small categories without exceeding supply."""
    remaining = set(capacities)
    targets = {name: 0.0 for name in capacities}
    budget = float(total)
    while remaining and budget > 0:
        weights = {name: math.sqrt(capacities[name]) for name in remaining}
        weight_sum = sum(weights.values())
        saturated = [name for name in remaining if budget * weights[name] / weight_sum >= capacities[name]]
        if not saturated:
            for name in remaining:
                targets[name] = budget * weights[name] / weight_sum
            break
        for name in saturated:
            targets[name] = float(capacities[name])
            budget -= capacities[name]
            remaining.remove(name)
    return targets


def selection_score(selected: set[str], records: dict[str, dict], category_targets: dict[str, float]) -> float:
    business_counts = Counter(records[qid]["business_id"] for qid in selected)
    category_counts = Counter(records[qid]["category"] for qid in selected)
    template_counts = Counter(records[qid]["template"] for qid in selected)
    businesses = sorted({record["business_id"] for record in records.values()})
    business_target = len(selected) / len(businesses)
    business_loss = sum((business_counts[name] - business_target) ** 2 / business_target for name in businesses)
    category_loss = sum(
        (category_counts[name] - target) ** 2 / max(target, 1.0)
        for name, target in category_targets.items()
    )
    duplicate_templates = sum(max(0, count - 1) for count in template_counts.values())
    return 4.0 * business_loss + category_loss + 10.0 * duplicate_templates


def choose_pool(records: dict[str, dict], seed: int, trials: int) -> tuple[set[str], set[str], float]:
    available_types = Counter(record["gold_type"] for record in records.values())
    missing = {name: quota for name, quota in TYPE_QUOTAS.items() if available_types[name] < quota}
    if missing:
        raise ValueError(f"Insufficient rows for type quotas: {missing}; available={dict(available_types)}")
    category_supply = Counter(record["category"] for record in records.values())
    mandatory = {
        qid for qid, record in records.items()
        if record["difficulty"] == "hard"
        or record["gold_type"] == "unanswerable"
        or category_supply[record["category"]] <= RARE_CATEGORY_MAX
    }
    mandatory_types = Counter(records[qid]["gold_type"] for qid in mandatory)
    overflow = {name: count for name, count in mandatory_types.items() if count > TYPE_QUOTAS.get(name, 0)}
    if overflow:
        raise ValueError(f"Mandatory policy exceeds quotas: {overflow}")

    rng = random.Random(seed)
    selected = set(mandatory)
    selected_types = Counter(records[qid]["gold_type"] for qid in selected)
    category_targets = weighted_targets(category_supply, sum(TYPE_QUOTAS.values()))
    target_size = sum(TYPE_QUOTAS.values())
    while len(selected) < target_size:
        eligible = [
            qid for qid, record in records.items()
            if qid not in selected and selected_types[record["gold_type"]] < TYPE_QUOTAS[record["gold_type"]]
        ]
        if not eligible:
            raise RuntimeError("No eligible row remains before quotas are filled")
        # Deterministic hashed/random order resolves equal-scoring candidates.
        rng.shuffle(eligible)
        current_score = selection_score(selected, records, category_targets)
        best_id = min(
            eligible,
            key=lambda qid: selection_score(selected | {qid}, records, category_targets) - current_score,
        )
        selected.add(best_id)
        selected_types[records[best_id]["gold_type"]] += 1
        if len(selected) % 25 == 0 or len(selected) == target_size:
            print(f"[{len(selected)}/{target_size}] greedy selection", flush=True)

    if selected_types != Counter(TYPE_QUOTAS):
        raise AssertionError(f"Type quotas not met: {dict(selected_types)}")

    by_type_selected: dict[str, set[str]] = defaultdict(set)
    by_type_unselected: dict[str, set[str]] = defaultdict(set)
    for qid, record in records.items():
        (by_type_selected if qid in selected else by_type_unselected)[record["gold_type"]].add(qid)
    best_score = selection_score(selected, records, category_targets)
    progress_every = max(1, trials // 10)
    for trial in range(1, trials + 1):
        gold_type = rng.choice(sorted(TYPE_QUOTAS))
        removable = tuple(by_type_selected[gold_type] - mandatory)
        addable = tuple(by_type_unselected[gold_type])
        if removable and addable:
            old_id = rng.choice(removable)
            new_id = rng.choice(addable)
            candidate = (selected - {old_id}) | {new_id}
            score = selection_score(candidate, records, category_targets)
            if score < best_score:
                selected = candidate
                best_score = score
                by_type_selected[gold_type].remove(old_id)
                by_type_selected[gold_type].add(new_id)
                by_type_unselected[gold_type].remove(new_id)
                by_type_unselected[gold_type].add(old_id)
        if trial % progress_every == 0 or trial == trials:
            print(f"[{trial}/{trials}] local search; best_score={best_score:.6f}", flush=True)
    return selected, mandatory, best_score


def build(args: argparse.Namespace) -> dict:
    source = args.source.resolve()
    out = args.out.resolve()
    split_root = args.split_root.resolve()
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite: {out}")
    questions = read_jsonl(source / "questions.jsonl")
    answer_rows = read_jsonl(source / "answers.jsonl")
    answers = {row["id"]: row for row in answer_rows}
    if len(answers) != len(answer_rows) or set(answers) != {row["id"] for row in questions}:
        raise ValueError("Residual question/answer IDs are not a one-to-one match")

    records: dict[str, dict] = {}
    category_supply = Counter()
    for index, question in enumerate(questions):
        sop = classify(question["question"])
        record = {
            "id": question["id"],
            "source_index": index,
            "business_id": question["business_id"],
            "gold_type": answers[question["id"]]["type"],
            "category": sop["category"],
            "tags": sop["tags"],
            "difficulty": sop["difficulty"],
            "template": template_key(question["question"]),
        }
        records[question["id"]] = record
        category_supply[record["category"]] += 1

    selected, mandatory, score = choose_pool(records, args.seed, args.trials)
    selected_questions = [row for row in questions if row["id"] in selected]
    selected_answers = [answers[row["id"]] for row in selected_questions]
    selection_rows = []
    for question in selected_questions:
        record = records[question["id"]]
        reasons = []
        if record["difficulty"] == "hard":
            reasons.append("all_hard")
        if record["gold_type"] == "unanswerable":
            reasons.append("all_unanswerable")
        if category_supply[record["category"]] <= RARE_CATEGORY_MAX:
            reasons.append("all_rare_category")
        selection_rows.append({**record, "selection_reasons": reasons or ["balanced_fill"]})

    out.mkdir(parents=True)
    (out / "questions.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected_questions), encoding="utf-8"
    )
    (out / "answers.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected_answers), encoding="utf-8"
    )
    (out / "selection.json").write_text(
        json.dumps(selection_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for filename in ("rulebook.md", "calendar.csv"):
        shutil.copy2(source / filename, out / filename)

    validation_ids = {row["id"] for row in read_jsonl(split_root / "validation" / "questions.jsonl")}
    test_ids = {row["id"] for row in read_jsonl(split_root / "test" / "questions.jsonl")}
    type_counts = Counter(row["type"] for row in selected_answers)
    category_counts = Counter(records[qid]["category"] for qid in selected)
    difficulty_counts = Counter(records[qid]["difficulty"] for qid in selected)
    business_counts = Counter(records[qid]["business_id"] for qid in selected)
    template_counts = Counter(records[qid]["template"] for qid in selected)
    reason_counts = Counter(reason for row in selection_rows for reason in row["selection_reasons"])
    manifest = {
        "version": "train-pilot-pool-v1",
        "purpose": "Source questions for generating and filtering approximately 200 SFT/repair/answerability records.",
        "source": str(source),
        "selection_policy": {
            "model_outputs_read": False,
            "gold_used": "Training gold output type only, for fixed type quotas; answer values never affect selection.",
            "mandatory": "All hard, all unanswerable, and all questions from SOP categories with at most 12 residual rows.",
            "balance": "Exact output quotas; local search balances business, square-root category targets, and normalized-template duplication.",
            "seed": args.seed,
            "local_search_trials": args.trials,
            "score": score,
        },
        "source_count": len(questions),
        "selected_count": len(selected_questions),
        "mandatory_count": len(mandatory),
        "type_quotas": TYPE_QUOTAS,
        "gold_types": dict(sorted(type_counts.items())),
        "categories": dict(sorted(category_counts.items())),
        "difficulty": dict(sorted(difficulty_counts.items())),
        "businesses": dict(sorted(business_counts.items())),
        "selection_reasons": dict(sorted(reason_counts.items())),
        "unique_normalized_templates": len(template_counts),
        "duplicate_template_rows": sum(max(0, count - 1) for count in template_counts.values()),
        "overlap_validation_ids": len(selected & validation_ids),
        "overlap_test_ids": len(selected & test_ids),
        "limitations": [
            "Boolean and table do not occur in the 1319 train residual because current deterministic contracts already cover all such train rows.",
            "SOP category and difficulty are advisory rule labels, not ground-truth reasoning programs.",
            "This pool is for candidate generation; inclusion does not make a generated program a valid training record.",
        ],
        "source_hashes": {
            filename: sha256(source / filename)
            for filename in ("questions.jsonl", "answers.jsonl", "rulebook.md", "calendar.csv")
        },
        "artifact_hashes": {
            filename: sha256(out / filename)
            for filename in ("questions.jsonl", "answers.jsonl", "selection.json", "rulebook.md", "calendar.csv")
        },
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[{len(selected_questions)}/{len(selected_questions)}] complete: {out}", flush=True)
    print(json.dumps({
        key: manifest[key] for key in (
            "source_count", "selected_count", "mandatory_count", "gold_types", "categories",
            "difficulty", "businesses", "unique_normalized_templates", "duplicate_template_rows",
            "overlap_validation_ids", "overlap_test_ids",
        )
    }, ensure_ascii=False, indent=2))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=REPO / "training" / "extended_fast_v1" / "train" / "residual")
    parser.add_argument("--split_root", type=Path, default=REPO / "training" / "splits_v1")
    parser.add_argument("--out", type=Path, default=REPO / "training" / "train_pilot_pool_v1")
    parser.add_argument("--seed", type=int, default=20261107)
    parser.add_argument("--trials", type=int, default=100_000)
    args = parser.parse_args()
    build(args)


if __name__ == "__main__":
    main()

"""Build a code-path-only diagnostic split from samples100 and samples100_v2.

Selection does not read gold until every question has been routed. Questions
without a direct deterministic contract are retained. The notebook uses
--code_only to measure the model/code-vote path on this residual split.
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
sys.path.insert(0, str(ROOT))
from datamate.agent import FAST_CATEGORIES  # noqa: E402
from datamate.candidate_metrics import propose_all  # noqa: E402
from datamate.intent_rules import supported_question  # noqa: E402
from datamate.loader import load_business  # noqa: E402
from datamate.semantic import build_views  # noqa: E402
from datamate.sop import classify  # noqa: E402
from datamate.agent import expand_shorthand  # noqa: E402
from evaluate import read_jsonl  # noqa: E402


def legacy_code_route(question: str) -> bool:
    """The branch in Agent._fast_path that returns None before model code."""
    normalized = question.strip()
    if not supported_question(normalized):
        return True
    # Category alone is not conclusive: model normalization may change it.
    return False


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data_dir", type=Path, default=ROOT.parent / "data_raw" / "train" / "data")
    parser.add_argument("--out", type=Path, default=ROOT / "codepath_v1v2")
    parser.add_argument("--sources", type=Path, nargs="*", default=[ROOT / "samples100", ROOT / "samples100_v2"])
    parser.add_argument("--refresh", action="store_true", help="Refresh previously generated split")
    args = parser.parse_args()
    if args.out.exists() and not args.refresh:
        raise FileExistsError(f"Refusing to overwrite {args.out}")

    source_rows: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for source in args.sources:
        for row in read_jsonl(source / "questions.jsonl"):
            if row["id"] in seen:
                raise ValueError(f"Duplicate question id: {row['id']}")
            seen.add(row["id"])
            source_rows.append((source.name, row))

    # Route all questions before opening answers.jsonl.  Data-dependent direct
    # contracts must be checked first because they run before _fast_path.
    rulebook = (args.sources[0] / "rulebook.md").read_text(encoding="utf-8-sig")
    calendar = pd.read_csv(args.sources[0] / "calendar.csv")
    grouped: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for source_name, row in source_rows:
        grouped[row["business_id"]].append((source_name, row))

    chosen: list[tuple[str, dict, dict]] = []
    excluded_direct = 0
    excluded_legacy_fast = 0
    processed=0
    for business_id, rows in sorted(grouped.items()):
        tables, meta = load_business(args.data_dir / business_id)
        views = build_views(tables, meta)
        for source_name, row in rows:
            routed = {**row, "question": expand_shorthand(row["question"])}
            candidate, _ = propose_all(routed, views, tables, rulebook, calendar, meta.get("readme", ""))
            if candidate is not None and candidate[1].get("release_direct"):
                excluded_direct += 1
                continue
            # Retain every residual question. The notebook uses --code_only so
            # legacy intent releases cannot contaminate the code benchmark.
            category = classify(row["question"])["category"]
            chosen.append((source_name, row, {
                "legacy_category": category,
                "contract_candidate": None if candidate is None else candidate[1].get("metric"),
                "contract_release_direct": False,
                "legacy_unsupported": legacy_code_route(row["question"]),
            }))
        processed+=len(rows)
        print(f"[{processed}/{len(source_rows)}] {business_id}: {len(rows)} routed", flush=True)

    # Gold is deliberately opened only after route selection above is complete.
    answers: dict[str, dict] = {}
    for source in args.sources:
        answers.update({row["id"]: row for row in read_jsonl(source / "answers.jsonl")})
    if len(answers) != len(source_rows):
        raise ValueError("Question/answer source mismatch")

    args.out.mkdir(parents=True, exist_ok=args.refresh)
    selected_questions = [row for _, row, _ in chosen]
    selected_answers = [answers[row["id"]] for row in selected_questions]
    (args.out / "questions.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected_questions), encoding="utf-8"
    )
    (args.out / "answers.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected_answers), encoding="utf-8"
    )
    for name in ("rulebook.md", "calendar.csv"):
        shutil.copy2(args.sources[0] / name, args.out / name)
    details = [
        {"id": row["id"], "business_id": row["business_id"], "source": source_name, **route}
        for source_name, row, route in chosen
    ]
    (args.out / "selection.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {
        "purpose": "Training-only code-path diagnostic; not a public-score estimate.",
        "selection": "Exclude current direct contracts; run all remaining questions with --code_only. Gold opened only after selection.",
        "sources": [str(source) for source in args.sources],
        "source_questions": len(source_rows),
        "count": len(selected_questions),
        "excluded_direct_contract": excluded_direct,
        "excluded_legacy_fast": excluded_legacy_fast,
        "source_counts": dict(sorted(Counter(source_name for source_name, _, _ in chosen).items())),
        "businesses": dict(sorted(Counter(row["business_id"] for row in selected_questions).items())),
        "gold_types": dict(sorted(Counter(row["type"] for row in selected_answers).items())),
        "questions_sha256": sha256(args.out / "questions.jsonl"),
        "answers_sha256": sha256(args.out / "answers.jsonl"),
        "selection_sha256": sha256(args.out / "selection.json"),
        "overlap_with_sources": len({row["id"] for row in selected_questions} & seen),
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

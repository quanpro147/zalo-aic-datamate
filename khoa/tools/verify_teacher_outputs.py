"""Parse, sandbox and replay teacher completions before they enter SFT."""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from datamate.llm import code_response, json_response
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from datamate.sql_route import compile_request
from evaluate import matches, read_jsonl
from build_pilot_training_records import structural_flags, write_jsonl


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def extract(text: str, family: str) -> str:
    if family == "sql_plan":
        try:
            request = json_response(text)
            if "query" in request or "rounding" in request:
                return compile_request(request)
        except ValueError:
            pass
    return code_response(text)


def literal_gold(code: str, gold: dict) -> bool:
    """Reject obvious answer copying in hinted teacher completions."""
    if gold.get("type") in ("unanswerable", "abstain"):
        return False
    expected = gold.get("answer")
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        value = node.value
        if isinstance(expected, (int, float)) and not isinstance(expected, bool) and value == expected:
            return True
        if isinstance(expected, str) and isinstance(value, str) and value == expected:
            return True
    return False


def source_maps(train_pool: Path, test_pool: Path):
    items = {}
    for split, pool in (("train", train_pool), ("test554", test_pool)):
        questions = {row["id"]: row for row in read_jsonl(pool / "postprocess_gold/questions.jsonl")}
        answers = {row["id"]: row for row in read_jsonl(pool / "postprocess_gold/answers.jsonl")}
        if set(questions) != set(answers):
            raise ValueError("Question/gold mismatch: " + str(pool))
        rules = (pool / "postprocess_gold/rulebook.md").read_text(encoding="utf-8-sig")
        calendar = pd.read_csv(pool / "postprocess_gold/calendar.csv")
        items[split] = (questions, answers, rules, calendar)
    public = {row["id"] for row in read_jsonl(REPO / "data_raw/public_test/questions.jsonl")}
    validation = {row["id"] for row in read_jsonl(REPO / "training/splits_v1/validation/questions.jsonl")}
    return items, public | validation


def data_reason(code: str) -> bool:
    # A data-based unanswerable must explain an absent/ambiguous source, not
    # simply say "unknown".  The program itself is still sandbox-executed.
    return bool(re.search(r"unanswerable\s*\(.{12,}", code, flags=re.S | re.I) and
                re.search(r"missing|absent|không có|thiếu|ambiguous|không xác định", code, flags=re.I))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--packets", required=True, type=Path)
    parser.add_argument("--raw", required=True, type=Path, nargs="+", help="One or more raw_results.jsonl files; results are deduplicated by custom_id.")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--data_dir", type=Path, default=REPO / "data_raw/train/data")
    parser.add_argument("--train_pool", type=Path, default=REPO / "training/collect1319_v1")
    parser.add_argument("--test_pool", type=Path, default=REPO / "training/collect_test554_v1")
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    packets = {row["packet_id"]: row for row in read_jsonl(args.packets)}
    raws = []
    raw_ids = set()
    for raw_path in args.raw:
        for row in read_jsonl(raw_path):
            if row.get("custom_id") in raw_ids:
                continue
            raw_ids.add(row.get("custom_id")); raws.append(row)
    data, forbidden = source_maps(args.train_pool, args.test_pool)
    accepted, rejected, seen_code = [], [], set()
    sandboxes = {}

    def sandbox_for(business, calendar, rules):
        key = (business, hashlib.sha256(rules.encode()).hexdigest())
        if key not in sandboxes:
            sandboxes[key] = Sandbox(args.data_dir / business, calendar, rules)
        return sandboxes[key]

    try:
        for index, raw in enumerate(raws, 1):
            packet = packets.get(raw.get("packet_id"))
            base = {"custom_id": raw.get("custom_id"), "packet_id": raw.get("packet_id"),
                    "source_id": raw.get("source_id"), "reason": None}
            if packet is None:
                rejected.append({**base, "reason": "unknown_packet"}); continue
            qid = packet["source_id"]
            if qid in forbidden:
                raise ValueError("Public/validation ID passed verification: " + qid)
            questions, golds, rules, calendar = data[packet["split"]]
            question, gold = questions.get(qid), golds.get(qid)
            if not question or not gold:
                rejected.append({**base, "reason": "source_not_in_frozen_pool"}); continue
            if not raw.get("eligible"):
                rejected.append({**base, "reason": "teacher_refusal_or_truncation"}); continue
            try:
                code = extract(raw.get("text", ""), packet["family"])
                flags = structural_flags(code, {"type": gold["type"], "answer": None}, qid, question["business_id"])
                flags = [flag for flag in flags if flag not in ("empty_output_needs_review", "unanswerable_needs_source_evidence")]
                if flags:
                    raise ValueError("structural_flags:" + ",".join(flags))
                if raw.get("teacher_pass") == "hinted" and literal_gold(code, gold):
                    raise ValueError("hinted_literal_gold")
                if gold["type"] == "unanswerable" and not data_reason(code):
                    raise ValueError("unanswerable_without_data_reason")
                sb = sandbox_for(question["business_id"], calendar, rules)
                hints = parse_time_expr(question["question"], question["as_of_date"], calendar)
                first = sb.run(code, question["as_of_date"], timeout=args.timeout, evidence_hints=hints)
                if first.get("error") or not first.get("answer") or not matches(first["answer"], gold):
                    raise ValueError("first_replay_failed:" + str(first.get("error") or first.get("answer")))
                second = sb.run(code, question["as_of_date"], timeout=args.timeout, evidence_hints=hints)
                if second.get("error") or not second.get("answer") or not matches(second["answer"], gold):
                    raise ValueError("second_replay_failed:" + str(second.get("error") or second.get("answer")))
                code_hash = hashlib.sha256(code.encode()).hexdigest()
                dedup_key = (qid, code_hash)
                if dedup_key in seen_code:
                    raise ValueError("duplicate_code_for_source")
                seen_code.add(dedup_key)
                task = "repair" if packet["kind"] == "repair" else "generation"
                accepted.append({"record_id": hashlib.sha256(("teacher-sft-v1:" + raw["custom_id"]).encode()).hexdigest()[:24],
                                 "source_id": qid, "business_id": question["business_id"], "task": task,
                                 "messages": packet["messages"] + [{"role": "assistant", "content": code}],
                                 "provenance": {"teacher": "claude-opus-5-5", "teacher_pass": raw.get("teacher_pass"),
                                                "packet_id": packet["packet_id"], "log_sha256": packet["log_sha256"],
                                                "family": packet["family"], "group": packet["group"]},
                                 "quality": {"gold_match": True, "replayed": True, "flags": []}})
            except Exception as exc:
                rejected.append({**base, "group": packet["group"], "family": packet["family"], "teacher_pass": raw.get("teacher_pass"), "reason": str(exc)[:1200]})
            if index % 25 == 0 or index == len(raws):
                print(f"[{index}/{len(raws)}] teacher outputs verified; accepted={len(accepted)}", flush=True)
    finally:
        for sandbox in sandboxes.values():
            sandbox.close()
    per_source = Counter(row["source_id"] for row in accepted)
    for row in accepted:
        row["source_weight"] = 1 / per_source[row["source_id"]]
    args.out.mkdir(parents=True)
    write_jsonl(args.out / "sft_teacher_verified.jsonl", accepted)
    write_jsonl(args.out / "rejected.jsonl", rejected)
    def grouped(rows):
        return {"|".join(key): value for key, value in Counter(tuple(row.get(k, "?") for k in ("group", "teacher_pass", "family")) for row in rows).items()}
    manifest = {"version": "teacher-verify-v1", "teacher": "claude-opus-5-5", "raw": [str(path) for path in args.raw],
                "packets_sha256": sha(args.packets), "accepted": len(accepted), "rejected": len(rejected),
                "sources": len(per_source), "accepted_by_group_pass_family": grouped(accepted),
                "rejected_by_group_pass_family": grouped(rejected), "semantic_review_complete": False,
                "sft_sha256": sha(args.out / "sft_teacher_verified.jsonl")}
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()

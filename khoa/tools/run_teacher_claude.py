"""Submit teacher packet completions to Anthropic's asynchronous Message Batches API.

This command deliberately has a cost gate: ``--dry_run`` sends at most ten
packets; a full request additionally requires ``--approve_full``.  It never
prints credentials or prompt/answer text to stdout.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import time


TEACHER_SYSTEM = """You are writing a reference completion for a smaller model.
Return exactly the format requested by the task: the executable Python program
or typed SQL-request JSON that the task parser accepts, with no explanation.
Never hard-code an answer value. Compute every result only from the supplied
runtime tables, helpers, rulebook and prompt evidence."""


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def response_text(message):
    content = getattr(message, "content", None) if not isinstance(message, dict) else message.get("content")
    texts = []
    for block in content or []:
        typ = getattr(block, "type", None) if not isinstance(block, dict) else block.get("type")
        value = getattr(block, "text", None) if not isinstance(block, dict) else block.get("text")
        if typ == "text" and isinstance(value, str):
            texts.append(value)
    return "\n".join(texts)


def get(item, key, default=None):
    return getattr(item, key, default) if not isinstance(item, dict) else item.get(key, default)


def usage_dict(usage):
    if usage is None:
        return {}
    if isinstance(usage, dict):
        return usage
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    return {key: getattr(usage, key) for key in dir(usage) if not key.startswith("_") and isinstance(getattr(usage, key), (int, float, str))}


def make_params(packet, *, hinted=False, gold=None):
    if hinted and gold is None:
        raise ValueError("Hinted pass requires a gold row")
    user = packet["messages"][1]["content"]
    if hinted:
        user += "\n\nTeacher-only verification hint: the expected answer is " + json.dumps(gold.get("answer"), ensure_ascii=False) + ". Write a program that computes it from the tables; do not copy this value as a literal."
    return {
        "model": "claude-opus-5-5",
        "max_tokens": 16000,
        "output_config": {"effort": "high"},
        "system": [
            {"type": "text", "text": TEACHER_SYSTEM, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": packet["messages"][0]["content"]},
        ],
        "messages": [{"role": "user", "content": user}],
    }


def gold_by_id(path):
    return {row["id"]: row for row in read_jsonl(path)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--packets", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--dry_run", action="store_true", help="Send at most 10 packets (two samples each).")
    parser.add_argument("--approve_full", action="store_true", help="Required before any non-dry-run submission.")
    parser.add_argument("--pass_name", choices=("blind", "hinted"), default="blind")
    parser.add_argument("--gold", type=Path, help="Private gold JSONL, required only for --pass_name hinted.")
    parser.add_argument("--only_packet_ids", type=Path, help="JSON list or JSONL rows with packet_id for a narrowed pass.")
    parser.add_argument("--poll_seconds", type=int, default=30)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    if not args.dry_run and not args.approve_full:
        raise PermissionError("Refusing paid full teacher run without --approve_full; run --dry_run and review usage first.")
    if args.pass_name == "hinted" and not args.gold:
        raise ValueError("--gold is required for hinted pass")
    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise RuntimeError("Install the pinned anthropic SDK in the isolated teacher environment") from exc
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set; do not put it in source or a notebook")

    packets = read_jsonl(args.packets)
    if args.only_packet_ids:
        raw = args.only_packet_ids.read_text(encoding="utf-8-sig").strip()
        selected = set(json.loads(raw)) if raw.startswith("[") else {json.loads(line)["packet_id"] for line in raw.splitlines() if line.strip()}
        packets = [packet for packet in packets if packet["packet_id"] in selected]
    if args.dry_run:
        packets = sorted(packets, key=lambda row: hashlib.sha256(row["packet_id"].encode()).hexdigest())[:10]
    if not packets:
        raise ValueError("No packets selected")
    gold = gold_by_id(args.gold) if args.gold else {}
    missing = {packet["source_id"] for packet in packets} - set(gold) if args.pass_name == "hinted" else set()
    if missing:
        raise ValueError("Hinted gold missing source IDs")

    args.out.mkdir(parents=True)
    requests = []
    custom = {}
    for packet in packets:
        for sample in range(2):
            custom_id = f"{packet['packet_id']}-s{sample}"
            requests.append({"custom_id": custom_id, "params": make_params(packet, hinted=args.pass_name == "hinted", gold=gold.get(packet["source_id"]))})
            custom[custom_id] = packet
    client = Anthropic()
    batch = client.messages.batches.create(requests=requests)
    batch_id = get(batch, "id")
    receipt = {"version": "teacher-batch-v1", "batch_id": batch_id, "model": "claude-opus-5-5",
               "teacher": "claude-opus-5-5", "pass": args.pass_name, "dry_run": args.dry_run,
               "packets": len(packets), "requests": len(requests), "packet_sha256": hashlib.sha256(args.packets.read_bytes()).hexdigest()}
    (args.out / "batch_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"[0/{len(requests)}] submitted batch {batch_id}; polling every {args.poll_seconds}s", flush=True)
    while True:
        status = client.messages.batches.retrieve(batch_id)
        state = get(status, "processing_status")
        counts = get(status, "request_counts", {})
        succeeded = get(counts, "succeeded", 0)
        print(f"[{succeeded}/{len(requests)}] batch status={state}", flush=True)
        if state == "ended":
            break
        time.sleep(max(5, args.poll_seconds))
    rows = []
    for item in client.messages.batches.results(batch_id):
        custom_id = get(item, "custom_id")
        result = get(item, "result", {})
        result_type = get(result, "type")
        message = get(result, "message")
        packet = custom.get(custom_id)
        if packet is None:
            raise ValueError("Result custom_id does not belong to this batch: " + str(custom_id))
        stop_reason = get(message, "stop_reason") if message else None
        text = response_text(message) if message else ""
        # Refusals/max-token results are persisted for accounting but cannot
        # become SFT inputs.
        rows.append({"custom_id": custom_id, "packet_id": packet["packet_id"], "source_id": packet["source_id"],
                     "family": packet["family"], "group": packet["group"], "kind": packet["kind"],
                     "model": "claude-opus-5-5", "teacher_pass": args.pass_name, "result_type": result_type,
                     "stop_reason": stop_reason, "usage": usage_dict(get(message, "usage") if message else None),
                     "text": text, "eligible": bool(result_type == "succeeded" and stop_reason not in ("refusal", "max_tokens") and text)})
    write_jsonl(args.out / "raw_results.jsonl", rows)
    totals = Counter()
    for row in rows:
        for key, value in row["usage"].items():
            if isinstance(value, (int, float)):
                totals[key] += value
    receipt.update({"completed_requests": len(rows), "eligible_requests": sum(row["eligible"] for row in rows), "usage": dict(totals)})
    (args.out / "batch_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()

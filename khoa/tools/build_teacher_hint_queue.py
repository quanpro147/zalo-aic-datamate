"""Select only H1/H2 sources with no accepted blind teacher program for pass B."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--packets", required=True, type=Path)
    parser.add_argument("--verified", required=True, type=Path, help="Pass-A sft_teacher_verified.jsonl")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    packets = read_jsonl(args.packets)
    solved = {row["source_id"] for row in read_jsonl(args.verified)}
    queue = [row["packet_id"] for row in packets
             if row["group"] in ("H1", "H2") and row["source_id"] not in solved]
    # One deterministic family prompt per unresolved source keeps hinted spend
    # bounded.  The teacher already received two blind samples per packet.
    chosen, source_seen = [], set()
    for packet_id in sorted(queue):
        source = next(row["source_id"] for row in packets if row["packet_id"] == packet_id)
        if source not in source_seen:
            source_seen.add(source); chosen.append(packet_id)
    args.out.write_text(json.dumps(chosen, indent=2) + "\n", encoding="utf-8")
    print(f"[{len(chosen)}/{len(chosen)}] hinted packets from {len(source_seen)} unresolved H1/H2 sources", flush=True)


if __name__ == "__main__":
    main()

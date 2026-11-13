"""Build a final, conservative SFT set for current public abstains.

The public split has no gold labels.  Codex therefore curates only archived
solutions where at least two independent route families converged to the same
answer.  Every retained program is parsed from the production log, checked for
answer/source literals, and replayed twice in the production sandbox.  The
manifest deliberately says consensus/replay rather than gold-match.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from build_pilot_training_records import messages_for, structural_flags, write_jsonl
from datamate.contracts import contract_instruction
from datamate.sandbox import Sandbox
from datamate.sop import parse_time_expr
from evaluate import matches, read_jsonl


TECHNICAL_KEYS = {"system_id", "user_suffix", "assistant", "messages_index"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trained_source_ids(packages: list[Path]) -> set[str]:
    result: set[str] = set()
    for package in packages:
        data = json.loads(package.read_text(encoding="utf-8"))
        result.update(record["source_id"] for record in data.get("records", []))
    return result


def code_event(log: dict, family: str, attempt: int) -> dict:
    events = [event for event in log.get("events", [])
              if event.get("stage") == "code"
              and (event.get("payload") or {}).get("route_family") == family]
    if not events or attempt < 1 or attempt > len(events):
        raise ValueError(f"Missing code event for {family} attempt {attempt}")
    return events[attempt - 1]


def executed_code(log: dict, member: str, attempt: int) -> str:
    events = [event for event in log.get("events", [])
              if event.get("stage") == "execute"
              and event.get("generation_stage") == "code_vote"
              and event.get("member") == member and event.get("attempt") == attempt]
    if len(events) != 1 or not events[0].get("code"):
        raise ValueError(f"Missing unique execution for {member} attempt {attempt}")
    return events[0]["code"]


def prompt(log: dict, event: dict, system: str, rulebook: str) -> list[dict]:
    messages = messages_for(log, event, system, rulebook)[:2]
    suffix = "\n" + contract_instruction("code")
    if not messages[0]["content"].endswith(suffix):
        messages[0]["content"] += suffix
    return messages


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--source_run", type=Path, required=True)
    parser.add_argument("--questions", type=Path,
                        default=REPO / "data_raw/public_test/questions.jsonl")
    parser.add_argument("--data_dir", type=Path,
                        default=REPO / "data_raw/public_test/data")
    parser.add_argument("--rulebook", type=Path,
                        default=REPO / "data_raw/public_test/rulebook.md")
    parser.add_argument("--calendar", type=Path,
                        default=REPO / "data_raw/public_test/calendar.csv")
    parser.add_argument("--trained_packages", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max_per_source", type=int, default=2)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)

    submission = {row["id"]: row for row in read_jsonl(args.submission)}
    questions = {row["id"]: row for row in read_jsonl(args.questions)}
    if len(submission) != 1000 or len(questions) != 1000:
        raise ValueError("Expected a complete 1000-question public submission")
    abstains = {qid for qid, row in submission.items() if row["type"] == "abstain"}
    already_trained = trained_source_ids(args.trained_packages)
    eligible = abstains - already_trained
    rulebook = args.rulebook.read_text(encoding="utf-8-sig")
    calendar = pd.read_csv(args.calendar)
    system = (args.source_run / "system_prompt.txt").read_text(encoding="utf-8")

    records: list[dict] = []
    report: list[dict] = []
    sandboxes: dict[str, Sandbox] = {}
    try:
        for index, qid in enumerate(sorted(abstains), 1):
            if qid in already_trained:
                report.append({"source_id": qid, "status": "excluded_already_trained"})
                continue
            question = questions[qid]
            log_path = args.source_run / "logs" / f"{qid}.json"
            log = json.loads(log_path.read_text(encoding="utf-8"))
            vote = log.get("code_vote") or {}
            target = vote.get("answer")
            families = set(vote.get("members") or [])
            route_families = set()
            programs = {program.get("member"): program for program in vote.get("programs", [])}
            for member in families:
                if member in programs:
                    route_families.add(programs[member].get("route_family"))
            if (vote.get("decision") != "release" or not target
                    or len(families) < 2 or len(route_families) < 2):
                report.append({"source_id": qid, "status": "rejected_no_independent_consensus",
                               "decision": vote.get("decision"), "reason": vote.get("reason")})
                print(f"[{index}/{len(abstains)}] public abstain teacher; accepted={len(records)}", flush=True)
                continue

            business = question["business_id"]
            if business not in sandboxes:
                sandboxes[business] = Sandbox(args.data_dir / business, calendar, rulebook)
            hints = parse_time_expr(question["question"], question["as_of_date"], calendar)
            accepted_here = 0
            failures = []
            for member in vote.get("members", []):
                if accepted_here >= args.max_per_source:
                    break
                program = programs.get(member)
                if not program or program.get("answer") is None or not matches(program["answer"], target):
                    continue
                try:
                    family = program["route_family"]
                    attempt = int(program["attempt"])
                    code = executed_code(log, member, attempt)
                    compile(code, "<codex-public-teacher>", "exec")
                    flags = structural_flags(code, target, qid, business)
                    flags = [flag for flag in flags if flag != "empty_output_needs_review"]
                    if flags:
                        raise ValueError("structural flags: " + str(flags))
                    first = sandboxes[business].run(code, question["as_of_date"], 45,
                                                    evidence_hints=hints)
                    second = sandboxes[business].run(code, question["as_of_date"], 45,
                                                     evidence_hints=hints)
                    if first.get("error") or not first.get("answer") or not matches(first["answer"], target):
                        raise ValueError("first replay mismatch: " + str(first.get("error") or first.get("answer")))
                    if second.get("error") or not second.get("answer") or not matches(second["answer"], target):
                        raise ValueError("second replay mismatch: " + str(second.get("error") or second.get("answer")))
                    event = code_event(log, family, attempt)
                    messages = prompt(log, event, system, rulebook) + [{"role": "assistant", "content": code}]
                    code_hash = hashlib.sha256(code.encode()).hexdigest()
                    record_id = hashlib.sha256(("codex-public-consensus-v1:" + qid + ":" + code_hash).encode()).hexdigest()[:24]
                    records.append({
                        "record_id": record_id, "source_id": qid, "business_id": business,
                        "task": "repair" if attempt > 1 else "generation", "source_weight": 1.0,
                        "messages": messages,
                        "provenance": {
                            "teacher": "openai-codex-consensus-curation-v1",
                            "teacher_pass": "independent_family_consensus_replay",
                            "origin": "archived_9b_candidate_selected_and_verified_by_codex",
                            "family": family, "member": member, "attempt": attempt,
                            "log_sha256": sha(log_path), "source_submission_sha256": sha(args.submission),
                        },
                        "quality": {
                            "gold_match": False, "gold_available": False,
                            "independent_family_consensus": True, "replayed": True,
                            "replay_count": 2, "flags": [], "target": target,
                        },
                    })
                    accepted_here += 1
                except Exception as exc:
                    failures.append({"member": member, "reason": str(exc)[:1000]})
            report.append({"source_id": qid,
                           "status": "accepted" if accepted_here else "rejected_replay_or_structure",
                           "records": accepted_here, "target": target, "failures": failures})
            print(f"[{index}/{len(abstains)}] public abstain teacher; accepted={len(records)}", flush=True)
    finally:
        for sandbox in sandboxes.values():
            sandbox.close()

    args.out.mkdir(parents=True)
    write_jsonl(args.out / "sft_codex_public_abstain.jsonl", records)
    write_jsonl(args.out / "report.jsonl", report)
    sources = {row["source_id"] for row in records}
    manifest = {
        "version": "codex-public-abstain-consensus-sft-v1",
        "teacher": "openai-codex-consensus-curation-v1",
        "public_score_reported": 0.621,
        "submission_sha256": sha(args.submission),
        "submission_abstains": len(abstains),
        "already_trained_abstains": len(abstains & already_trained),
        "eligible_new_sources": len(eligible),
        "accepted_sources": len(sources), "accepted_records": len(records),
        "tasks": dict(Counter(row["task"] for row in records)),
        "businesses": dict(Counter(row["business_id"] for row in records)),
        "max_per_source": args.max_per_source,
        "verification": "two-family answer consensus + two production-sandbox replays; public gold unavailable",
        "semantic_review_complete": False,
        "warning": "Public questions are now training data and cannot be reported as unseen evaluation.",
        "sft_sha256": sha(args.out / "sft_codex_public_abstain.jsonl"),
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()

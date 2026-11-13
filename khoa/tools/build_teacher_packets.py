"""Freeze reproducible, gold-free prompts for teacher-distilled code SFT.

The teacher sees precisely the code prompt reconstructed from the archived Agent
event.  Gold is used here only to select failures and is never written to a
packet.  Public and validation IDs are hard rejected.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from evaluate import matches, read_jsonl
from build_pilot_training_records import messages_for, sha, write_jsonl


FAMILIES = ("pandas_schema", "sql_plan", "decomposition")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def event_attempt(event: dict) -> int:
    feedback = (event.get("payload") or {}).get("feedback") or {}
    return int(feedback.get("attempt", 0)) + 1


def code_events(log: dict):
    result = defaultdict(list)
    for event in log.get("events", []):
        if event.get("stage") != "code":
            continue
        family = (event.get("payload") or {}).get("route_family")
        if family in FAMILIES:
            result[(family, event_attempt(event))].append(event)
    return result


def execution_events(log: dict):
    return {(event.get("member"), event.get("attempt")): event
            for event in log.get("events", []) if event.get("stage") == "execute"}


def program_attempts(log: dict):
    """Return family/attempt execution outcomes, retaining absent executions."""
    executions = execution_events(log)
    out = []
    for program in (log.get("code_vote") or {}).get("programs", []):
        family, member = program.get("route_family"), program.get("member")
        if family not in FAMILIES:
            continue
        for info in program.get("attempts", []):
            attempt = info.get("attempt")
            out.append((family, member, attempt, executions.get((member, attempt))))
    return out


def prompt_messages(log: dict, event: dict, system: str, rulebook: str):
    # messages_for validates an archived assistant response.  Its first two
    # messages are the reconstructed inference request, independent of it.
    event = copy.deepcopy(event)
    event["response"] = event.get("response") or "# archived completion omitted"
    messages = messages_for(log, event, system, rulebook)
    return messages[:2]


def packet(*, group, kind, source_id, question, family, attempt, messages, log_path):
    digest = sha(log_path)
    stable = f"teacher-v1:{group}:{kind}:{source_id}:{family}:{attempt}:{digest}"
    return {
        "packet_id": hashlib.sha256(stable.encode()).hexdigest()[:24],
        "source_id": source_id,
        "business_id": question["business_id"],
        "split": "train" if group in ("H1", "P_train") else "test554",
        "group": group,
        "family": family,
        "kind": kind,
        "attempt": attempt,
        "messages": messages,
        "log_path": str(log_path.relative_to(REPO)).replace("\\", "/"),
        "log_sha256": digest,
    }


def assert_permitted(ids: set[str]):
    public = {row["id"] for row in read_jsonl(REPO / "data_raw/public_test/questions.jsonl")}
    validation = {row["id"] for row in read_jsonl(REPO / "training/splits_v1/validation/questions.jsonl")}
    bad = ids & (public | validation)
    if bad:
        raise ValueError("Teacher packets must not include public/validation IDs: " + ", ".join(sorted(bad)[:5]))


def collection_chunks(collection: Path):
    manifest = read(collection / "manifest.json")
    return [item for item in manifest["chunks"] if item["mode"] == "code"]


def source_questions(collection: Path):
    gold = collection / "postprocess_gold" / "answers.jsonl"
    questions = collection / "postprocess_gold" / "questions.jsonl"
    return ({row["id"]: row for row in read_jsonl(questions)},
            {row["id"]: row for row in read_jsonl(gold)})


def find_log(run: Path, chunk: str, qid: str) -> Path:
    path = run / "chunks" / chunk / "logs" / f"{qid}.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def add_packets(out, *, group, log, log_path, question, gold, system, rulebook,
                include_generation: bool, include_failures: bool, seen: set):
    events = code_events(log)
    outcomes = {(family, attempt): execution for family, _member, attempt, execution in program_attempts(log)}
    for (family, attempt), candidates in events.items():
        if len(candidates) != 1:
            continue
        is_failed = (outcomes.get((family, attempt)) is None or
                     bool(outcomes[(family, attempt)].get("error")) or
                     not outcomes[(family, attempt)].get("answer") or
                     not matches(outcomes[(family, attempt)]["answer"], gold))
        selected_kind = None
        selected_group = group
        if attempt == 1 and (include_generation or (include_failures and is_failed)):
            selected_kind = "generation" if not is_failed else "generation_failed_family"
        elif attempt > 1 and is_failed and include_failures:
            selected_kind = "repair"
        elif attempt > 1 and include_generation and group in ("H1", "H2"):
            # A repair prompt is pedagogically useful only when the preceding
            # attempt failed, never merely because a later attempt exists.
            selected_kind = "repair" if is_failed else None
        if selected_kind is None:
            continue
        key = (question["id"], family, attempt, selected_kind)
        if key in seen:
            continue
        try:
            messages = prompt_messages(log, candidates[0], system, rulebook)
        except (KeyError, ValueError):
            continue
        seen.add(key)
        out.append(packet(group=selected_group, kind=selected_kind, source_id=question["id"],
                          question=question, family=family, attempt=attempt,
                          messages=messages, log_path=log_path))


def build(args):
    if args.out.exists():
        raise FileExistsError(args.out)
    hard = [json.loads(line) for line in args.hard_ids.read_text(encoding="utf-8").splitlines() if line.strip()]
    hard_by_id = {row["id"]: row for row in hard}
    if len(hard_by_id) != len(hard):
        raise ValueError("Duplicate hard ID")
    train_questions, train_gold = source_questions(args.train_collection)
    missing = set(hard_by_id) - set(train_questions)
    if missing:
        raise ValueError("Hard IDs are absent from frozen train collection")
    assert_permitted(set(hard_by_id))
    packets, seen = [], set()

    # H1: every first-family request (and failed repair prompts) for the 74
    # questions the collector never solved.  P_train then adds other failed
    # slots from all source questions without duplicating those H1 packets.
    for entry in hard:
        qid, chunk = entry["id"], entry["chunk"]
        log_path = find_log(args.train_run, chunk, qid)
        log = read(log_path)
        question = train_questions[qid]
        if log.get("question") != question:
            raise ValueError("Question mismatch in " + str(log_path))
        system = (args.train_run / "chunks" / chunk / "system_prompt.txt").read_text(encoding="utf-8")
        rulebook = (args.train_collection / "chunks" / chunk / "rulebook.md").read_text(encoding="utf-8-sig")
        add_packets(packets, group="H1", log=log, log_path=log_path, question=question,
                    gold=train_gold[qid], system=system, rulebook=rulebook,
                    include_generation=True, include_failures=True, seen=seen)

    def add_failed_pool(run, collection, group):
        questions, gold = source_questions(collection)
        assert_permitted(set(questions))
        for chunk_spec in collection_chunks(collection):
            chunk = chunk_spec["name"]
            system = (run / "chunks" / chunk / "system_prompt.txt").read_text(encoding="utf-8")
            rulebook = (collection / "chunks" / chunk / "rulebook.md").read_text(encoding="utf-8-sig")
            for question in read_jsonl(collection / "chunks" / chunk / "questions.jsonl"):
                qid = question["id"]
                log_path = find_log(run, chunk, qid)
                log = read(log_path)
                if log.get("question") != question:
                    raise ValueError("Question mismatch in " + str(log_path))
                add_packets(packets, group=group, log=log, log_path=log_path, question=question,
                            gold=gold[qid], system=system, rulebook=rulebook,
                            include_generation=False, include_failures=True, seen=seen)

    add_failed_pool(args.train_run, args.train_collection, "P_train")

    if args.test_run:
        if not args.test_collection:
            raise ValueError("--test_collection is required with --test_run")
        test_questions, test_gold = source_questions(args.test_collection)
        unresolved = set()
        for spec in collection_chunks(args.test_collection):
            for question in read_jsonl(args.test_collection / "chunks" / spec["name"] / "questions.jsonl"):
                log = read(find_log(args.test_run, spec["name"], question["id"]))
                answers = [execution.get("answer") for _, _, _, execution in program_attempts(log)
                           if execution and not execution.get("error") and execution.get("answer")]
                if not any(matches(answer, test_gold[question["id"]]) for answer in answers):
                    unresolved.add(question["id"])
        assert_permitted(unresolved)
        for spec in collection_chunks(args.test_collection):
            chunk = spec["name"]
            system = (args.test_run / "chunks" / chunk / "system_prompt.txt").read_text(encoding="utf-8")
            rulebook = (args.test_collection / "chunks" / chunk / "rulebook.md").read_text(encoding="utf-8-sig")
            for question in read_jsonl(args.test_collection / "chunks" / chunk / "questions.jsonl"):
                qid = question["id"]
                if qid not in unresolved:
                    continue
                log_path = find_log(args.test_run, chunk, qid)
                log = read(log_path)
                add_packets(packets, group="H2", log=log, log_path=log_path, question=question,
                            gold=test_gold[qid], system=system, rulebook=rulebook,
                            include_generation=True, include_failures=True, seen=seen)
        add_failed_pool(args.test_run, args.test_collection, "P_test554")

    # P is intentionally a compact error curriculum, not every historical bad
    # completion.  Keep one deterministic failed slot per source first, then
    # round-robin additional distinct families if budget remains.  This keeps
    # the planned teacher request volume near 600--750 packets after H1/H2.
    problem = [row for row in packets if row["group"].startswith("P_")]
    non_problem = [row for row in packets if not row["group"].startswith("P_")]
    by_source = defaultdict(list)
    for row in problem:
        by_source[row["source_id"]].append(row)
    for values in by_source.values():
        values.sort(key=lambda row: (row["family"], row["attempt"], row["packet_id"]))
    selected_problem = []
    while len(selected_problem) < min(args.max_problem_packets, len(problem)):
        moved = False
        for source_id in sorted(by_source, key=lambda qid: hashlib.sha256(("teacher-p-v1:" + qid).encode()).hexdigest()):
            if by_source[source_id] and len(selected_problem) < args.max_problem_packets:
                selected_problem.append(by_source[source_id].pop(0))
                moved = True
        if not moved:
            break
    packets = non_problem + selected_problem
    assert_permitted({row["source_id"] for row in packets})
    args.out.mkdir(parents=True)
    packets.sort(key=lambda row: (row["group"], row["source_id"], row["family"], row["attempt"], row["kind"]))
    write_jsonl(args.out / "packets.jsonl", packets)
    manifest = {
        "version": "teacher-packets-v1", "packets": len(packets),
        "sources": len({row["source_id"] for row in packets}),
        "groups": dict(Counter(row["group"] for row in packets)),
        "kinds": dict(Counter(row["kind"] for row in packets)),
        "families": dict(Counter(row["family"] for row in packets)),
        "teacher": "claude-opus-5-5", "contains_gold": False,
        "problem_candidates_before_cap": len(problem), "problem_packets_cap": args.max_problem_packets,
        "hard_ids_sha256": sha(args.hard_ids),
        "packets_sha256": sha(args.out / "packets.jsonl"),
        "limitations": ["Packets reconstruct archived prompts; gold is used only for offline selection.",
                        "Test554 is training source data, never an unseen evaluation."],
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hard_ids", type=Path, default=REPO / "training/teacher_v1/hard_collect1319_ids.jsonl")
    parser.add_argument("--train_run", type=Path, default=ROOT / "results/collect1319_g4_coder_20261108_145817_172190")
    parser.add_argument("--train_collection", type=Path, default=REPO / "training/collect1319_v1")
    parser.add_argument("--test_run", type=Path)
    parser.add_argument("--test_collection", type=Path)
    parser.add_argument("--max_problem_packets", type=int, default=350)
    build(parser.parse_args())

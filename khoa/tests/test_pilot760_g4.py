from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from analyze_pilot_run import score_phase
from stage_business_data import stage_one


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_upload_is_small_complete_and_not_zipped():
    bundle = ROOT / "drive_upload_g4_pilot760_v1" / "khoa"
    manifest = json.loads((bundle / "UPLOAD_MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["counts"] == {
        "validation_residual": 460, "train_pool": 300,
        "validation_full": 631, "validation_direct": 171,
    }
    assert manifest["total_bytes"] < 2 * 1024 * 1024
    assert not list(bundle.rglob("*.zip"))
    assert not any(path.suffix.lower() in {".xlsx", ".xls", ".parquet"}
                   or (path.suffix.lower() == ".csv" and path.name != "calendar.csv")
                   for path in bundle.rglob("pilot760/**/*") if path.is_file())
    for relative, record in manifest["files"].items():
        path = bundle / relative
        assert path.stat().st_size == record["bytes"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"]


def test_packaged_ids_and_notebook_policy():
    bundle = ROOT / "drive_upload_g4_pilot760_v1" / "khoa"
    validation = read_jsonl(bundle / "pilot760/validation_residual/questions.jsonl")
    train = read_jsonl(bundle / "pilot760/train_pool/questions.jsonl")
    assert len(validation) == 460 and len(train) == 300
    assert not ({row["id"] for row in validation} & {row["id"] for row in train})
    notebook = json.loads((bundle / "colab_pilot760_g4_9b.ipynb").read_text(encoding="utf-8"))
    code = "\n".join("".join(cell["source"]) for cell in notebook["cells"] if cell["cell_type"] == "code")
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "pilot760-test", "exec")
    assert code.count("],'pilot_workflow')") == 1
    assert "TOTAL_BUDGET=25200" in code
    assert "export_debug" not in code
    workflow = (bundle / "colab_pilot_workflow.py").read_text(encoding="utf-8")
    assert 'run_phase("validation", validation_split, code_only=False)' in workflow
    assert 'run_phase("train", train_split, code_only=True)' in workflow
    assert '"--coder_only", "--code_vote", "--chase_vote"' in workflow
    assert 'read_jsonl(split / "answers.jsonl")' not in workflow
    assert '"answers.jsonl", "rulebook.md"' not in workflow


def test_stage_reuses_complete_tree(tmp_path):
    source = tmp_path / "source"
    destination = tmp_path / "destination"
    (source / "biz_1").mkdir(parents=True)
    (source / "biz_1" / "README.md").write_text("hello", encoding="utf-8")
    assert stage_one(source.resolve(), destination.resolve(), "biz_1") == ("biz_1", "copied")
    assert stage_one(source.resolve(), destination.resolve(), "biz_1") == ("biz_1", "reused")


def test_phase_analysis_reports_candidate_oracle(tmp_path):
    split = tmp_path / "split"
    phase = tmp_path / "phase"
    (phase / "logs").mkdir(parents=True)
    split.mkdir()
    questions = [
        {"id": "q1", "business_id": "b", "question": "Doanh thu?", "as_of_date": "2026-01-01"},
        {"id": "q2", "business_id": "b", "question": "Số lượng?", "as_of_date": "2026-01-01"},
    ]
    answers = [{"id": "q1", "type": "number", "answer": 10},
               {"id": "q2", "type": "number", "answer": 20}]
    predictions = [{"id": "q1", "type": "number", "answer": 10},
                   {"id": "q2", "type": "abstain"}]
    for name, rows in (("questions", questions), ("answers", answers)):
        (split / f"{name}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
    (phase / "submission.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in predictions), encoding="utf-8"
    )
    (phase / "logs/q1.json").write_text(json.dumps({"id": "q1", "path": "fast"}), encoding="utf-8")
    (phase / "logs/q2.json").write_text(json.dumps({
        "id": "q2", "path": "code", "code_vote": {"programs": [
            {"route_family": "sql_plan", "answer": {"type": "number", "answer": 20}},
            {"route_family": "decomposition", "answer": {"type": "number", "answer": 99}},
        ]},
    }), encoding="utf-8")
    report = score_phase("tiny", phase, split)
    assert report["final_outcomes"] == {"correct": 1, "abstain": 1}
    assert report["code_oracle"] == {"questions": 1, "at_least_one_correct": 1}
    assert report["route_families"]["sql_plan"]["correct"] == 1

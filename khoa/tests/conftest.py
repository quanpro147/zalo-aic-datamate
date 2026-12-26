"""Skip tests whose inputs are deliberately not in Git (competition data, training corpora, GPU runs).

The tests still run on a machine that has those files. Everything else must pass on a fresh clone.
"""
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
KHOA = TESTS.parent
REPO = KHOA.parent

RULEBOOK = 'khoa/samples100_v2/rulebook.md'
# Modules that read an artifact while being imported.
MODULE_NEEDS = {
    'test_extended_metrics.py': RULEBOOK,
    'test_general_metrics.py': RULEBOOK,
    'test_sql_operational.py': RULEBOOK,
    'test_sandbox_retry_merge.py': 'khoa/codepath_sandbox_retry23/questions.jsonl',
}
PILOT_BUNDLE = 'khoa/drive_upload_g4_pilot760_v1/khoa/UPLOAD_MANIFEST.json'
PILOT_RECORDS = 'training/pilot_records_v1/records_provisional.jsonl'
# (module, test function) -> artifact.
TEST_NEEDS = {
    ('test_collect1319.py', 'test_frozen_splits_reuse_old_code_and_never_read_gold_for_selection'):
        'training/train_pilot_pool_v1/questions.jsonl',
    ('test_collect1319.py', 'test_budget_stop_does_not_write_abstain_placeholders'):
        'training/extended_fast_v1/train/residual/questions.jsonl',
    ('test_collect1319.py', 'test_upload_manifest_and_isolated_train_builder'):
        'khoa/drive_upload_collect1319_v1/khoa/COLLECT1319_UPLOAD_MANIFEST.json',
    ('test_collect1319.py', 'test_postprocess_end_to_end_with_mocked_execution'):
        'training/collect1319_v1/postprocess_gold/questions.jsonl',
    ('test_lora_eval.py', 'test_package_frozen_policy_and_notebook'):
        'khoa/results/pilot760_g4_9b_20261107_165207_203906/pilot_run_snapshot.json',
    ('test_lora_v2_package.py', 'test_diagnostic_bundle_has_fixed_disjoint_groups_and_pinned_sources'):
        'khoa/results/pilot760_g4_9b_20261107_165207_203906/pilot_run_snapshot.json',
    ('test_lora_v2_package.py', 'test_final_dataset_split_balance_and_lossless_upload'):
        'training/pilot_v2_experimental_clean/sft_v2.jsonl',
    ('test_pilot760_g4.py', 'test_upload_is_small_complete_and_not_zipped'): PILOT_BUNDLE,
    ('test_pilot760_g4.py', 'test_packaged_ids_and_notebook_policy'): PILOT_BUNDLE,
    ('test_pilot_training_records.py', 'test_export_pool_scope_deduplication_and_source_weights'): PILOT_RECORDS,
    ('test_pilot_training_records.py', 'test_sql_message_keeps_json_and_omits_python_registry'): PILOT_RECORDS,
    ('test_pilot_training_records.py', 'test_replayed_export_has_wire_contract_and_balanced_sources'):
        'training/pilot_records_v1/replay/records_passed.jsonl',
    ('test_public9b_g4.py', 'test_generated_public_notebook_is_full_pipeline_and_one_model'):
        'khoa/drive_upload_g4_public1000_9b/khoa/colab_public1000_g4_9b.ipynb',
    ('test_train_lora_a100.py', 'test_factored_dataset_roundtrip_and_package_hashes'):
        'khoa/drive_upload_lora_a100_v1/khoa/lora_a100/dataset_factored.json',
}


def is_missing(relative: str) -> bool:
    return not (REPO / relative).exists()


collect_ignore = [name for name, need in MODULE_NEEDS.items() if is_missing(need)]


def pytest_report_header(config: pytest.Config) -> list[str]:
    return [f'not collected: {name} (needs local file {MODULE_NEEDS[name]})' for name in collect_ignore]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        need = TEST_NEEDS.get((Path(str(item.fspath)).name, item.name))
        if need and is_missing(need):
            item.add_marker(pytest.mark.skip(reason=f'needs local file {need}, which is not in Git'))

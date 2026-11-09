from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from build_pilot_training_records import code_context, messages_for, structural_flags
from evaluate import read_jsonl


def test_code_context_removes_examples_but_retains_structure():
    log = {'context': 'schema\nILLUSTRATIVE VERIFIED CODE PATTERNS (runtime rulebook takes priority):\n'
                      'EXAMPLE ANSWER\nMEASURED DATA STRUCTURE:\n{"rows":5}'}
    context = code_context(log)
    assert 'EXAMPLE ANSWER' not in context
    assert context == 'schema\nMEASURED DATA STRUCTURE:\n{"rows":5}'
    with pytest.raises(ValueError):
        code_context({'context': 'incomplete'})


def test_flags_hold_literal_output_and_unanswerable():
    flags = structural_flags("answer('number', 123)", {'type': 'number', 'answer': 123}, 'q1', 'biz1')
    assert 'literal_final_answer' in flags
    flags = structural_flags("unanswerable('No cost evidence')", {'type': 'unanswerable'}, 'q1', 'biz1')
    assert 'unanswerable_needs_source_evidence' in flags
    assert not structural_flags("answer('number', tables['sales']['amount'].sum())",
                                {'type': 'number', 'answer': 123}, 'q1', 'biz1')


def test_export_pool_scope_deduplication_and_source_weights():
    folder = ROOT.parent/'training/pilot_records_v1'
    records = read_jsonl(folder/'records_provisional.jsonl')
    pool = {row['id'] for row in read_jsonl(ROOT.parent/'training/train_pilot_pool_v1/questions.jsonl')}
    ids = [row['record_id'] for row in records]
    assert len(ids) == len(set(ids))
    assert len(records) > 200
    weights = defaultdict(float)
    for row in records:
        qid = row['provenance']['source_id']
        assert qid in pool
        weights[qid] += row['source_weight']
        assert row['quality']['gold_match']
        assert not row['quality']['flags']
        assert not row['quality']['semantic_verified']
        assert [m['role'] for m in row['messages']] == ['system', 'user', 'assistant']
        assert all(isinstance(m['content'], str) and m['content'] for m in row['messages'])
        assert 'gold_match' not in row['messages'][1]['content']
        assert 'gold_type' not in row['messages'][1]['content']
    assert all(abs(value-1) < 1e-9 for value in weights.values())


def test_sql_message_keeps_json_and_omits_python_registry():
    folder = ROOT.parent/'training/pilot_records_v1'
    record = next(row for row in read_jsonl(folder/'records_provisional.jsonl')
                  if row['provenance']['family'] == 'sql_plan')
    assert 'You generate DuckDB SELECT queries' in record['messages'][0]['content']
    assert '"primitive_registry"' not in record['messages'][1]['content']
    answer = json.loads(record['messages'][2]['content'])
    assert 'query' in answer and 'type' in answer


def test_replayed_export_has_wire_contract_and_balanced_sources():
    from datamate.contracts import contract_instruction
    folder = ROOT.parent/'training/pilot_records_v1/replay'
    rows = read_jsonl(folder/'records_passed.jsonl')
    training = read_jsonl(folder/'sft_replayed.jsonl')
    results = {r['record_id']: r for r in read_jsonl(folder/'results.jsonl')}
    assert len(rows) == len(training) > 200
    totals = Counter()
    for record in rows:
        assert results[record['record_id']]['passed']
        assert record['quality']['replay_passed']
        assert not record['quality']['semantic_verified']
        totals[record['provenance']['source_id']] += record['source_weight']
        stage = 'sql' if record['provenance']['family'] == 'sql_plan' else 'code'
        assert record['messages'][0]['content'].endswith('\n'+contract_instruction(stage))
    assert all(abs(value-1) < 1e-9 for value in totals.values())

"""Teacher SFT round 3: Claude-authored programs for the 48 test554 sources without any positive record.

Sources are gold-labeled training questions only (splits_v1/test, a training source since 10/11).
Each program in training/teacher_v1/claude_h2_programs/<qid>.py was written by Claude from the
question, the shop README/rulebook and the tables; it is executed twice in the production sandbox
and kept only when both runs match gold. Prompts are the exact archived 9B prompts of the
decomposition family: attempt-1 (generation) and the last repair prompt (repair), if any.

The output mixes the new records with the 74 prior H1 teacher records and deterministic rehearsal
(about 3 old : 1 new), ready for tools/build_teacher_train_upload.py.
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
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/'tools'))
from build_pilot_training_records import messages_for, structural_flags  # noqa: E402
from build_teacher_continuation_sft import choose  # noqa: E402
from build_lora_v2_train_upload import assert_no_holdout_sources  # noqa: E402
from datamate.contracts import contract_instruction  # noqa: E402
from datamate.sandbox import Sandbox  # noqa: E402
from datamate.sop import parse_time_expr  # noqa: E402
from evaluate import matches, read_jsonl  # noqa: E402
from unpack_sft import unpack  # noqa: E402

TEACHER = 'claude-opus-5-5'
RUN = ROOT/'results/collect_test554_a10040_20261110_003940_743430'
COLLECTION = REPO/'training/collect_test554_v1'
POOL = COLLECTION/'postprocess_gold'
PROGRAMS = REPO/'training/teacher_v1/claude_h2_programs'
H2 = REPO/'training/teacher_v1/h2_test554_ids.json'
H1_TEACHER = REPO/'training/teacher_v1/codex_verified_v3/sft_codex_verified.jsonl'
REHEARSAL_PACKED = ROOT/'collect1319_training_bundle/khoa/lora_v2_train/dataset_factored.json'
REHEARSAL_TEST554 = RUN/'postprocess_v1/continuation/sft_continuation.jsonl'
# Unanswerable programs carry no answer value; each prints the data range/columns it checked.
ALLOWED_FLAGS = {'unanswerable_needs_source_evidence'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_jsonl(path, rows):
    Path(path).write_text(''.join(json.dumps(r, ensure_ascii=False, allow_nan=False)+'\n' for r in rows), encoding='utf-8')


def prompts(log, chunk):
    """Exact inference prompts: chunk system prompt + code contract suffix (as llm.py sends it)."""
    system = (RUN/'chunks'/chunk/'system_prompt.txt').read_text(encoding='utf-8')
    rulebook = (COLLECTION/'chunks'/chunk/'rulebook.md').read_text(encoding='utf-8-sig')
    suffix = '\n' + contract_instruction('code')
    events = [e for e in log['events'] if e.get('stage') == 'code'
              and (e.get('payload') or {}).get('route_family') == 'decomposition']
    first = [e for e in events if not (e['payload'].get('feedback') or {})]
    repairs = [e for e in events if (e['payload'].get('feedback') or {})]
    out = []
    for task, chosen in (('generation', first[:1]), ('repair', repairs[-1:])):
        for event in chosen:
            # Only the prompt is reused; a failed generation may have no archived completion.
            msgs = messages_for(log, {**event, 'response': event.get('response') or 'unused'}, system, rulebook)[:2]
            if not msgs[0]['content'].endswith(suffix):
                msgs[0]['content'] += suffix
            out.append((task, msgs, event))
    if not out or out[0][0] != 'generation':
        raise ValueError('missing attempt-1 decomposition prompt')
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, default=REPO/'training/teacher_v1/claude_h2_continuation_v1')
    p.add_argument('--rehearsal_ratio', type=int, default=3)
    a = p.parse_args()
    if a.out.exists():
        raise FileExistsError(a.out)
    questions = {r['id']: r for r in read_jsonl(POOL/'questions.jsonl')}
    gold = {r['id']: r for r in read_jsonl(POOL/'answers.jsonl')}
    calendar = pd.read_csv(POOL/'calendar.csv'); rules = (POOL/'rulebook.md').read_text(encoding='utf-8-sig')
    hard = json.loads(H2.read_text(encoding='utf-8'))
    records, report, boxes = [], [], {}
    try:
        for index, entry in enumerate(hard, 1):
            qid = entry['id']; q = questions[qid]
            try:
                code = (PROGRAMS/f'{qid}.py').read_text(encoding='utf-8'); compile(code, '<claude-teacher>', 'exec')
                if q['business_id'] not in boxes:
                    boxes[q['business_id']] = Sandbox(REPO/'data_raw/train/data'/q['business_id'], calendar, rules)
                hints = parse_time_expr(q['question'], q['as_of_date'], calendar)
                runs = [boxes[q['business_id']].run(code, q['as_of_date'], 60, evidence_hints=hints) for _ in range(2)]
                for r in runs:
                    if r.get('error') or not r.get('answer') or not matches(r['answer'], gold[qid]):
                        raise ValueError('gold mismatch: ' + str(r.get('error') or r.get('answer'))[:300])
                if runs[0]['answer'] != runs[1]['answer']:
                    raise ValueError('replay differs')
                allowed = ALLOWED_FLAGS | ({'empty_output_needs_review'} if gold[qid]['type'] == 'unanswerable' else set())
                flags = set(structural_flags(code, runs[0]['answer'], qid, q['business_id'])) - allowed
                if flags:
                    raise ValueError('structural flags: ' + str(sorted(flags)))
                log_path = RUN/'chunks'/entry['chunk']/'logs'/f'{qid}.json'
                log = json.loads(log_path.read_text(encoding='utf-8'))
                for task, msgs, _ in prompts(log, entry['chunk']):
                    rid = hashlib.sha256(f'claude-h2-v1:{qid}:{task}:{sha(PROGRAMS/(qid+".py"))}'.encode()).hexdigest()[:24]
                    records.append({'record_id': rid, 'source_id': qid, 'business_id': q['business_id'], 'task': task,
                                    'source_weight': 1.0, 'messages': msgs + [{'role': 'assistant', 'content': code}],
                                    'provenance': {'teacher': TEACHER, 'teacher_pass': 'authored_verified', 'family': 'decomposition',
                                                   'log_sha256': sha(log_path), 'program_sha256': sha(PROGRAMS/(qid+'.py'))},
                                    'quality': {'gold_match': True, 'replayed': True, 'flags': sorted(set(structural_flags(code, runs[0]['answer'], qid, q['business_id'])))}})
                report.append({'source_id': qid, 'status': 'accepted', 'prediction': runs[0]['answer']})
            except Exception as exc:  # noqa: BLE001 - reported per source
                report.append({'source_id': qid, 'status': 'rejected', 'reason': str(exc)[:500]})
            print(f'[{index}/{len(hard)}] {qid} accepted_records={len(records)}', flush=True)
    finally:
        for box in boxes.values():
            box.close()
    if any(r['status'] != 'accepted' for r in report):
        raise ValueError('rejected sources: ' + str([r for r in report if r['status'] != 'accepted']))
    prior = read_jsonl(H1_TEACHER)
    a.out.mkdir(parents=True)
    restored = unpack(REHEARSAL_PACKED, a.out/'rehearsal_collect1319.jsonl') + read_jsonl(REHEARSAL_TEST554)
    taken = {r['source_id'] for r in records + prior}
    pool = [r for r in restored if r['source_id'] not in taken]
    old = choose(pool, len(records) * a.rehearsal_ratio)
    combined, ids = [], set()
    for row in records + prior + old:
        if row['record_id'] in ids:
            continue
        ids.add(row['record_id']); combined.append(row)
    per_source = Counter(r['source_id'] for r in combined)
    for row in combined:
        row['source_weight'] = 1 / per_source[row['source_id']]
    assert_no_holdout_sources(combined)
    (a.out/'rehearsal_collect1319.jsonl').unlink()
    write_jsonl(a.out/'sft_claude_h2_continuation.jsonl', combined)
    write_jsonl(a.out/'report.jsonl', report)
    manifest = {'version': 'claude-h2-continuation-sft-v1', 'teacher': f'{TEACHER} (new) + openai-codex-gpt-5.6 (prior H1)',
                'parent_run': 'lora_v2_a100_20261111_131000_934426', 'parent_checkpoint': 'adapter_final (checkpoint-0019 weights)',
                'public_baseline': 0.621, 'release_gate': 'keep only if public policy-current score >= 0.621',
                'new_sources': len({r['source_id'] for r in records}), 'new_records': len(records),
                'new_tasks': dict(Counter(r['task'] for r in records)),
                'new_gold_types': dict(Counter(gold[r['source_id']]['type'] for r in records)),
                'prior_teacher_records': len(prior), 'rehearsal_records': len(old), 'records': len(combined),
                'sources': len(per_source), 'tasks': dict(Counter(r['task'] for r in combined)),
                'holdout_check': 'no public_test or validation631 source_id (asserted)',
                'inputs_sha256': {'h2_ids': sha(H2), 'h1_teacher': sha(H1_TEACHER), 'rehearsal_packed': sha(REHEARSAL_PACKED),
                                  'rehearsal_test554': sha(REHEARSAL_TEST554)},
                'output_sha256': sha(a.out/'sft_claude_h2_continuation.jsonl'),
                'learning_rate': 2e-05, 'epochs': 1, 'semantic_review_complete': False,
                'warning': 'Test554 and train data are training sources; never report them as unseen evaluation.'}
    (a.out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in manifest.items() if k != 'inputs_sha256'}, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()

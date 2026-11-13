# Task for Codex: teacher-distilled SFT data (Claude) for the 9B, then train and evaluate

Created 11/11/2026 by Claude at the user's request. Deadline for the whole competition: **16/11 23:59**. Timebox for this task: data ready by end of 12/11, train and evaluate on 13/11. If it slips, stop and give priority to Docker on 2×5090 (see the end).

## 0. Goal and current baseline

- Current best full pipeline: 9B + LoRA continuation 102-step, public1000 **PA 0.609** (704 correct / 95 wrong / 201 abstain). Run: `khoa/results/public1000_lora_cont102_c0102_20261110_132406_452761`, adapter `khoa/results/lora_v2_a100_20261110_082011_743250/checkpoint-0102` (same weights as `adapter_final`). Analysis: `khoa/analysis/public1000_lora_cont102_20261110.md`.
- The 4B verifier experiment has ended. It does not transfer to public: at the threshold calibrated on validation (0.875), precision on public was only 43%. Do not put the 4B into the private solution. Best public file: `khoa/results/selector4b_20261110_180828_112799/merged/submission_selector_t950` = 0.613.
- Goal: **teach the 9B to solve the questions it is failing on** by having Claude write reference programs in the 9B's exact prompt format. Keep only programs whose answer matches gold and that still match on replay. Then SFT continuation from the cont102 adapter.

The user chose Claude as the teacher. Anthropic's terms restrict using outputs to train models that compete with Anthropic; that decision belongs to the user. Record `teacher: claude-opus-5-5` in every manifest.

## 1. Training data sources (gold available; public and validation never enter training)

| Group | Source | Size |
|---|---|---|
| H1 — train questions the 9B never solved | `training/teacher_v1/hard_collect1319_ids.jsonl` (built by Claude from local logs; fields `id, business_id, chunk, clusters, gold_type`) | **74** questions (number 46, percent 13, string 8, list 7), 15 businesses |
| H2 — test554 questions with no positive record | Recompute from the test554 collection run **on Drive** `MyDrive/ZAIC/khoa/results/collect_test554_<ts>/` (chunks `code_00*/logs`, `postprocess_v1`). Ask the user to download the run's `chunks/*/logs` + `system_prompt.txt` into local `khoa/results/`. A question is in H2 when no executed candidate matches gold (gold: `training/splits_v1/test/answers.jsonl`). | **29** questions (from the handoff of 10/11) |
| P — failed slots inside questions that were solved | Same logs (collect1319 is local: `khoa/results/collect1319_g4_coder_20261108_145817_172190/chunks/code_*/logs`; test554 from Drive). Slots whose final attempt produced no answer (runtime 35, timeout 18, generation 6, output 3, static 2 in collect1319) or a wrong answer (~273). | collect1319: **260** questions have ≥1 failed slot; test554: recompute |

Hard assertions in the code:
- No ID from `data_raw/public_test/questions.jsonl` may appear.
- No ID from `training/splits_v1/validation` may appear. Validation631 stays the regression set.

## 2. Task packets — the exact prompt the 9B sees at inference

New script `khoa/tools/build_teacher_packets.py`.

- Rebuild the messages with `tools/build_pilot_training_records.messages_for(log, code_event, system, rulebook)`, the same way `tools/collect1319_postprocess.py` (around lines 95–130) builds them.
  - `system` comes from the chunk's `system_prompt.txt`; `rulebook` is the split's rulebook.
  - Every `code` event in the log has `payload` (`route_family`, `strategy_instruction`, `probe_observations`, `feedback`, …), so the prompt is reproducible byte for byte.
- Packet types:
  - `generation` (H1, H2): one packet per route family (`pandas_schema`, `sql_plan`, `decomposition`), taken from the family's attempt-1 code event.
  - `generation_failed_family` (P): the attempt-1 prompt of the failing family.
  - `repair` (P, and the failed attempts of H1/H2): the repair event's prompt, i.e. `payload.feedback` containing the failed code and error. The target is a repaired program **in the same family**.
- Packet fields: `packet_id, source_id, business_id, split(train|test554), family, kind, messages[system,user], log_path, log_sha256`. **No gold in the packet.**
- Expected volume: H1+H2 ≈ 103 × 3 ≈ 309, P ≈ 300–450. Total about 600–750 packets.

## 3. Calling the teacher — `khoa/tools/run_teacher_claude.py`

- **Message Batches API** (50% cost, asynchronous): `client.messages.batches.create(requests=[{custom_id, params}])`. Poll `client.messages.batches.retrieve(id).processing_status` until it is `"ended"`, then read `client.messages.batches.results(id)`. **Key results by `custom_id`**, never by position.
- `model="claude-opus-5-5"`, `max_tokens=16000`, `output_config={"effort": "high"}`.
  - Opus 5.5 always thinks; do not send `thinking: disabled` (returns a 400).
  - Do not send `temperature`.
  - Take only the `text` blocks from `content`.
  - Drop and log any `stop_reason` of `refusal` or `max_tokens`.
  - The `fallbacks` parameter does not work on Batches; leave it out.
- Prompt caching: put a fixed, teacher-only system block first with `cache_control: {"type": "ephemeral"}`. Its content: you are writing the reference completion for a smaller model; return exactly the format the task requests (the code/SQL block that the 9B pipeline parses), with no explanation; never hard-code the answer value; compute everything from the tables. After it, place the 9B's original `system` unchanged. The `user` message stays exactly the 9B's.
  - **The SFT record stores the 9B's original system/user messages**, not the teacher block.
- Credentials: `ANTHROPIC_API_KEY` taken from `khoa/remote/.state` (never commit, never print). Or check `ant auth status`.
- Pass A (blind): 2 samples per packet. Pass B (rationalization, STaR-style), only for H1/H2 questions that pass A did not solve: add a teacher-only hint "the expected answer is <gold>; write a program that computes it from the data", and set `teacher_pass: "hinted"`.
- **Cost: before any real run, run a 10-packet dry run, report `usage` (input/cache/output tokens) and estimate the total cost. Stop and ask the user before running everything.**
  - Rough estimate from Claude: about 1,300 requests, 8–15K input tokens each, a few thousand output tokens; with Batches and caching, very roughly USD 80–100.
  - Measure from the dry run; do not trust this estimate.
- Save raw results to `training/teacher_v1/raw/` (local or Drive, not committed) with `custom_id, packet_id, model, usage, stop_reason, text`.

## 4. Verification — `khoa/tools/verify_teacher_outputs.py`

1. Parse the code/SQL from the teacher text **with the same parser the 9B pipeline uses**, so the record is something the 9B could have emitted.
2. Run it in the `datamate` sandbox on the business data (`data_raw/train/data`), the same way as `tools/replay_pilot_training_records.py` / the replay in collect1319 (same `as_of_date`, calendar and rulebook).
3. Accept only if all of these hold:
   - `evaluate.matches(prediction, gold)`;
   - **replay** gives the same answer a second time;
   - `structural_flags` raises nothing (`literal_final_answer`, `source_identifier_in_code`);
   - for `hinted`, no numeric or string literal equal to the gold value appears in the code.
4. Gold `unanswerable` is accepted only when the teacher's answer is also `unanswerable` with a data-based reason.
5. Report per group (H1/H2/P) × pass (A/B) × family: number of packets, number accepted, failure reasons.

## 5. SFT data and training

- Record schema identical to the continuation dataset:
  - fields `record_id, source_id, business_id, task (generation|repair), messages[system,user,assistant], provenance{teacher, teacher_pass, packet_id, log_sha256}, quality{gold_match, replayed, flags}`;
  - the assistant content is the parsed program, in the exact output format of the 9B.
- At most 3 records per `source_id`. Deduplicate by code hash.
- Mix with **rehearsal** at about 1 new : 3 old, sampled deterministically (fixed seed):
  - `collect1319_training_bundle/.../dataset_factored.json` (3,989 records, SHA `40e86a1d…`);
  - `test554_continuation_training_bundle` (1,618 records, SHA `12751f…`).
- Write the dataset and `DATA_MANIFEST.json`: counts per group/pass/task/family, SHA256, `teacher: claude-opus-5-5`, `semantic_review_complete: false`.
- Bundle it like `test554_continuation_training_bundle`. Notebook `colab_train_lora_v2_a100.ipynb` with:
  - `--init_adapter MyDrive/ZAIC/khoa/results/lora_v2_a100_20261110_082011_743250/adapter_final`
  - `--learning_rate 0.00002 --epochs 1 --grad_accum 16 --rank 16 --mode auto`
  - A100 80GB (BF16 LoRA).
  - This is a new run (data SHA changed); do not `--resume`.

## 6. Evaluation (keep the adapter only if it beats 0.609)

1. Validation631 with `colab_lora_v2_full631_a10040.ipynb`, on the same source as the public run.
   - `ADAPTER_SUBDIR` must be the **last checkpoint** (`checkpoint-NNNN` has `checkpoint_state.json`; `adapter_final` does not, and the notebook asserts it exists).
   - Compare against checkpoint100 (605 correct / 10 wrong / 16 abstain).
2. Public1000 with `khoa/colab_public1000_lora.ipynb` (package builder `tools/build_public_lora_upload.py`).
   - Set `TRAIN_RUN_NAME` to the new run and `ADAPTER_SUBDIR` to the last checkpoint.
   - About 3.8 h on A100 40GB.
3. Report C/W/A (derived from the PA the user reports), the change versus 0.609 by business and by path (`tools/analyze_abstain.py`, comparing per ID with the 0.609 submission).
   - Keep the adapter only if public ≥ 0.609 and validation shows no clear regression in wrong answers.

## 7. Constraints (unchanged)

- No gold at inference. No logic keyed to a business or question ID. Do not modify `data_raw/` or the original README.
- Do not commit data, raw logs, weights or keys. Commit only scripts, small manifests and documentation, and only when the user asks.
- Public scores are used only at group/policy level. The user decides every public submission (limit 5 per day).

## 8. Parallel work that must not be dropped

- Docker for the private solution on 2×RTX 5090 32GB, based on the 0.609 pipeline: one 9B server, check VRAM/time against ~500 questions in 6h, and confirm |ΔPA| ≤ 0.03 between reruns.
  - The final solution is limited to 2 submissions.
- Group-level deterministic policy probes, ready to submit when the user agrees: `submit_public_policy_probes/`.
  - `policy_no_intent_release_code` releases 20 code vote winners that were blocked only because no intent could run (`datamate/agent.py:724`).
  - `policy_all_mismatch_release_code` releases 54.
  - If one gains, change the policy in the agent; that change carries over to private.

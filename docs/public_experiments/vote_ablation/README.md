# Public1000 9B — vote/abstain experiments

User-reported scores: **base=0.56000; rescue_code2=0.53900;
base_guard_code2=0.54100; pair_sql_decomposition=0.50900;
fast_direct_only=0.42100; code_paths_only=0.13900; abstain_sql_fallback=0.45900**.
All submission variants are now in this folder. The old follow-up folder was
moved under `followup_provenance` to retain its original manifest/notes.
Read **SCORES_AND_CONCLUSIONS.md** for current conclusions. The submission order
below is historical: base0.560 remains best among scored files.

## Ba bản mới: tách path và thử SQL fallback

## Thử min2 tính chung intent + code

File mới: **submission_mixed_intent_code_min2.jsonl**.
810trả lời/190abstain; so base0.560: thêm75, rút1, không đổi giá trị đáp án cũ.
Phiếu đã lưu của ruleintent, intent9B và3code được tính ngang nhau; cần ít nhất
2phiếu thuộc2family, nhóm thắng duy nhất; bỏ điều kiện thắng phải khớpintent.
Áp dụng min2 cảsố0/rỗng (base trước đó cần3); hòa2–2 vẫnabstain.
451câu fast/direct giữ nguyên. Không ép chạycode ở các câu fast đã trả.

Đây là **tối đa5phiếu**, không phải câu nào cũng đủ5: chỉ31/549câu code-bearing
có5phiếu hợp lệ. Câu còn lại thiếuintent, intentđồngthuận đượcgộp1metric hoặc
slotcode lỗi. Không sinhintent/code bổ sung, không dùnggold, không đổi runtime.
Base đã dùngmin2 cho đápánthường; khác biệt chính ở đây là bỏintentgate,
hạzero/rỗng về2 và áp trực tiếp kết quảvote tại nhánhcode.
Chi tiết từngID và hash: `mixed_intent_code_min2_manifest.json`.

## Tách path và SQL fallback đã chấm

Đã chấm: fast/direct436đúng15sai (96.67% precision), code/fast+code212đúng73sai
(74.39%). SQLfallback thêm191câu có45đúng146sai (23.56%), làm mất0.101PA.
Giữbase0.560; các hướng dẫn trước khi có điểm bên dưới được giữ làm lịch sử.

| File | Trả lời | Abstain | Mục tiêu |
|---|---:|---:|---|
| submission_fast_direct_only.jsonl | 451 | 549 | Chỉ giữ fast158direct +293intent |
| submission_code_paths_only.jsonl | 285 | 715 | Chỉ giữ161code +124fast+code |
| submission_abstain_sql_fallback.jsonl | 927 | 73 | Giữ736đáp ánbase, thêm191đáp ánSQL ở các câuabstain |

Hai bản táchpath là hai phần bù nhau của base, không đổi giá trị đáp án.
`fast+code` được tính toàn bộ vào nhómcode theo path cuối cùng, không phải chứng
minh giá trị cuối cùng luôn do chương trình sinh ra. Hai điểmpublic cộng lại
phải bằng0.560 (trong độ chính xác cổng chấm). Với số trả lờiN, điểmS:
`đúng=(N+1000*S)/2`, `sai=(N-1000*S)/2`.

SQL fallback lấy đáp án cuối hợp lệ của slotSQL nếu baseabstain ở code/fast+code,
kể cả khi vote có nhóm thắng nhưng bịintentgate chặn. Chấp nhận cảSQLsingleton,
zero/rỗng/unanswerable; cố ý bỏ đồng thuận vàzeroguard để đo đúng giả thuyết.
SQL lỗi/không có đáp án/abstain thì vẫnabstain. Không thay đáp ánbase đã trả.
191câu thêm đã được suy ra45đúng/146sai từ điểm người dùng báo. Trên
dev99, SQLfallback trước đó làm giảmPA0.7071→0.6768.

`path_variants_manifest.json` lưu hash, từngID vàbefore/after. Nộp đúngfilename
và ghi điểm tương ứng; không có goldpublic, không inference mới.

Source: `khoa/results/public1000_g4_9b_20261107_054444_731455`.
All files contain exactly 1000 public IDs in question order. No new model calls,
no public labels read. Original run/submission and scored 0.455 file are unchanged.

## Recommended submission order

1. **submission_base.jsonl** — original predictions, reserialized only. 736 answered,
   264 abstain. Obtain this score before interpreting any policy experiment.
2. **submission_rescue_code2.jsonl** — keep all original answers; fill 57 abstains
   only when >=2 different actual code families agree (zero/empty needs 3).
   793 answered, 207 abstain. This isolates the intent gate/mixed-vote blockage.
3. **submission_pure_code2.jsonl** — on code-bearing paths, ignore intent votes and
   intent post-gate; use independent program vote only. 767 answered, 233 abstain.
   Relative to base: add57, remove26, replace1. Relative to rescue: remove26, replace1.
4. If submissions remain, compare pair files below to identify useful agreements.

| File | Answered | Abstain | Changes versus base |
|---|---:|---:|---|
| submission_base.jsonl | 736 | 264 | none |
| submission_base_guard_code2.jsonl | 709 | 291 | remove27 only |
| submission_rescue_code2.jsonl | 793 | 207 | add57 |
| submission_pure_code2.jsonl | 767 | 233 | add57/remove26/replace1 |
| submission_pair_sql_decomposition.jsonl | 645 | 355 | add26/remove117/replace1 |
| submission_pair_sql_pandas.jsonl | 643 | 357 | add21/remove114 |
| submission_pair_python.jsonl | 627 | 373 | add22/remove131 |
| submission_unanimous3.jsonl | 589 | 411 | add12/remove159 |

Fast and direct paths (451 questions) remain fixed in every variant. On the 549
code/fast+code questions, pair experiments accept answers only when both named
program families agree; the third family and intent votes are excluded.
Zero/empty still needs 3 votes, so pair experiments necessarily abstain on those.
Unanimous3 requires all three program families, with no intent vote/gate.
These are archived-candidate replays: do not interpret them as measured latency
or quality of running only two generators. Errors/repairs/timeouts remain as logged.

## What each score means

PA=(correct-wrong)/1000. Score differences measure net effect of changed rows.
For rescue versus base, only57 abstains become answers. If both scores are exact:

```text
net = 1000 * (score_rescue - score_base)
correct_added = (57 + net) / 2
wrong_added   = (57 - net) / 2
```

For comparisons with removed/replaced answers, a score difference is not enough to
recover every correct/wrong count. Pair policies overlap in the answers they use;
their scores measure these policies, not accuracy of a single model/family.
No variant is claimed better before scoring. Report the exact filename and score.

The development99 replay is in `khoa/analysis/vote_ablation_dev99_v1/variants_manifest.json`.
It favors K3/min2 (PA0.7071) over pair policies (0.495–0.545) and unanimous3 (0.4242),
but this training diagnostic does not establish which policy wins on public.

`variants_manifest.json` contains hashes, every changed ID with before/after,
abstain diagnostics and slot errors. Selection logic is in
`khoa/tools/public_vote_ablation.py`, shared by public and dev replay.

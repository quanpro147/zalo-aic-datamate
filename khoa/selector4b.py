"""Qwen3.5-4B answer verifier for questions the 9B agent abstained on (LEVER / GenRM style).

Pointwise: (question, one executed candidate + its code/stdout/vote features) -> "Yes"/"No".
Per question the candidate with the highest P(Yes) is released only if P(Yes) >= threshold;
otherwise the original abstain is kept. The verifier never creates answers: every candidate is
an answer already executed by the 9B pipeline (code cluster or metric intent).

Subcommands (GPU ones import torch lazily, so prompt helpers are CPU-testable):
  train      --data train.jsonl --model DIR --output RUN
  score      --items items.jsonl --model DIR --adapter RUN/adapter_final --out scores.jsonl
  calibrate  --scores calib_scores.jsonl --out calibration.json
  merge      --base submission.jsonl --scores public_scores.jsonl --calibration calibration.json
             --questions questions.jsonl --out_dir DIR
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import time

SYSTEM = ('Bạn là bộ kiểm định đáp án cho trợ lý phân tích dữ liệu bán hàng của cửa hàng Việt Nam. '
          'Cho một câu hỏi và MỘT đáp án ứng viên đã được tính bằng code trên dữ liệu thật, hãy đánh giá '
          'đáp án có đúng với ý câu hỏi không: đúng khoảng thời gian, đúng chỉ số, đúng bộ lọc, đúng đơn vị và kiểu đáp án. '
          'Chỉ trả lời "Yes" hoặc "No".')
CODE_CHARS = 2600
STDOUT_CHARS = 700


def compact(value, limit=600):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= limit else text[:limit]+'…'


def candidate_prompt(item: dict, cand: dict) -> str:
    """Shared train/inference rendering. `item` = question-level, `cand` = one candidate."""
    n = len(item['candidates'])
    lines = [
        f"Câu hỏi: {item['question']}",
        f"Ngày hiện tại (as_of_date): {item.get('as_of_date')}",
        f"Số ứng viên khác nhau: {n}; số slot code chạy ra đáp án: {item.get('executed_slots')}/{item.get('slots')}",
        '',
        f"Đáp án ứng viên: {compact(cand['answer'])}",
        f"Số phiếu: {cand['votes']}; nhóm cách giải: {', '.join(cand.get('families') or []) or 'không có'}",
        f"Khớp đáp án thư viện chỉ số (intent): {'có (' + ', '.join(cand['intent_labels']) + ')' if cand.get('intent_labels') else 'không'}",
        f"Đáp án bằng 0/rỗng: {'có' if cand.get('zero_like') else 'không'}",
    ]
    if item.get('intent_answers'):
        lines.append('Đáp án từ thư viện chỉ số: ' + '; '.join(f"{k}={compact(v, 200)}" for k, v in item['intent_answers'].items()))
    others = [compact(c['answer'], 160) + f" ({c['votes']} phiếu)" for c in item['candidates'] if c is not cand]
    if others:
        lines.append('Các ứng viên khác: ' + ' | '.join(others[:4]))
    if cand.get('code'):
        lines += ['', 'Code đã chạy:', cand['code'][:CODE_CHARS]]
    if cand.get('stdout'):
        lines += ['', 'Stdout (cuối):', cand['stdout'][-STDOUT_CHARS:]]
    lines += ['', 'Đáp án ứng viên này có đúng không? Trả lời Yes hoặc No.']
    return '\n'.join(lines)


def messages(item, cand):
    return [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': candidate_prompt(item, cand)}]


def read_jsonl(path):
    return [json.loads(x) for x in Path(path).read_text(encoding='utf-8-sig').splitlines() if x.strip()]


def write_jsonl(path, rows):
    Path(path).write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows), encoding='utf-8')


# ---------------------------------------------------------------- GPU helpers
def disable_torchao_dispatcher():
    """Same fix as train_lora_a100.configure_lora_backends: PEFT probes Colab's old torchao
    (0.10) even for plain BF16 Linear layers and raises. We never use TorchAO; disable only
    that dispatcher inside this process, no package is modified."""
    from importlib import import_module
    dispatcher = import_module('peft.tuners.lora.torchao')
    if not hasattr(dispatcher, 'is_torchao_available'):
        raise RuntimeError('PEFT TorchAO dispatcher API changed; check pinned PEFT version')
    dispatcher.is_torchao_available = lambda: False


def load_model(model_dir, adapter=None, trainable=False, rank=16):
    import os
    os.environ.setdefault('USE_HUB_KERNELS', '0')
    import torch
    from transformers import AutoTokenizer, AutoModelForImageTextToText, AutoModelForCausalLM
    tok = AutoTokenizer.from_pretrained(model_dir)
    kwargs = {'dtype': torch.bfloat16, 'device_map': {'': 0}, 'attn_implementation': 'sdpa'}
    try:   # Qwen3.5 checkpoints are multimodal (same loader as the 9B trainer); text-only fallback
        model = AutoModelForImageTextToText.from_pretrained(model_dir, **kwargs)
    except ValueError:
        model = AutoModelForCausalLM.from_pretrained(model_dir, **kwargs)
    if not str(getattr(model.config, 'model_type', '')).startswith('qwen3_5'):
        raise ValueError('Expected a qwen3_5 checkpoint, got '+str(model.config.model_type))
    print('Loaded', type(model).__name__, model.config.model_type, flush=True)
    model.config.use_cache = False
    if adapter or trainable:   # a merged checkpoint (Docker inference) needs no PEFT at all
        disable_torchao_dispatcher()
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, str(adapter), is_trainable=trainable)
    elif trainable:
        from peft import LoraConfig, get_peft_model
        # Decoder linear layers only (incl. hybrid linear-attention projections); no vision tower, no lm_head.
        targets = [n for n, m in model.named_modules()
                   if isinstance(m, torch.nn.Linear) and '.layers.' in n
                   and ('language_model.' in n or n.startswith('model.layers.')) and 'visual' not in n]
        if not targets:
            raise RuntimeError('No language decoder linear modules found')
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
        model.enable_input_require_grads()
        model = get_peft_model(model, LoraConfig(r=rank, lora_alpha=2*rank, lora_dropout=0.05,
                                                 target_modules=targets, bias='none', task_type='CAUSAL_LM'))
    return tok, model


def yes_no_ids(tok):
    ids = []
    for word in ('Yes', 'No'):
        enc = tok.encode(word, add_special_tokens=False)
        if not enc:
            raise ValueError(f'{word!r} encodes to no token')
        if len(enc) != 1:   # train and score use the same first token, so this stays consistent
            print(f'WARNING: {word!r} -> {enc}; using first token', flush=True)
        ids.append(enc[0])
    if ids[0] == ids[1]:
        raise ValueError('Yes/No share the first token')
    return ids


def prompt_ids(tok, msgs, max_tokens):
    text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    ids = tok.encode(text, add_special_tokens=False)
    if len(ids) > max_tokens:   # keep the head (question, features) and the tail (instruction)
        ids = ids[:max_tokens-200] + ids[-200:]
    return ids


def train(a):
    import torch
    import torch.nn.functional as F
    random.seed(a.seed); torch.manual_seed(a.seed)
    rows = read_jsonl(a.data)
    a.output.mkdir(parents=True, exist_ok=True)
    tok, model = load_model(a.model, trainable=True, rank=a.rank)
    yes, no = yes_no_ids(tok)
    enc = [{'ids': prompt_ids(tok, r['messages'], a.max_tokens), 'label': int(r['label']), 'w': float(r.get('weight', 1.0)),
            'qid': r['qid']} for r in rows]
    pos = sum(e['label'] for e in enc); neg = len(enc)-pos
    for e in enc:   # balance classes: each class carries half of the loss mass
        e['w'] *= (len(enc)/(2*pos) if e['label'] else len(enc)/(2*neg))
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01)
    steps = math.ceil(len(enc)/a.grad_accum)*a.epochs
    warm = max(1, steps//10)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min((s+1)/warm, max(0.0, (steps-s)/max(1, steps-warm))))
    config = {k: str(v) if isinstance(v, Path) else v for k, v in vars(a).items() if k != 'func'}
    config.update(records=len(enc), positives=pos, negatives=neg, optimizer_steps=steps,
                  max_prompt_tokens=max(len(e['ids']) for e in enc))
    (a.output/'train_config.json').write_text(json.dumps(config, indent=2), encoding='utf-8')
    print(json.dumps(config, ensure_ascii=False), flush=True)
    model.train(); step = 0; started = time.monotonic()
    with (a.output/'training_log.jsonl').open('a', encoding='utf-8') as log:
        for epoch in range(a.epochs):
            order = list(range(len(enc))); random.Random(a.seed+epoch).shuffle(order)
            for b in range(0, len(order), a.grad_accum):
                batch = order[b:b+a.grad_accum]; total = 0.0
                for i in batch:
                    e = enc[i]
                    ids = torch.tensor([e['ids']], device='cuda')
                    with torch.autocast('cuda', dtype=torch.bfloat16):
                        out = model(input_ids=ids, attention_mask=torch.ones_like(ids),
                                    logits_to_keep=1, use_cache=False)
                    logits = out.logits[0, -1, [yes, no]].float()
                    target = torch.tensor(0 if e['label'] else 1, device='cuda')
                    loss = F.cross_entropy(logits[None], target[None])*e['w']/len(batch)
                    loss.backward(); total += loss.item()
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step(); sched.step(); opt.zero_grad(set_to_none=True); step += 1
                entry = {'step': step, 'steps': steps, 'epoch': epoch, 'loss': total,
                         'lr': sched.get_last_lr()[0], 'seconds': round(time.monotonic()-started, 1)}
                log.write(json.dumps(entry)+'\n'); log.flush()
                if step % 10 == 0 or step == steps:
                    print(json.dumps(entry), flush=True)
    final = a.output/'adapter_final'
    model.save_pretrained(final); tok.save_pretrained(final)
    (a.output/'train_status.json').write_text(json.dumps({'status': 'completed', 'steps': step,
        'records': len(enc), 'seconds': round(time.monotonic()-started, 1)}, indent=2), encoding='utf-8')
    print('saved', final, flush=True)


def score(a):
    import torch
    tok, model = load_model(a.model, adapter=a.adapter)
    model.eval(); yes, no = yes_no_ids(tok)
    items = read_jsonl(a.items); out = []
    started = time.monotonic()
    with torch.no_grad():
        for n, item in enumerate(items, 1):
            probs = []
            for cand in item['candidates']:
                ids = torch.tensor([prompt_ids(tok, messages(item, cand), a.max_tokens)], device='cuda')
                with torch.autocast('cuda', dtype=torch.bfloat16):
                    logits = model(input_ids=ids, attention_mask=torch.ones_like(ids), logits_to_keep=1,
                                   use_cache=False).logits[0, -1, [yes, no]].float()
                probs.append(torch.softmax(logits, -1)[0].item())
            out.append({'qid': item['qid'], 'p_yes': probs,
                        'labels': [c.get('label') for c in item['candidates']] if 'label' in item['candidates'][0] else None,
                        'pipeline_abstained': item.get('pipeline_abstained'),
                        'answers': [c['answer'] for c in item['candidates']]})
            if n % 20 == 0 or n == len(items):
                print(f'[{n}/{len(items)}] scored, {time.monotonic()-started:.0f}s', flush=True)
    write_jsonl(a.out, out)


def best(row):
    i = max(range(len(row['p_yes'])), key=lambda k: row['p_yes'][k])
    ranked = sorted(row['p_yes'], reverse=True)
    return i, ranked[0], ranked[0]-(ranked[1] if len(ranked) > 1 else 0.0)


def curve(rows, thresholds):
    res = []
    for t in thresholds:
        c = w = 0
        for r in rows:
            i, p, _ = best(r)
            if p >= t:
                c += bool(r['labels'][i]); w += not r['labels'][i]
        res.append({'threshold': t, 'released': c+w, 'correct': c, 'wrong': w,
                    'precision': round(c/(c+w), 4) if c+w else None, 'net': c-w})
    return res


def calibrate(a):
    rows = [r for r in read_jsonl(a.scores) if r['labels'] is not None]
    hard = [r for r in rows if r.get('pipeline_abstained')]
    multi = [r for r in rows if len(r['p_yes']) >= 2 or r.get('pipeline_abstained')]
    grid = [round(0.5+0.025*i, 3) for i in range(20)]
    report = {'questions': len(rows), 'pipeline_abstained': len(hard), 'hard_or_multi': len(multi),
              'oracle_any_correct_hard_or_multi': sum(any(r['labels']) for r in multi),
              'curve_hard_or_multi': curve(multi, grid), 'curve_pipeline_abstained': curve(hard, grid),
              'curve_all': curve(rows, grid)}
    # Pick the lowest threshold whose precision on hard+multi stays >= target with enough support;
    # PA gains only when precision > 0.5, the target leaves margin for public distribution shift.
    # Public candidates are abstains only, so calibrate on validation abstains; fall back to hard+multi.
    chosen, basis = None, None
    for name in ('curve_pipeline_abstained', 'curve_hard_or_multi'):
        for point in report[name]:
            if point['released'] >= a.min_released and point['precision'] is not None and point['precision'] >= a.target_precision:
                chosen, basis = point['threshold'], name; break
        if chosen is not None:
            break
    report['threshold_basis'] = basis
    report['target_precision'] = a.target_precision
    report['threshold'] = chosen if chosen is not None else a.fallback_threshold
    report['threshold_source'] = 'calibrated' if chosen is not None else 'fallback'
    Path(a.out).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('questions', 'pipeline_abstained', 'hard_or_multi',
                      'oracle_any_correct_hard_or_multi', 'threshold', 'threshold_source')}, indent=2))
    for point in report['curve_hard_or_multi']:
        print(point)


def merge(a):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from prepare_submission import prepare
    base = {r['id']: r for r in read_jsonl(a.base)}
    scores = {r['qid']: r for r in read_jsonl(a.scores)}
    cal = json.loads(Path(a.calibration).read_text(encoding='utf-8'))
    thresholds = sorted({float(cal['threshold']), *[float(x) for x in a.extra_thresholds]})
    a.out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for t in thresholds:
        rows = []; released = []
        for qid, row in base.items():
            s = scores.get(qid)
            if row.get('type') == 'abstain' and s:
                i, p, margin = best(s)
                if p >= t:
                    row = {'id': qid, **s['answers'][i]}
                    released.append({'id': qid, 'p_yes': round(p, 4), 'margin': round(margin, 4), 'answer': s['answers'][i]})
            rows.append(row)
        name = f'submission_selector_t{int(round(t*1000)):03d}'
        working = a.out_dir/(name+'_working.jsonl'); write_jsonl(working, rows)
        out = a.out_dir/name/'submission.jsonl'; out.parent.mkdir(exist_ok=True)
        receipt = prepare(Path(a.questions), working, out, len(base))
        write_jsonl(out.parent/'released.jsonl', released)
        summary[name] = {'threshold': t, 'released': len(released), 'submission': str(out),
                         'sha256': receipt['submission_sha256'], 'types': receipt['types'],
                         'calibrated': t == float(cal['threshold'])}
    (a.out_dir/'merge_summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(); sub = p.add_subparsers(required=True)
    t = sub.add_parser('train'); t.set_defaults(func=train)
    t.add_argument('--data', type=Path, required=True); t.add_argument('--model', type=Path, required=True)
    t.add_argument('--output', type=Path, required=True); t.add_argument('--epochs', type=int, default=2)
    t.add_argument('--lr', type=float, default=1e-4); t.add_argument('--rank', type=int, default=16)
    t.add_argument('--grad_accum', type=int, default=16); t.add_argument('--max_tokens', type=int, default=3072)
    t.add_argument('--seed', type=int, default=20261111)
    s = sub.add_parser('score'); s.set_defaults(func=score)
    s.add_argument('--items', type=Path, required=True); s.add_argument('--model', type=Path, required=True)
    s.add_argument('--adapter', type=Path, default=None, help='omit for a merged verifier checkpoint')
    s.add_argument('--out', type=Path, required=True)
    s.add_argument('--max_tokens', type=int, default=3072)
    c = sub.add_parser('calibrate'); c.set_defaults(func=calibrate)
    c.add_argument('--scores', type=Path, required=True); c.add_argument('--out', type=Path, required=True)
    c.add_argument('--target_precision', type=float, default=0.75); c.add_argument('--min_released', type=int, default=8)
    c.add_argument('--fallback_threshold', type=float, default=0.9)
    m = sub.add_parser('merge'); m.set_defaults(func=merge)
    m.add_argument('--base', type=Path, required=True); m.add_argument('--scores', type=Path, required=True)
    m.add_argument('--calibration', type=Path, required=True); m.add_argument('--questions', type=Path, required=True)
    m.add_argument('--out_dir', type=Path, required=True)
    m.add_argument('--extra_thresholds', nargs='*', default=['0.8', '0.9'])
    a = p.parse_args(); a.func(a)


if __name__ == '__main__':
    main()

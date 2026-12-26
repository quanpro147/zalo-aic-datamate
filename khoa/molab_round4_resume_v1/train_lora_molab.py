"""Single-GPU pilot SFT for Qwen3.5: assistant-only loss, source-balanced LoRA.

Heavy GPU dependencies are imported only in main, so preprocessing helpers can
be tested on CPU. This is an experimental dataset, not a semantic certification.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import random
import time


def configure_lora_backends(import_module=None):
    """Disable only PEFT's unused TorchAO dispatcher for this training process.

    We support unquantized BF16 and bitsandbytes NF4, never TorchAoConfig.
    PEFT 0.21.2 probes an inherited torchao install even for ordinary Linear
    modules and raises on Colab's old version. No installed package is modified.
    """
    if import_module is None:
        from importlib import import_module
    dispatcher = import_module('peft.tuners.lora.torchao')
    if not hasattr(dispatcher, 'is_torchao_available'):
        raise RuntimeError('PEFT TorchAO dispatcher API changed; check pinned PEFT version')
    dispatcher.is_torchao_available = lambda: False
    print('LoRA backend: BF16 or bitsandbytes NF4; unused TorchAO dispatcher disabled in this process.', flush=True)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parent_adapter_identity(adapter, model, revision, rank):
    adapter=Path(adapter)
    config=json.loads((adapter/'adapter_config.json').read_text(encoding='utf-8'))
    training=json.loads((adapter.parent/'train_config.json').read_text(encoding='utf-8'))
    if training['model']!=model or training['revision']!=revision:
        raise ValueError('Parent adapter base model/revision differs')
    if config.get('base_model_name_or_path') not in (None,model) or config.get('r')!=rank:
        raise ValueError('Parent adapter model/rank differs')
    weights=sorted(adapter.glob('*.safetensors'))
    if not weights: raise ValueError('No parent adapter safetensors')
    return {'training_config_sha256':digest(adapter.parent/'train_config.json'),
            'files':{p.name:digest(p) for p in [adapter/'adapter_config.json',*weights]}}


def read_records(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    ids = [r['record_id'] for r in rows]
    if not rows or len(ids) != len(set(ids)):
        raise ValueError('Empty dataset or duplicate record IDs')
    for row in rows:
        if [m['role'] for m in row['messages']] != ['system', 'user', 'assistant']:
            raise ValueError('Expected exactly system/user/assistant: '+row['record_id'])
        if not row.get('source_id') or not row.get('business_id'):
            raise ValueError('Missing source provenance')
    return rows


def encode_record(tokenizer, row):
    # Render the generation prefix exactly, then append completion tokens. This
    # avoids relying on a template-specific {% generation %} assistant mask.
    # Empty thinking prefix matches non-thinking completions; hidden reasoning
    # was not captured as a training target and is not fabricated here.
    prompt = tokenizer.apply_chat_template(row['messages'][:2], tokenize=False,
                                           add_generation_prompt=True, enable_thinking=False)
    ids = tokenizer.encode(prompt, add_special_tokens=False)
    answer = row['messages'][2]['content']
    end = tokenizer.convert_tokens_to_ids('<|im_end|>')
    if not isinstance(end, int) or end == tokenizer.unk_token_id:
        raise ValueError('Qwen im_end token not found')
    completion = tokenizer.encode(answer, add_special_tokens=False) + [end]
    if not ids or len(completion) < 2:
        raise ValueError('Empty prompt or completion')
    return {'record_id': row['record_id'], 'source_id': row['source_id'],
            'business_id': row['business_id'], 'task': row['task'],
            'input_ids': ids+completion, 'prompt_length': len(ids),
            'completion_length': len(completion)}


def rebalance(rows):
    counts = Counter(row['source_id'] for row in rows)
    # All rows occur once per epoch; normalized importance weights make each
    # source contribute equal total mass without randomly dropping candidates.
    factor = len(rows)/len(counts)
    for row in rows:
        row['loss_weight'] = factor/counts[row['source_id']]
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model', default='Qwen/Qwen3.5-9B')
    parser.add_argument('--revision', default='c202236235762e1c871ad0ccb60c8ee5ba337b9a')
    parser.add_argument('--mode', choices=['auto', 'qlora', 'lora'], default='auto')
    parser.add_argument('--max_length', type=int, default=32768)
    parser.add_argument('--epochs', type=int, default=1)
    parser.add_argument('--grad_accum', type=int, default=16)
    parser.add_argument('--rank', type=int, default=16)
    parser.add_argument('--learning_rate', type=float, default=5e-5)
    parser.add_argument('--save_steps', type=int, default=10)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--resume', type=Path)
    parser.add_argument('--init_adapter', type=Path,
                        help='Warm-start a NEW run from an existing adapter; initialize a new optimizer')
    parser.add_argument('--preprocess_only', action='store_true')
    parser.add_argument('--output_created_by_notebook', action='store_true')
    parser.add_argument('--require_fast_kernels', action='store_true',
                        help='Fail before loading weights if CUDA kernels are missing or cannot backward')
    parser.add_argument('--portable_resume', action='store_true',
                        help='Resume an audited checkpoint after moving to another CUDA host')
    parser.add_argument('--stop_after_step', type=int,
                        help='Save and pause after this optimizer step (for bounded molab sessions)')
    args = parser.parse_args()
    if min(args.max_length, args.epochs, args.grad_accum, args.rank, args.save_steps) < 1:
        parser.error('Lengths, epochs, grad_accum, rank, save_steps must be positive')
    if args.output.exists() and not args.resume:
        if not args.output_created_by_notebook or any(
            path.name not in ('create_env.log', 'install_train.log', 'install_kernels.log', 'train_environment.log', 'unpack_sft.log', 'training.log')
            for path in args.output.iterdir()
        ):
            raise FileExistsError('Use a fresh output directory or --resume: '+str(args.output))
    args.output.mkdir(parents=True, exist_ok=bool(args.resume or args.output_created_by_notebook))

    if args.require_fast_kernels:
        os.environ['USE_HUB_KERNELS'] = '0'
    import torch
    from transformers import AutoTokenizer, AutoModelForImageTextToText, BitsAndBytesConfig
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    import torch.nn.functional as F

    configure_lora_backends()
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    tokenizer = AutoTokenizer.from_pretrained(args.model, revision=args.revision)
    raw = read_records(args.data)
    encoded, excluded = [], []
    for index, row in enumerate(raw, 1):
        item = encode_record(tokenizer, row)
        if len(item['input_ids']) > args.max_length:
            excluded.append({'record_id': item['record_id'], 'source_id': item['source_id'],
                             'tokens': len(item['input_ids']), 'reason': 'over_max_length_no_truncation'})
        else:
            encoded.append(item)
        if index % 25 == 0 or index == len(raw):
            print(f'[{index}/{len(raw)}] tokenize; kept={len(encoded)} excluded={len(excluded)}', flush=True)
    if not encoded:
        raise ValueError('No records fit max_length; inspect token_lengths.json')
    sources = rebalance(encoded)
    length_report = {
        'records_in': len(raw), 'records_kept': len(encoded), 'sources_kept': len(sources),
        'max_length': args.max_length, 'excluded': excluded,
        'lengths': [{'record_id': r['record_id'], 'tokens': len(r['input_ids']),
                     'completion_tokens': r['completion_length']} for r in encoded],
    }
    (args.output/'token_lengths.json').write_text(json.dumps(length_report, indent=2), encoding='utf-8')
    if args.preprocess_only:
        print('Preprocess complete; no model weights loaded.', flush=True)
        return
    kernel_report = None
    if args.require_fast_kernels:
        from train_kernels import preflight
        kernel_report = preflight()
        (args.output/'fast_kernel_preflight.json').write_text(json.dumps(kernel_report, indent=2), encoding='utf-8')
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('Requires a CUDA GPU with BF16 support')
    total_gib = torch.cuda.get_device_properties(0).total_memory/1024**3
    if total_gib < 38:
        raise RuntimeError(f'Requires A10040 or larger; detected {total_gib:.1f} GiB')
    mode = ('lora' if total_gib >= 70 else 'qlora') if args.mode == 'auto' else args.mode
    parent = parent_adapter_identity(args.init_adapter,args.model,args.revision,args.rank) if args.init_adapter else None
    config = {
        **{k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()
           if k not in ('resume', 'preprocess_only', 'portable_resume', 'stop_after_step')},
        'effective_mode': mode, 'data_sha256': digest(args.data),
        'trainer_sha256': digest(__file__),
        'records_kept': len(encoded), 'source_count': len(sources),
        'gpu': torch.cuda.get_device_name(0), 'gpu_gib': total_gib,
        'versions': {name: importlib.metadata.version(name) for name in ('torch', 'transformers', 'peft', 'accelerate', 'bitsandbytes')},
        'dataset_semantic_approval': False,
        'parent_adapter': parent,
        'torchao_dispatcher': 'disabled_unused_backend',
        'fast_kernels': ({k: kernel_report[k] for k in ('selected', 'versions')} if kernel_report else None),
        'targets': 'assistant completion only; non-thinking text targets, no hidden reasoning',
    }
    if args.resume:
        checkpoint = json.loads((args.resume/'checkpoint_state.json').read_text(encoding='utf-8'))
        if checkpoint['config'] != config:
            saved=checkpoint['config']
            keys=sorted(set(saved)|set(config))
            differences={key:{'checkpoint':saved.get(key),'current':config.get(key)}
                         for key in keys if saved.get(key)!=config.get(key)}
            # Moving a completed checkpoint between A100 and Blackwell changes
            # host metadata and absolute paths, not the training objective.
            # Hashes and every semantic/training hyperparameter remain strict.
            portable={'gpu','gpu_gib','versions','fast_kernels','output','data',
                      'init_adapter','trainer_sha256'}
            old_trainer='b1c0a777f1f14f215ff99f0272033e07dd77919000fb685fb078a27ff0678e2d'
            bad=set(differences)-portable
            identity_ok=(saved.get('data_sha256')==config.get('data_sha256') and
                         saved.get('parent_adapter')==config.get('parent_adapter') and
                         saved.get('trainer_sha256') in (old_trainer,config.get('trainer_sha256')))
            if not args.portable_resume or bad or not identity_ok:
                raise ValueError('Resume source/data/model/config/environment mismatch:\n'+
                                 json.dumps(differences,ensure_ascii=False,indent=2))
            migration={'allowed_environment_differences':differences,
                       'strict_keys_equal':sorted(set(keys)-portable),
                       'data_sha256':config['data_sha256'],
                       'parent_adapter':config['parent_adapter']}
            (args.output/'portable_resume_audit.json').write_text(
                json.dumps(migration,ensure_ascii=False,indent=2),encoding='utf-8')
            print('Portable resume audit passed: '+json.dumps(sorted(differences)),flush=True)
    else:
        checkpoint = None
    (args.output/'train_config.json').write_text(json.dumps(config, indent=2), encoding='utf-8')
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
                               bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16) if mode == 'qlora' else None
    load_kwargs = {'revision': args.revision, 'dtype': torch.bfloat16,
                   'device_map': {'': 0}, 'attn_implementation': 'sdpa'}
    if quant is not None:
        load_kwargs['quantization_config'] = quant
    print(f'Loading {args.model}@{args.revision}: {mode}, GPU={total_gib:.1f} GiB', flush=True)
    model = AutoModelForImageTextToText.from_pretrained(args.model, **load_kwargs)
    if model.config.model_type != 'qwen3_5':
        raise ValueError('This trainer is validated structurally for qwen3_5 only')
    model.config.use_cache = False
    model.config.text_config.use_cache = False
    if mode == 'qlora':
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True,
                                               gradient_checkpointing_kwargs={'use_reentrant': False})
    else:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
        model.enable_input_require_grads()
    # Target language decoder linear modules explicitly, including hybrid linear
    # attention projections. Do not attach adapters to vision encoder or lm_head.
    targets = [name for name, module in model.named_modules()
               if 'language_model.layers.' in name and isinstance(module, torch.nn.Linear)]
    if not targets:
        raise RuntimeError('No language decoder linear modules found; architecture changed')
    if args.init_adapter:
        model=PeftModel.from_pretrained(model,str(args.init_adapter),is_trainable=True)
        print('Warm-start: loaded parent adapter; optimizer and scheduler start fresh.',flush=True)
    else:
        model = get_peft_model(model, LoraConfig(r=args.rank, lora_alpha=2*args.rank,
                                               lora_dropout=0.05, target_modules=targets,
                                               bias='none', task_type='CAUSAL_LM'))
    model.train()
    model.print_trainable_parameters()
    (args.output/'target_modules.json').write_text(json.dumps(targets, indent=2), encoding='utf-8')
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=args.learning_rate, weight_decay=0.01)
    total_steps = math.ceil(len(encoded)/args.grad_accum)*args.epochs
    if args.stop_after_step is not None and not 1 <= args.stop_after_step <= total_steps:
        raise ValueError(f'--stop_after_step must be within 1..{total_steps}')
    warmup = max(1, math.ceil(total_steps*0.1))
    def lr_factor(step):
        return min((step+1)/warmup, max(0.0, (total_steps-step)/max(1, total_steps-warmup)))
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)

    def loss_for(row):
        ids = torch.tensor([row['input_ids']], dtype=torch.long, device='cuda')
        # Predict only assistant positions, rather than allocating a seq_len x
        # 248K-vocabulary logits tensor for the complete schema/context.
        positions = torch.arange(row['prompt_length']-1, ids.shape[1]-1, device='cuda')
        targets = ids[0, row['prompt_length']:]
        with torch.autocast('cuda', dtype=torch.bfloat16):
            output = model(input_ids=ids, attention_mask=torch.ones_like(ids),
                           logits_to_keep=positions, use_cache=False)
            logits = output.logits[0]
            if logits.shape[0] != targets.shape[0]:
                raise RuntimeError('Model does not honor tensor logits_to_keep')
            # Chunk CE to avoid FP32 expansion of every assistant logit at once.
            losses = [F.cross_entropy(logits[i:i+128].float(), targets[i:i+128], reduction='sum')
                      for i in range(0, len(targets), 128)]
            return torch.stack(losses).sum()/len(targets)

    if checkpoint is None:
        # Longest-sequence backward is a real memory/gradient smoke, without any
        # optimizer update. Restore RNG so it cannot change the training order.
        cpu_rng, gpu_rng = torch.get_rng_state(), torch.cuda.get_rng_state_all()
        longest = max(encoded, key=lambda row: len(row['input_ids']))
        begin = time.monotonic()
        torch.cuda.reset_peak_memory_stats()
        try:
            loss = loss_for(longest)
            if not torch.isfinite(loss):
                raise RuntimeError('Non-finite loss during memory smoke')
            loss.backward()
            if not any(p.grad is not None and p.grad.abs().max().item() > 0 for p in params):
                raise RuntimeError('LoRA gradients are zero/missing')
            smoke = {'tokens': len(longest['input_ids']), 'loss': loss.item(),
                     'seconds': time.monotonic()-begin,
                     'peak_allocated_gib': torch.cuda.max_memory_allocated()/1024**3}
            (args.output/'backward_smoke.json').write_text(json.dumps(smoke, indent=2), encoding='utf-8')
            print('Longest-sample backward passed: '+json.dumps(smoke), flush=True)
            del loss
        except torch.cuda.OutOfMemoryError:
            raise RuntimeError('Longest record does not fit. See token_lengths.json; use qlora or lower max_length in a NEW run. No prompt was truncated.')
        finally:
            optimizer.zero_grad(set_to_none=True)
            torch.set_rng_state(cpu_rng)
            torch.cuda.set_rng_state_all(gpu_rng)
            torch.cuda.empty_cache()

    global_step = 0
    start_epoch, start_batch = 0, 0
    if checkpoint is not None:
        from peft import load_peft_weights, set_peft_model_state_dict
        weights = load_peft_weights(str(args.resume), device='cuda')
        set_peft_model_state_dict(model, weights)
        state = torch.load(args.resume/'optimizer_state.pt', map_location='cpu', weights_only=False)
        optimizer.load_state_dict(state['optimizer'])
        scheduler.load_state_dict(state['scheduler'])
        torch.set_rng_state(state['cpu_rng'])
        torch.cuda.set_rng_state_all(state['gpu_rng'])
        global_step = checkpoint['global_step']
        start_epoch, start_batch = checkpoint['next_epoch'], checkpoint['next_batch']
    def save_checkpoint(next_epoch, next_batch):
        folder = args.output/f'checkpoint-{global_step:04d}'
        folder.mkdir(exist_ok=True)
        model.save_pretrained(folder, safe_serialization=True)
        tokenizer.save_pretrained(folder)
        torch.save({'optimizer': optimizer.state_dict(), 'scheduler': scheduler.state_dict(),
                    'cpu_rng': torch.get_rng_state(), 'gpu_rng': torch.cuda.get_rng_state_all()}, folder/'optimizer_state.pt')
        # Completion marker is written last. Incomplete checkpoints are never
        # eligible for auto-resume after a disconnect during Drive writes.
        marker = {'config': config, 'global_step': global_step, 'next_epoch': next_epoch, 'next_batch': next_batch}
        (folder/'checkpoint_state.json').write_text(json.dumps(marker, indent=2), encoding='utf-8')
        print(f'[{global_step}/{total_steps}] saved {folder}', flush=True)

    started = time.monotonic()
    optimizer.zero_grad(set_to_none=True)
    with (args.output/'training_log.jsonl').open('a', encoding='utf-8') as logfile:
        for epoch in range(start_epoch, args.epochs):
            order = list(range(len(encoded)))
            random.Random(args.seed+epoch).shuffle(order)
            batches = [order[i:i+args.grad_accum] for i in range(0, len(order), args.grad_accum)]
            for batch_index, batch in enumerate(batches):
                if epoch == start_epoch and batch_index < start_batch:
                    continue
                total_loss = 0.0
                for micro_index, index in enumerate(batch, 1):
                    row = encoded[index]
                    loss = loss_for(row)*row['loss_weight']/args.grad_accum
                    if not torch.isfinite(loss):
                        raise RuntimeError('Non-finite training loss')
                    loss.backward()
                    total_loss += loss.item()
                    del loss
                    processed = epoch*len(encoded)+batch_index*args.grad_accum+micro_index
                    print(f'[{processed}/{len(encoded)*args.epochs}] records; '
                          f'optimizer_step={global_step+1}/{total_steps}', flush=True)
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)
                global_step += 1
                entry = {'step': global_step, 'total_steps': total_steps, 'epoch': epoch,
                         'loss': total_loss, 'lr': scheduler.get_last_lr()[0],
                         'seconds': time.monotonic()-started,
                         'peak_allocated_gib': torch.cuda.max_memory_allocated()/1024**3}
                logfile.write(json.dumps(entry)+'\n'); logfile.flush()
                print(f'[{global_step}/{total_steps}] train loss={total_loss:.4f} elapsed={entry["seconds"]:.0f}s', flush=True)
                next_epoch = epoch+1 if batch_index+1 == len(batches) else epoch
                next_batch = 0 if next_epoch > epoch else batch_index+1
                pause_now = args.stop_after_step is not None and global_step >= args.stop_after_step
                if global_step % args.save_steps == 0 or global_step == total_steps or pause_now:
                    save_checkpoint(next_epoch, next_batch)
                if pause_now and global_step < total_steps:
                    status={'status':'paused','steps':global_step,'total_steps':total_steps,
                            'next_checkpoint':str(args.output/f'checkpoint-{global_step:04d}'),
                            'reason':'bounded_molab_segment','seconds':time.monotonic()-started}
                    (args.output/'train_status.json').write_text(json.dumps(status,indent=2),encoding='utf-8')
                    print(json.dumps(status,indent=2),flush=True)
                    return
    final = args.output/'adapter_final'
    model.save_pretrained(final, safe_serialization=True)
    tokenizer.save_pretrained(final)
    # Load adapter into the existing model to verify serialization without a
    # second 9B allocation. Behavior quality is measured later by sandbox eval.
    model.load_adapter(str(final), adapter_name='reload_check', is_trainable=False)
    model.set_adapter('reload_check')
    model.eval()
    with torch.no_grad():
        reload_loss = loss_for(min(encoded, key=lambda row: len(row['input_ids'])))
    if not torch.isfinite(reload_loss):
        raise RuntimeError('Reloaded adapter forward loss is non-finite')
    status = {'status': 'completed', 'steps': global_step, 'records': len(encoded),
              'sources': len(sources), 'adapter': str(final), 'mode': mode,
              'seconds': time.monotonic()-started, 'reload_forward_loss': reload_loss.item(),
              'validation_PA': 'not measured; requires inference pipeline'}
    (args.output/'train_status.json').write_text(json.dumps(status, indent=2), encoding='utf-8')
    print(json.dumps(status, indent=2), flush=True)


if __name__ == '__main__':
    main()

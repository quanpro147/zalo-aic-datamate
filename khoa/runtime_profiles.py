"""Deployment profiles; throughput must be validated on the target GPU.

KV cache được cấp bằng số byte tuyệt đối (--kv-cache-memory-bytes) thay vì tỷ lệ VRAM, nên
footprint mỗi server = weights + non-torch + activation + KV là như nhau trên mọi card.
Đo run173949 (vLLM 0.33, BF16): 9B weights+non-torch 18.95 GiB, activation 2.08 GiB ở prefill 8192;
4B 10.17 + 1.29 GiB ở prefill 4096. Peak KV đã dùng với 8 worker: 9B 3.7 GiB, 4B 1.3 GiB.

Cấu hình chốt 2026-11-03 (BF16, 6 worker, prefill 2048):
  9B ~ 18.95 + ~0.6 + KV 6.0 ~ 25.6 GiB;  4B ~ 10.17 + ~0.7 + KV 1.5 ~ 12.4 GiB;  tổng ~ 38 GiB.
=> Hai model cùng chạy trên một A100 40GB (~39.5 GiB dùng được), và mỗi model vừa một card 5090 32GB.
KV 1.5 GiB (~44k token) đủ cho 1 request dài 32768; khi nhiều câu gọi 4B cùng lúc vLLM có thể cho
request xếp hàng: chậm hơn chứ không đổi đáp án.
"""

# Ngân sách theo model, dùng chung mọi profile để thử trên Colab phản ánh đúng máy chấm.
MODEL_BUDGET = {
    'coder_kv_gib': 6.0, 'verifier_kv_gib': 1.5,
    'device_limit_gib': 30.0,
    'coder_max_num_batched_tokens': 2048, 'verifier_max_num_batched_tokens': 2048,
    'workers': 6, 'max_num_seqs': 6, 'max_model_len': 32768,
    'warmup_concurrency': 6, 'warmup_prompt_chars': 12000,
}

PROFILES = {
    # G4-only throughput experiment: the 4B is absent; memory is assigned to
    # 9B BF16 + prefix/KV cache. Not a 32GB grading-card footprint profile.
    'g4_coder': {
        **MODEL_BUDGET,
        'coder_gpu_memory': .90, 'verifier_gpu_memory': .05,
        'coder_pool_gib': 88.0, 'verifier_pool_gib': 1.0,
        'startup_reserve_mib': 1024, 'runtime_reserve_mib': 8192,
        'colocated_limit_gib': 92.0, 'device_limit_gib': 88.0,
        'coder_kv_gib': 64.0, 'verifier_kv_gib': 0.0,
        'coder_max_num_batched_tokens': 8192, 'verifier_max_num_batched_tokens': 2048,
        'workers': 8, 'max_num_seqs': 12, 'warmup_concurrency': 8,
    },
    # Một A100 40GB chứa cả hai model: dư ~1.5 GiB, nên reserve nhỏ.
    'a10040': {
        'coder_gpu_memory': .64, 'verifier_gpu_memory': .33,
        'coder_pool_gib': 26.5, 'verifier_pool_gib': 13.0,
        'startup_reserve_mib': 256, 'runtime_reserve_mib': 512,
        'colocated_limit_gib': 39.5,  # ước lượng tĩnh đã dư ~1 GiB (file gồm cả vision encoder không nạp)
        **MODEL_BUDGET,
    },
    'a10080': {
        'coder_gpu_memory': .55, 'verifier_gpu_memory': .30,
        'coder_pool_gib': 29.0, 'verifier_pool_gib': 24.0,
        'startup_reserve_mib': 1024, 'runtime_reserve_mib': 6144,
        'colocated_limit_gib': 78.0,
        **MODEL_BUDGET,
    },
    # Colab G4 = 1 x RTX PRO 6000 Blackwell 96GB (sm_120, như 5090). Chỉ để chạy chẩn đoán nhanh:
    # 12 worker thay vì 6, KV 16/6 GiB (peak đo ở 8 worker: 3.7/1.3 GiB) nên không preempt, prefill
    # chunk 8192/4096 (activation 9B đo 2.08 GiB ở 8192). Ước lượng ~37.5 + ~17.5 GiB << 95.6 GiB.
    # Không đại diện footprint 32GB của máy chấm (device_limit 48): dùng a10040/conservative cho việc đó.
    'g4': {
        'coder_gpu_memory': .55, 'verifier_gpu_memory': .30,
        'coder_pool_gib': 48.0, 'verifier_pool_gib': 26.0,
        'startup_reserve_mib': 1024, 'runtime_reserve_mib': 6144,
        'colocated_limit_gib': 92.0,
        **MODEL_BUDGET,
        'coder_kv_gib': 16.0, 'verifier_kv_gib': 6.0,
        'device_limit_gib': 48.0,
        'coder_max_num_batched_tokens': 8192, 'verifier_max_num_batched_tokens': 4096,
        'workers': 12, 'max_num_seqs': 12, 'warmup_concurrency': 12,
    },
    # Máy chấm 2 x 32GB: mỗi model một card.
    'conservative': {
        'coder_gpu_memory': .60, 'verifier_gpu_memory': .32,
        'coder_pool_gib': 29.0, 'verifier_pool_gib': 24.0,
        'startup_reserve_mib': 768, 'runtime_reserve_mib': 2048,
        'colocated_limit_gib': 30.0,
        **MODEL_BUDGET,
    },
}

MIN_TOTAL_MIB = {'g4_coder':90000,'g4': 90000, 'a10080': 70000, 'a10040': 38000, 'conservative': 0}


def profile_for_memory(total_mib):
    if total_mib >= MIN_TOTAL_MIB['a10080']: return 'a10080'
    if total_mib >= MIN_TOTAL_MIB['a10040']: return 'a10040'
    return 'conservative'


def resolve_settings(args, total_mib):
    name = args.profile
    if name == 'auto': name = profile_for_memory(total_mib)
    if total_mib < MIN_TOTAL_MIB[name]:
        raise ValueError(f'{name} profile requires >= {MIN_TOTAL_MIB[name]} MiB GPU VRAM. '
                         'Colab High RAM alone does not select a larger GPU.')
    defaults = PROFILES[name]
    for key in ('max_model_len','max_num_seqs','startup_reserve_mib','runtime_reserve_mib',
                'warmup_concurrency','warmup_prompt_chars','coder_pool_gib','verifier_pool_gib',
                'coder_kv_gib','verifier_kv_gib','device_limit_gib','colocated_limit_gib'):
        if getattr(args,key,None) is None: setattr(args,key,defaults[key])
    for role in ('coder','verifier'):
        key=role+'_max_num_batched_tokens'
        if getattr(args,key,None) is None:
            setattr(args,key,getattr(args,'max_num_batched_tokens',None) or defaults[key])
    args.effective_profile=name
    return defaults

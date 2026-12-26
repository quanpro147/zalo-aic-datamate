"""Require real Qwen3.5 CUDA forward/backward kernels, not just package presence."""
from __future__ import annotations

import importlib.metadata
import inspect
import os
import time


def selected_package(function, expected_prefix):
    """Inspect the pinned Transformers fallback decorator without patching it."""
    seen = set()
    while function is not None and id(function) not in seen:
        seen.add(id(function))
        if inspect.isfunction(function):
            values = inspect.getclosurevars(function).nonlocals
            if 'is_new_implementation' in values and 'implementation' in values:
                implementation = values['implementation']
                module = getattr(implementation, '__module__', '')
                if not values['is_new_implementation'] or not module.startswith(expected_prefix):
                    raise RuntimeError(f'Kernel fell back or selected unexpected implementation: {module}')
                return module
        function = getattr(function, '__wrapped__', None)
    raise RuntimeError('Transformers fallback decorator changed; cannot certify selected kernel')


def preflight():
    # Use installed packages explicitly; do not silently download Hub kernels.
    # This must be set before importing the model implementation.
    os.environ['USE_HUB_KERNELS'] = '0'
    import torch
    import causal_conv1d  # noqa: F401: catches CUDA/torch ABI import failures
    from fla.ops.gated_delta_rule import chunk_gated_delta_rule  # noqa: F401
    from transformers.models.qwen3_5 import modeling_qwen3_5 as model
    if not torch.cuda.is_available():
        raise RuntimeError('Fast kernel check requires CUDA')
    selected = {
        'causal_conv1d': selected_package(model.causal_conv1d_fn, 'causal_conv1d'),
        'gated_delta_rule': selected_package(model.torch_chunk_gated_delta_rule, 'fla.'),
    }
    # Short real CUDA backward, before loading 9B weights. fork_rng preserves the
    # training RNG; longest-record model backward still runs later as before.
    started = time.monotonic()
    with torch.random.fork_rng(devices=[0]):
        torch.manual_seed(20261108)
        x = torch.randn(1, 64, 256, device='cuda', dtype=torch.bfloat16, requires_grad=True)
        weight = torch.randn(64, 4, device='cuda', dtype=torch.bfloat16, requires_grad=True)
        conv = model.causal_conv1d_fn(x, weight, activation='silu')
        conv.float().square().mean().backward()
        if not all(t.grad is not None and torch.isfinite(t.grad).all() for t in (x, weight)):
            raise RuntimeError('causal_conv1d backward failed/nonfinite')
        print('[1/2] causal_conv1d CUDA forward/backward passed', flush=True)
        q, k, v = [torch.randn(1, 256, 4, 64, device='cuda', dtype=torch.bfloat16,
                             requires_grad=True) for _ in range(3)]
        g = (-torch.rand(1, 256, 4, device='cuda', dtype=torch.float32)).requires_grad_()
        beta = torch.rand_like(g, requires_grad=True)
        output, _ = model.torch_chunk_gated_delta_rule(q, k, v, g, beta,
            use_qk_l2norm_in_kernel=True, output_final_state=False)
        output.float().square().mean().backward()
        if not torch.isfinite(output).all() or not all(t.grad is not None and torch.isfinite(t.grad).all() for t in (q, k, v, g, beta)):
            raise RuntimeError('Gated DeltaNet backward failed/nonfinite')
        torch.cuda.synchronize()
        print('[2/2] FLA Gated DeltaNet CUDA forward/backward passed', flush=True)
    return {'status': 'passed', 'selected': selected,
            'versions': {n: importlib.metadata.version(n) for n in ('flash-linear-attention','fla-core','causal-conv1d','torch','triton')},
            'gpu': torch.cuda.get_device_name(0), 'cuda': torch.version.cuda,
            'seconds_including_JIT': time.monotonic()-started}

from functools import wraps
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from train_kernels import selected_package


def decorated(implementation, is_new_implementation):
    def reference():
        pass
    @wraps(reference)
    def wrapped(*args, **kwargs):
        if is_new_implementation:
            return implementation(*args, **kwargs)
        return reference(*args, **kwargs)
    return wrapped


def test_selected_actual_package_and_fallback_rejection():
    def kernel():
        pass
    kernel.__module__='fla.ops.gated_delta_rule.chunk'
    assert selected_package(decorated(kernel, True),'fla.')==kernel.__module__
    with pytest.raises(RuntimeError, match='fell back'):
        selected_package(decorated(kernel, False),'fla.')
    with pytest.raises(RuntimeError, match='unexpected'):
        selected_package(decorated(kernel, True),'causal_conv1d')


def test_decorator_api_change_fails_closed_and_handles_outer_wrap():
    def kernel():
        pass
    kernel.__module__='causal_conv1d.causal_conv1d_interface'
    inner=decorated(kernel, True)
    @wraps(inner)
    def outer(*args, **kwargs):
        return inner(*args, **kwargs)
    assert selected_package(outer,'causal_conv1d')==kernel.__module__
    with pytest.raises(RuntimeError, match='decorator changed'):
        selected_package(lambda: None,'fla.')

"""Shared signature validation and repair feedback for the public helper API.

Do not guess business filters or silently drop unsupported arguments. An invalid
binding is an explicit, repairable failure, even if generated code catches it.
"""
from functools import wraps
import inspect

from . import helpers
from .tool_specs import ToolContractError


def sales_call(input=None, readme=None, *, table=None, rows=None, df=None, name=None, table_name=None, columns=None):
    """Signature only; sandbox supplies table resolution and execution."""


def sql_call(query):
    """Signature only; sandbox supplies DuckDB."""


def sql_answer_call(frame, typ, rounding='none'):
    """Signature only; sandbox supplies formatting."""


def helper_functions():
    result={name:getattr(helpers,name) for name in helpers.__all__
            if callable(getattr(helpers,name))}
    result.update(prepare_sales=sales_call,clean_sales_rows=sales_call,sql=sql_call,sql_result_answer=sql_answer_call)
    return result


def signature_hint(name, function):
    signature=str(inspect.signature(function))
    hint=f'Exact signature: {name}{signature}.'
    if name.endswith('valid_orders'):
        hint+=' Filter date/period/channel on the returned DataFrame separately; valid_orders only filters order status/returns.'
    hint+=' Fix the call or implement the calculation explicitly with real DataFrames; do not remove requested business filters or catch-and-return zero.'
    return hint


def guard_call(function, name, audit):
    """Bind *args/**kwargs at runtime and preserve exact, useful error contracts."""
    signature=inspect.signature(function)
    @wraps(function)
    def invoke(*args,**kwargs):
        try:
            signature.bind(*args,**kwargs)
            return function(*args,**kwargs)
        except Exception as exc:
            message=f'{name}: {type(exc).__name__}: {exc}. '+signature_hint(name,function)
            audit.append({'tool':name,'status':'failed','error':message[:1600]})
            raise ToolContractError(message) from exc
    return invoke


def guard_helpers(namespace, audit):
    # Keep Period/Periods as actual classes (isinstance and nested methods rely on
    # them). Their methods and constructors are still checked statically.
    for name in helpers.__all__:
        function=namespace[name]
        if inspect.isfunction(function): namespace[name]=guard_call(function,name,audit)

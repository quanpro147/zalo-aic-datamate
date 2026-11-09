"""Checked arithmetic building blocks with explicit runtime bindings and evidence.

These contracts prove structural/arithmetic invariants, not interpretation of a question.
The caller must establish coverage, entity filters, units and the meaning of each column.
"""
import ast
import builtins
import importlib.util
import math
import inspect
import symtable
from functools import wraps

import numpy as np
import pandas as pd

from . import helpers
from .data_context import key_stats, join_stats


from .tool_specs import (TOOL_SPECS, ToolContractError, UNKNOWN, bind_call, tool_signature, registry_manifest)
from .call_contracts import helper_functions,signature_hint

TOOL_NAMES = TOOL_SPECS.keys()


def call_problems(name, positional, keywords, has_star=False):
    def literal(node):
        try: return ast.literal_eval(node)
        except (ValueError,TypeError): return UNKNOWN
    try:
        bind_call(name,[UNKNOWN]*positional,{k:literal(v) for k,v in keywords.items()},
                  partial=True,has_star=has_star)
        return []
    except ToolContractError as exc:
        return [str(exc)]


RUNTIME_NAMES={'tables','pd','np','AS_OF','CALENDAR','README','RULEBOOK','EXECUTION_REPORT','P','sql','sql_result_answer','prepare_sales','clean_sales_rows','tools',
               'dm_orders','dm_lines','dm_sales','dm_debt_invoices','dm_debt_receipts','dm_delivery_events',
               'dm_purchase_headers','dm_purchase_lines','dm_expenses','dm_inventory','dm_lots',
               'inspect_data','dispatch_debt'}


def static_tool_errors(code, table_names=()):
    """Reject code defects known before execution and report all of them in one repair turn."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f'line {exc.lineno or 1}: invalid Python syntax: {exc.msg}']
    errors = []
    functions=helper_functions()
    aliases={name:name for name in functions}
    tool_aliases={}
    modules={'helpers':'helpers','runtime':'runtime','tools':'tools'}
    rebound={node.id for node in ast.walk(tree) if isinstance(node,ast.Name) and isinstance(node.ctx,ast.Store)}
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            for alias in node.names:
                if alias.name in modules: modules[alias.asname or alias.name]=alias.name
        elif isinstance(node,ast.ImportFrom) and node.level==0:
            for alias in node.names:
                if node.module in ('helpers','runtime') and alias.name in functions:
                    aliases[alias.asname or alias.name]=alias.name
                elif node.module=='tools' and alias.name in TOOL_NAMES:
                    tool_aliases[alias.asname or alias.name]=alias.name
    valid_tables={name for name in table_names if isinstance(name,str) and name.isidentifier()}
    allowed=set(dir(builtins))|RUNTIME_NAMES|set(helpers.__all__)|valid_tables
    # Validate compatibility imports without importing them. helpers/tables/tools are installed
    # by the sandbox; all other modules must actually exist in the project environment.
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            import_names=[alias.name for alias in node.names]
        elif isinstance(node,ast.ImportFrom):
            import_names=[node.module] if node.module else []
            if node.level==0 and node.module=='helpers':
                missing=[a.name for a in node.names if a.name!='*' and a.name not in set(helpers.__all__)|{'P'}]
                if missing:
                    suggestions=[f'tools.{name}' for name in missing if name in TOOL_NAMES]
                    errors.append(f'line {node.lineno}: helpers has no names {missing}; valid: {sorted(helpers.__all__)}'+
                        ('. Use checked tools: '+', '.join(suggestions) if suggestions else ''))
            if node.level==0 and node.module=='runtime':
                missing=[a.name for a in node.names if a.name!='*' and a.name not in allowed]
                if missing: errors.append(f'line {node.lineno}: runtime has no names {missing}')
            if node.level==0 and node.module=='tables':
                missing=[a.name for a in node.names if a.name!='*' and a.name not in valid_tables and a.name!='tables']
                if missing: errors.append(f'line {node.lineno}: tables has no names {missing}; valid tables: {sorted(valid_tables)}')
            if node.level==0 and node.module=='tools':
                missing=[a.name for a in node.names if a.name!='*' and a.name not in TOOL_NAMES]
                if missing: errors.append(f'line {node.lineno}: tools has no names {missing}; valid: {sorted(TOOL_NAMES)}')
        else:
            continue
        for module in import_names:
            if not module or module.split('.')[0] in {'helpers','tables','tools','runtime'}: continue
            try: found=importlib.util.find_spec(module)
            except (ImportError,AttributeError,ValueError): found=None
            if found is None: errors.append(f'line {node.lineno}: import module {module!r} is unavailable')
    # A return outside a function parses but fails at compile time. Track lexical function depth.
    class Returns(ast.NodeVisitor):
        def __init__(self): self.depth=0
        def visit_FunctionDef(self,node):
            self.depth+=1; self.generic_visit(node); self.depth-=1
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_Lambda(self,node):
            self.depth+=1; self.generic_visit(node); self.depth-=1
        def visit_Return(self,node):
            if self.depth==0: errors.append(f'line {node.lineno}: return is only valid inside a function')
            self.generic_visit(node)
    Returns().visit(tree)
    # Resolve global loads conservatively using Python's own symbol-table analysis.
    try:
        symbols=symtable.symtable(code,'<generated>','exec')
        module_defined={s.get_name() for s in symbols.get_symbols()
                        if s.is_assigned() or s.is_imported() or s.is_parameter()}
        def inspect_scope(scope):
            for symbol in scope.get_symbols():
                name=symbol.get_name()
                if symbol.is_referenced() and symbol.is_global() and name not in module_defined and name not in allowed:
                    errors.append(f"undefined name {name!r}; valid table variables: {sorted(valid_tables)}; use tables['name'] for non-identifiers")
            for child in scope.get_children(): inspect_scope(child)
        inspect_scope(symbols)
    except SyntaxError:
        pass
    for node in ast.walk(tree):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=='P':
            if not hasattr(helpers.Periods,node.func.attr):
                errors.append(f'line {node.lineno}: P.{node.func.attr} is unavailable; use Period(start,end), P.month(month,year), or P.range(start,end)')
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'tools'):
            star = any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords)
            keywords = {k.arg: k.value for k in node.keywords if k.arg is not None}
            positional = sum(not isinstance(a, ast.Starred) for a in node.args)
            problems = call_problems(node.func.attr, positional, keywords, star)
            if problems:
                signature = tool_signature(node.func.attr) if node.func.attr in TOOL_NAMES and 'Exact signature:' not in '; '.join(problems) else ''
                errors.append(f'line {node.lineno}: tools.{node.func.attr}: ' + '; '.join(problems)
                              + (f'. Exact signature: {signature}' if signature else ''))
        if isinstance(node,ast.Call):
            name=None; function=None; prebound=[]
            if isinstance(node.func,ast.Name) and node.func.id not in rebound:
                name=aliases.get(node.func.id)
                function=functions.get(name)
            elif isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name):
                parent=node.func.value.id
                if modules.get(parent) in ('helpers','runtime') and parent not in rebound:
                    name=node.func.attr;function=functions.get(name)
                elif parent=='P' and hasattr(helpers.Periods,node.func.attr):
                    name='P.'+node.func.attr;function=getattr(helpers.Periods,node.func.attr)
                    descriptor=inspect.getattr_static(helpers.Periods,node.func.attr)
                    prebound=[] if isinstance(descriptor,(staticmethod,classmethod)) else [UNKNOWN]
            # Unknown *args/**kwargs are validated after expansion at runtime;
            # do not reject calls merely because the AST cannot resolve them.
            if function is not None and not any(isinstance(a,ast.Starred) for a in node.args) and not any(k.arg is None for k in node.keywords):
                try:
                    inspect.signature(function).bind(*(prebound+[UNKNOWN]*len(node.args)),**{k.arg:UNKNOWN for k in node.keywords})
                except TypeError as exc:
                    errors.append(f'line {node.lineno}: {exc}. '+signature_hint(name,function))
            tool_name=tool_aliases.get(node.func.id) if isinstance(node.func,ast.Name) and node.func.id not in rebound else None
            if isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id!='tools' and modules.get(node.func.value.id)=='tools':
                tool_name=node.func.attr
            if tool_name:
                problems=call_problems(tool_name,sum(not isinstance(a,ast.Starred) for a in node.args),
                    {k.arg:k.value for k in node.keywords if k.arg is not None},
                    any(isinstance(a,ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords))
                errors.extend(f'line {node.lineno}: tools.{tool_name}: {p}' for p in problems)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('answer','unanswerable'):
            allowed_keywords={'type','value','reason'} if node.func.id=='answer' else {'reason'}
            keywords=[k.arg for k in node.keywords if k.arg is not None]
            unknown=sorted(set(keywords)-allowed_keywords)
            if unknown: errors.append(f'line {node.lineno}: {node.func.id} unknown keyword(s) {unknown}')
            maximum=3 if node.func.id=='answer' else 1
            if sum(not isinstance(a,ast.Starred) for a in node.args)>maximum:
                errors.append(f'line {node.lineno}: {node.func.id} accepts at most {maximum} positional argument(s)')
            if node.func.id=='answer' and not node.args and 'type' not in keywords and not any(k.arg is None for k in node.keywords):
                errors.append(f'line {node.lineno}: answer requires output type as first argument or type=')
    # Preserve useful order while suppressing duplicate undefined-name reports from nested scopes.
    return list(dict.fromkeys(errors))


def checked(method):
    """Even missing-column/type errors remain visible if generated code catches them."""
    @wraps(method)
    def invoke(self, *args, **kwargs):
        before=len(self.audit)
        try:
            bound=bind_call(method.__name__,args,kwargs,runtime_text=self.runtime_text)
            result=method(self,**bound)
            spec=TOOL_SPECS.get(method.__name__)
            if spec is not None:
                for item in self.audit[before:]:
                    if item.get('status')=='passed' and item.get('tool')==method.__name__:
                        item.setdefault('primitive_id',f'{method.__name__}@{spec.version}')
                        item.setdefault('primitive_version',spec.version)
                        item.setdefault('guarantees',list(spec.guarantees))
            return result
        except Exception as exc:
            for item in self.audit[before:]:
                if item.get('status')=='failed': item.setdefault('tool',method.__name__)
            if not any(item.get('status')=='failed' for item in self.audit[before:]):
                self.audit.append({'tool':method.__name__, 'status':'failed',
                                   'error':f'{type(exc).__name__}: {exc}'[:500]})
            if isinstance(exc,ToolContractError):
                raise
            raise ToolContractError(f'{method.__name__}: {exc}') from exc
    return invoke


class VerifiedTools:
    def __getitem__(self,name):
        if name not in TOOL_SPECS and name!='registry':
            raise ToolContractError('Unknown tool '+repr(name)+'; available: '+', '.join(TOOL_SPECS))
        return getattr(self,name)

    def __init__(self, rulebook='', readme=''):
        self.runtime_text = rulebook+'\n'+readme
        self.audit = []

    def _require(self, condition, message):
        if not condition:
            self.audit.append({'status': 'failed', 'error': message})
            raise ToolContractError(message)

    def registry(self):
        """Return contracts only; this never reads or mutates business data."""
        return registry_manifest()

    def _key(self, df, columns, unique=False):
        try:
            stats = key_stats(df, columns)
        except (KeyError, ValueError) as exc:
            self._require(False, str(exc))
        self._require(stats['null_rows'] == 0, 'Null identifier in '+str(columns))
        self._require(not any(df[c].astype(str).str.strip().eq('').any() for c in columns),
                      'Blank identifier in '+str(columns))
        if unique:
            self._require(stats['unique_nonnull'] or df.empty, 'Nonunique grain '+str(columns))
        return stats

    def _numbers(self, series):
        values = pd.to_numeric(series, errors='coerce').astype(float)
        self._require(bool(np.isfinite(values.to_numpy(dtype=float)).all()),
                      'Missing, invalid or nonfinite amount/quantity')
        return values

    def _dates(self, series):
        values = pd.to_datetime(series, errors='coerce')
        self._require(bool(values.notna().all()), 'Missing or invalid date')
        self._require(values.dt.tz is None, 'Timezone-aware dates require explicit normalization')
        return values.dt.normalize()

    def _day(self, value):
        day = pd.Timestamp(value)
        self._require(not pd.isna(day) and day.tz is None, 'Invalid or timezone-aware cutoff')
        return day.normalize()

    @checked
    def select_period(self, rows, *, date_col, start, end):
        """Select an inclusive calendar interval after rejecting invalid dates."""
        dates=self._dates(rows[date_col]); first,last=self._day(start),self._day(end)
        self._require(first<=last,'Invalid inclusive interval')
        mask=(dates>=first)&(dates<=last); result=rows.loc[mask].copy()
        self.audit.append({'tool':'select_period','status':'passed','input_rows':len(rows),
            'selected_rows':int(mask.sum()),'date_col':date_col,
            'start_day':str(first.date()),'end_inclusive_day':str(last.date())})
        return result

    @checked
    def distinct_count(self, rows, *, key):
        """Count distinct tuples at an explicit, non-null grain."""
        self._key(rows,key)
        value=len(rows[list(key)].drop_duplicates())
        self.audit.append({'tool':'distinct_count','status':'passed','input_rows':len(rows),
                           'key':list(key),'distinct_count':value})
        return value

    @checked
    def safe_sum(self, rows, *, column):
        """Sum a complete finite numeric column and record the input row count."""
        values=self._numbers(rows[column]); value=float(values.sum())
        self.audit.append({'tool':'safe_sum','status':'passed','input_rows':len(rows),
                           'column':column,'sum':value})
        return value

    @checked
    def group_sum(self, rows, *, group_by, column):
        """Group and reconcile a complete finite numeric measure."""
        self._key(rows,group_by); values=self._numbers(rows[column])
        frame=rows[list(group_by)].copy(); frame['_value']=values.to_numpy()
        result=frame.groupby(list(group_by),as_index=False,sort=False,dropna=False)['_value'].sum()
        expected=float(values.sum()); actual=float(result['_value'].sum())
        self._require(math.isclose(actual,expected,rel_tol=1e-10,abs_tol=1e-8),'Grouped sum reconciliation failed')
        self.audit.append({'tool':'group_sum','status':'passed','input_rows':len(rows),
                           'group_by':list(group_by),'column':column,'groups':len(result),
                           'input_total':expected,'output_total':actual})
        return result

    @checked
    def merge(self, left, right, *, left_on, right_on, validate, require_left_coverage=True):
        """Left join with explicit cardinality, NULL rejection and optional total left coverage."""
        self._require(validate in ('1:1', 'm:1', '1:m'), 'Explicit non-m:m cardinality required')
        self._require(len(left_on) == len(right_on), 'left_on and right_on need the same number of columns')
        self._key(left, left_on); self._key(right, right_on)
        stats = join_stats(left, right, left_on, right_on)
        self._require(not require_left_coverage or stats['unmatched_left_nonnull_rows'] == 0,
                      'Join loses left-key coverage')
        try:
            result = left.merge(right, left_on=left_on, right_on=right_on, how='left', validate=validate)
        except (ValueError, pd.errors.MergeError) as exc:
            self._require(False, 'Join cardinality failed: '+str(exc))
        self.audit.append({'tool': 'merge', 'status': 'passed', **stats, 'output_rows': len(result)})
        return result

    @checked
    def debt(self, headers, payments, *, order_key, order_date, total, payment_order,
             payment_key, payment_date, amount, cutoff, negative_balance, rule):
        """Dated ledger per unique header. Pre-filter business statuses/channels per runtime rules.

        negative_balance must be 'keep' or 'clip_zero' justified by the quoted runtime rule.
        Opening balances must already be represented in headers; no inferred historical debt.
        """
        self._require(negative_balance in ('keep', 'clip_zero'), "negative_balance must be 'keep' or 'clip_zero'")
        self._key(headers, [order_key], unique=True)
        self._key(payments, payment_key, unique=True)
        self._key(payments, [payment_order])
        day = self._day(cutoff)
        hd, pdays = self._dates(headers[order_date]), self._dates(payments[payment_date])
        totals, amounts = self._numbers(headers[total]), self._numbers(payments[amount])
        chosen = headers.loc[hd <= day].copy()
        eligible = payments.loc[pdays <= day].copy()
        # Assign positionally, including when the caller retains duplicate DataFrame indices.
        eligible['_tool_amount'] = amounts.loc[pdays <= day].to_numpy()
        sums = eligible.groupby(payment_order, sort=False)['_tool_amount'].sum()
        chosen['_paid_as_of'] = chosen[order_key].map(sums).fillna(0)
        raw = totals.loc[hd <= day].to_numpy()-chosen['_paid_as_of'].to_numpy()
        self._require(bool(np.isfinite(raw).all()), 'Nonfinite raw ledger balance')
        chosen['_balance'] = np.maximum(raw, 0) if negative_balance == 'clip_zero' else raw
        self._require(bool(np.isfinite(chosen['_balance']).all()), 'Nonfinite ledger result')
        self.audit.append({'tool': 'debt', 'status': 'passed', 'rule': rule,
            'input_headers': len(headers), 'input_payments': len(payments), 'grain': [order_key],
            'output_rows': len(chosen), 'cutoff_inclusive_day': str(day.date()),
            'eligible_payment_rows': len(eligible),
            'payments_outside_selected_headers': int((~eligible[payment_order].isin(chosen[order_key])).sum()),
            'total_headers': float(totals.loc[hd <= day].sum()),
            'total_paid_matched': float(chosen['_paid_as_of'].sum()),
            'total_raw_balance': float(raw.sum()), 'total_balance': float(chosen['_balance'].sum()),
            'negative_balance': negative_balance})
        return chosen

    @checked
    def lot_balance(self, opening, movements, *, grain, opening_qty, movement_qty,
                    movement_date, movement_key, opening_as_of, cutoff, rule, missing_opening='reject'):
        """Opening snapshot + signed movements in (opening_as_of, cutoff], at exact composite grain.

        Quantities must already use one common unit. Supply product AND lot (and warehouse
        when relevant) as grain. This method cannot establish that the snapshot is complete.
        """
        self._require(missing_opening in ('reject','zero'), "missing_opening must be 'reject' or 'zero'")
        self._require(len(grain) >= 2, 'Lot grain requires product and lot, plus location if relevant')
        self._key(opening, grain, unique=True)
        self._key(movements, grain)
        self._key(movements, movement_key, unique=True)
        start, end = self._day(opening_as_of), self._day(cutoff)
        self._require(start <= end, 'Cutoff predates opening snapshot')
        dates = self._dates(movements[movement_date])
        base, delta = self._numbers(opening[opening_qty]), self._numbers(movements[movement_qty])
        selected = (dates > start) & (dates <= end)
        a, b = opening[list(grain)].copy(), movements.loc[selected, list(grain)].copy()
        a['_opening'] = base.to_numpy()
        b['_movement'] = delta.loc[selected].to_numpy()
        b = b.groupby(list(grain), as_index=False, sort=False)['_movement'].sum()
        new_grains=int((~pd.MultiIndex.from_frame(b[list(grain)]).isin(
            pd.MultiIndex.from_frame(a[list(grain)]))).sum())
        self._require(missing_opening=='zero' or new_grains==0,
                      'Movement grain absent from opening snapshot; zero opening needs explicit runtime justification')
        result = a.merge(b, on=list(grain), how='outer', validate='1:1')
        result[['_opening', '_movement']] = result[['_opening', '_movement']].fillna(0)
        result['_balance'] = result['_opening']+result['_movement']
        self._require(bool(np.isfinite(result['_balance']).all()), 'Nonfinite stock result')
        expected = float(base.sum()+delta.loc[selected].sum())
        actual = float(result['_balance'].sum())
        self._require(math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-8), 'Stock reconciliation failed')
        self.audit.append({'tool': 'lot_balance', 'status': 'passed', 'rule': rule,
            'grain': list(grain), 'opening_rows': len(opening), 'selected_movement_rows': int(selected.sum()),
            'output_rows': len(result), 'opening_as_of': str(start.date()), 'cutoff_inclusive_day': str(end.date()),
            'opening_total': float(base.sum()), 'movement_total': float(delta.loc[selected].sum()),
            'balance_total': actual, 'negative_lots': int(result['_balance'].lt(0).sum()),
            'new_grains_without_opening': new_grains, 'missing_opening': missing_opening})
        return result

    @checked
    def count_events(self, rows, *, event_key, date_col, start, end, rule):
        """Count distinct explicitly bound events, allowing several detail rows per event."""
        self._key(rows, event_key)
        dates = self._dates(rows[date_col])
        first, last = self._day(start), self._day(end)
        self._require(first <= last, 'Invalid event interval')
        check = rows[list(event_key)].copy()
        check['_event_day'] = dates.to_numpy()
        self._require(bool((check.groupby(list(event_key))['_event_day'].nunique() <= 1).all()),
                      'One event key spans multiple dates; refine event grain')
        selected = (dates >= first) & (dates <= last)
        count = len(rows.loc[selected, list(event_key)].drop_duplicates())
        self.audit.append({'tool': 'count_events', 'status': 'passed', 'rule': rule,
            'grain': list(event_key), 'selected_detail_rows': int(selected.sum()), 'events': count,
            'start_day': str(first.date()), 'end_inclusive_day': str(last.date())})
        return count

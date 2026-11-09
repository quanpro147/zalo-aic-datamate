"""Narrow representation repairs; never change business filters or arithmetic."""
import ast
import re
from collections import Counter


def normalize_date_literals(code):
    """Compare pandas .dt.date values to date objects instead of ISO strings.

    Only explicit YYYY-MM-DD literals and uniquely assigned module variables are
    resolved. Ambiguous/dynamic programs are left intact for execution feedback.
    The caller records the transformed code and this audit before running it.
    """
    tree=ast.parse(code)
    stores=Counter(node.id for node in ast.walk(tree) if isinstance(node,ast.Name) and isinstance(node.ctx,ast.Store))
    if stores['to_date']:
        return code,[]
    assigned={}
    for node in tree.body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name): assigned.setdefault(target.id,[]).append(node.value)
        elif isinstance(node,ast.AnnAssign) and isinstance(node.target,ast.Name):
            assigned.setdefault(node.target.id,[]).append(node.value)
    dates={name for name,values in assigned.items() if len(values)==1 and stores[name]==1 and isinstance(values[0],ast.Attribute)
           and values[0].attr=='date' and isinstance(values[0].value,ast.Attribute) and values[0].value.attr=='dt'}
    audit=[]
    def is_date(node):
        return (isinstance(node,ast.Name) and node.id in dates or
                isinstance(node,ast.Attribute) and node.attr=='date' and isinstance(node.value,ast.Attribute) and node.value.attr=='dt')
    def literal(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',node.value):
            audit.append({'line':getattr(node,'lineno',None),'repair':'ISO date literal -> datetime.date for .dt.date comparison'})
            return ast.copy_location(ast.Call(func=ast.Attribute(value=ast.Call(func=ast.Name(id='to_date',ctx=ast.Load()),args=[node],keywords=[]),
                                                               attr='date',ctx=ast.Load()),args=[],keywords=[]),node)
        return node
    class Dates(ast.NodeTransformer):
        def visit_Compare(self,node):
            self.generic_visit(node)
            values=[node.left]+node.comparators
            for i in range(len(node.ops)):
                if is_date(values[i]): values[i+1]=literal(values[i+1])
                elif is_date(values[i+1]): values[i]=literal(values[i])
            node.left=values[0];node.comparators=values[1:]
            return node
        # Scope-sensitive variables in functions cannot be resolved from module assignments.
        def visit_FunctionDef(self,node): return node
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_Lambda(self,node): return node
    tree=Dates().visit(tree)
    return (ast.unparse(ast.fix_missing_locations(tree)) if audit else code),audit


# Names the sandbox installs as globals. Importing them from a compatibility module is a
# spelling mistake, not a logic choice, so the import is dropped (an alias becomes a plain
# assignment). Unknown names are left for the static checker to report.
RUNTIME_GLOBALS = frozenset({'tables','pd','np','AS_OF','CALENDAR','README','RULEBOOK','EXECUTION_REPORT','P','sql','prepare_sales','clean_sales_rows','tools',
                             'inspect_data','dispatch_debt'})
COMPAT_MODULES = frozenset({'helpers','tables','tools','runtime'})


def normalize_runtime_imports(code):
    """Drop `from helpers|tables|tools|runtime import <runtime global>`; keep every other name."""
    tree=ast.parse(code)
    audit=[]
    class Imports(ast.NodeTransformer):
        def visit_ImportFrom(self,node):
            if node.level==0 and node.module in ('helpers.runtime','tools.runtime','tables.runtime'):
                audit.append({'line':node.lineno,'repair':f'{node.module} -> runtime (same sandbox objects)'})
                node=ast.copy_location(ast.ImportFrom(module='runtime',names=node.names,level=0),node)
            if node.level or node.module not in COMPAT_MODULES: return node
            keep,assign=[],[]
            for alias in node.names:
                own=node.module=='tables' and alias.name=='tables'
                if alias.name in RUNTIME_GLOBALS and not own:
                    audit.append({'line':node.lineno,'repair':f'dropped import of runtime global {alias.name!r} from {node.module}'})
                    if alias.asname and alias.asname!=alias.name:
                        assign.append(ast.copy_location(ast.Assign(targets=[ast.Name(id=alias.asname,ctx=ast.Store())],
                                                                   value=ast.Name(id=alias.name,ctx=ast.Load())),node))
                else:
                    keep.append(alias)
            if len(keep)==len(node.names): return node
            out=([ast.copy_location(ast.ImportFrom(module=node.module,names=keep,level=0),node)] if keep else [])+assign
            return out or ast.copy_location(ast.Pass(),node)
    tree=Imports().visit(tree)
    return (ast.unparse(ast.fix_missing_locations(tree)) if audit else code),audit


MAIN_NAME='_datamate_main'


def wrap_toplevel_return(code, reserved=()):
    """Run a script that uses `return` at module level as the body of one function.

    Only applied when the program has no global/nonlocal statement, no star import and
    never rebinds a sandbox global (runtime names, helpers, table variables in `reserved`):
    inside a function such a rebinding would turn an earlier read into UnboundLocalError.
    """
    reserved=set(reserved)|RUNTIME_GLOBALS
    tree=ast.parse(code)
    class Returns(ast.NodeVisitor):
        def __init__(self): self.depth=0; self.lines=[]; self.blocked=False
        def visit_FunctionDef(self,node):
            self.depth+=1; self.generic_visit(node); self.depth-=1
        visit_AsyncFunctionDef=visit_FunctionDef
        def visit_Lambda(self,node):
            self.depth+=1; self.generic_visit(node); self.depth-=1
        def visit_ClassDef(self,node):
            self.depth+=1; self.generic_visit(node); self.depth-=1
        def visit_Return(self,node):
            if self.depth==0: self.lines.append(node.lineno)
            self.generic_visit(node)
        def visit_Global(self,node): self.blocked=True
        visit_Nonlocal=visit_Global
        def visit_ImportFrom(self,node):
            if any(alias.name=='*' for alias in node.names): self.blocked=True
        def visit_Name(self,node):
            if node.id==MAIN_NAME or (isinstance(node.ctx,(ast.Store,ast.Del)) and node.id in reserved): self.blocked=True
    visitor=Returns(); visitor.visit(tree)
    if not visitor.lines or visitor.blocked: return code,[]
    body=tree.body or [ast.Pass()]
    fields={'type_params':[]} if 'type_params' in ast.FunctionDef._fields else {}
    function=ast.FunctionDef(name=MAIN_NAME,args=ast.arguments(posonlyargs=[],args=[],kwonlyargs=[],kw_defaults=[],defaults=[]),
                             body=body,decorator_list=[],returns=None,**fields)
    call=ast.Expr(value=ast.Call(func=ast.Name(id=MAIN_NAME,ctx=ast.Load()),args=[],keywords=[]))
    wrapped=ast.unparse(ast.fix_missing_locations(ast.Module(body=[function,call],type_ignores=[])))
    return wrapped,[{'line':line,'repair':'module-level return: program body wrapped in one function'} for line in visitor.lines]

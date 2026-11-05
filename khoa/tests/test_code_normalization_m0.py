"""Mechanical code repairs applied before the static contract check."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from datamate.code_normalization import normalize_runtime_imports, wrap_toplevel_return
from datamate.verified_tools import static_tool_errors

NL = chr(10)


def src(*lines):
    return NL.join(lines) + NL


class RuntimeImportTests(unittest.TestCase):
    def test_runtime_globals_dropped_other_names_kept(self):
        code = src("from helpers import tools, AS_OF as today, to_date", "from tools import AS_OF", "answer('number', 1)")
        fixed, audit = normalize_runtime_imports(code)
        self.assertEqual(len(audit), 3)
        self.assertIn('from helpers import to_date', fixed)
        self.assertIn('today = AS_OF', fixed)
        self.assertEqual(static_tool_errors(fixed), [])

    def test_unknown_names_still_reported(self):
        fixed, audit = normalize_runtime_imports(src("from helpers import made_up"))
        self.assertEqual(audit, [])
        self.assertTrue(any('made_up' in e for e in static_tool_errors(fixed)))

    def test_tables_module_may_export_tables(self):
        code = src("from tables import tables")
        self.assertEqual(normalize_runtime_imports(code), (code, []))


class ToplevelReturnTests(unittest.TestCase):
    def test_wrapped_program_runs_and_returns_early(self):
        code = src("x = 3", "if x > 2:", "    out.append(x)", "    return", "out.append(-1)")
        fixed, audit = wrap_toplevel_return(code)
        self.assertEqual(audit[0]['line'], 4)
        out = []
        exec(compile(fixed, '<t>', 'exec'), {'out': out})
        self.assertEqual(out, [3])
        self.assertFalse(any('return is only valid' in e for e in static_tool_errors(fixed)))

    def test_no_wrap_without_module_return(self):
        code = src("def f():", "    return 1", "answer('number', f())")
        self.assertEqual(wrap_toplevel_return(code), (code, []))

    def test_no_wrap_when_sandbox_global_rebound(self):
        code = src("don_hang = don_hang[don_hang.a > 0]", "if don_hang.empty:", "    return")
        self.assertEqual(wrap_toplevel_return(code, {'don_hang'}), (code, []))
        code = src("AS_OF = AS_OF", "return")
        self.assertEqual(wrap_toplevel_return(code), (code, []))

    def test_no_wrap_with_global_statement(self):
        code = src("global y", "y = 1", "return")
        self.assertEqual(wrap_toplevel_return(code), (code, []))


if __name__ == '__main__':
    unittest.main()

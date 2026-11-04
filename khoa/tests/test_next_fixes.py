import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.llm import code_response
from datamate.agent import Agent
from datamate.profiler import Profiler
from datamate.sandbox import _run_child
from datamate.verified_tools import static_tool_errors


class CodeExtractionTests(unittest.TestCase):
    def test_uses_last_fenced_block(self):
        text="""Example:
```python
answer('number', 1)
```
Final:
```python
answer('number', 2)
```"""
        self.assertEqual(code_response(text),"answer('number', 2)")

    def test_uses_longest_parseable_suffix_after_prose_or_open_fence(self):
        self.assertEqual(code_response("I will now compute.\nx = 2\nanswer('number', x)"),
                         "x = 2\nanswer('number', x)")
        self.assertEqual(code_response("```python\nx = 3\nanswer('number', x)"),
                         "x = 3\nanswer('number', x)")

    def test_never_returns_unparseable_prose(self):
        with self.assertRaisesRegex(ValueError,'no executable Python'):
            code_response('I will check both tables and then calculate the result.')
        with self.assertRaisesRegex(ValueError,'Last fenced Python block is invalid'):
            code_response('```python\nfor\n```')

    def test_agent_does_not_execute_prose_and_uses_repair_turn(self):
        class LLM:
            def __init__(self): self.code_calls=0
            def complete(self,role,system,prompt,stage='',timeout=120):
                if stage=='code':
                    self.code_calls+=1
                    return 'I will calculate this later.' if self.code_calls==1 else "answer('number', 7)"
                if stage=='verify': return '{"verdict":"ok","issues":[],"confidence":0.9}'
                raise AssertionError(stage)
        box=Mock();box.run.return_value={'answer':{'type':'number','answer':7},'error':None,'stdout':'','tool_audit':[]}
        agent=Agent(LLM(),Profiler({}, {'readme':''}),box,'runtime rules',pd.DataFrame())
        answer,log=agent.solve({'question':'giá trị chưa hỗ trợ','as_of_date':'2026-01-01'})
        self.assertEqual(answer,{'type':'number','answer':7})
        self.assertEqual(box.run.call_count,1)
        executions=[e for e in log['events'] if e['stage']=='execute']
        self.assertIn('Code extraction failed',executions[0]['error'])
        self.assertIsNone(executions[1]['error'])


class StaticCodeTests(unittest.TestCase):
    def test_reports_all_common_namespace_and_answer_errors(self):
        code="""import definitely_missing_package_xyz
x = missing_table['amount'].sum()
answer(answer=x)
return x
"""
        errors='\n'.join(static_tool_errors(code,['orders']))
        for text in ('unavailable','undefined name','unknown keyword','requires output type','return is only valid'):
            self.assertIn(text,errors)

    def test_accepts_compat_imports_and_real_table_variable(self):
        code="""import helpers
from tables import orders
from tools import debt
x = helpers.round2(len(orders))
answer('number', x)
"""
        self.assertEqual(static_tool_errors(code,['orders']),[])
        errors='\n'.join(static_tool_errors('from tables import absent\nanswer(\'number\',1)',['orders']))
        self.assertIn('valid tables',errors)


class SandboxCompatibilityTests(unittest.TestCase):
    def execute(self,code):
        tables={'orders':pd.DataFrame({'amount':[1,2,3]})}
        result=_run_child(code,tables,{'readme':''},pd.DataFrame(),
                          '2026-01-01','Runtime policy text long enough.',10)
        self.assertIsNone(result['error'],result)
        return result['answer']

    def test_helpers_tables_tools_modules_and_direct_table_global(self):
        code="""import helpers
from tables import orders
import tools
assert hasattr(tools, 'debt')
answer('number', helpers.round2(len(orders) + len(tables['orders'])))
"""
        self.assertEqual(self.execute(code),{'type':'number','answer':6})


if __name__=='__main__': unittest.main()

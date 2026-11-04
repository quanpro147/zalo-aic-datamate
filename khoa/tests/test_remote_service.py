"""CPU-only checks for service isolation and privacy boundaries."""
import importlib.util
from pathlib import Path
import re
import unittest

REMOTE=Path(__file__).resolve().parents[1]/'remote'
spec=importlib.util.spec_from_file_location('memory_watch',REMOTE/'memory_watch.py')
watch=importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class RemoteTests(unittest.TestCase):
    def test_gpu_memory_uses_host_descendants_not_unrelated_tenants(self):
        directory='/home/coder/user/viettle-sql-agent'
        top='PID PPID COMMAND\n100 1 python --model '+directory+'/models/coder\n101 100 engine\n200 1 python --model '+directory+'/models/verifier\n201 200 engine\n900 1 unrelated\n'
        usage=watch.usage_by_role(top,'101, 24576\n201, 10240\n900, 60000',directory)
        self.assertEqual(usage,{'coder':24,'verifier':10})
        with self.assertRaises(RuntimeError):
            watch.usage_by_role(top,'900, 60000',directory)
        with self.assertRaises(RuntimeError):
            watch.usage_by_role('PID PPID COMMAND\n','',directory)

    def test_streamed_service_is_generic_and_request_logging_disabled(self):
        payload=(REMOTE/'remote_ops.sh').read_bytes()
        self.assertNotIn(b'\r',payload)
        self.assertIsNone(re.search(rb'zalo|zaic|datamate|contest|competition',payload,re.I))
        self.assertIn(b'--disable-log-requests',payload)
        self.assertIn(b'nohup setsid',payload)
        local=(REMOTE/'h200.sh').read_text()
        self.assertIn('LLM_REDACT_IDENTIFIERS=1',local)
        self.assertIn('require_remote_input',local)

    def test_profiles_leave_two_gib_headroom(self):
        import sys
        sys.path.insert(0,str(REMOTE.parent))
        from runtime_profiles import MODEL_BUDGET
        self.assertEqual(MODEL_BUDGET['device_limit_gib'],30.0)
        self.assertEqual(MODEL_BUDGET['coder_kv_gib'],6.0)

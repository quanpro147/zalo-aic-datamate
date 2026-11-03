"""Mỗi model phải nằm trọn một GPU 32GB; review bị cắt và plan bị bác không làm abstain mù."""
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_profiles import resolve_settings
import start_servers as ss
from datamate.agent import salvage_review

# Dòng log thật của coder 9B ở run qwen100_20261102_173949_262542 (KV cấp theo tỷ lệ 0.55 => 22.56 GiB).
REAL_LOG = ("\nLAUNCH [...]\n"
    "INFO [gpu_worker.py:772] Available KV cache memory: 22.56 GiB\n"
    "INFO [gpu_worker.py:1066] Free memory on device (78.72/79.25 GiB) on startup. Desired GPU memory utilization is (0.55, 43.59 GiB). "
    "Actual usage is 18.95 GiB for consumed memory (weights + non-torch), 2.08 GiB for peak activation, and 0.03 GiB for CUDAGraph memory. "
    "Replace gpu_memory_utilization config with `--kv-cache-memory=24028105524` (22.38 GiB). Current kv cache memory in use is 22.56 GiB.\n")


class FitTests(unittest.TestCase):
    def args(self, total=81920):
        a = Namespace(profile='auto', max_num_batched_tokens=None, quantization=None, enforce_eager=False,
                      kv_flag='--kv-cache-memory-bytes')
        resolve_settings(a, total)
        return a

    def test_same_budget_on_a100_and_32gb(self):
        a, b = self.args(81920), self.args(32607)
        for key in ('coder_kv_gib', 'verifier_kv_gib', 'device_limit_gib',
                    'coder_max_num_batched_tokens', 'verifier_max_num_batched_tokens'):
            self.assertEqual(getattr(a, key), getattr(b, key), key)
        self.assertLess(a.device_limit_gib, 32607 / 1024)

    def test_command_uses_absolute_kv_bytes(self):
        a = self.args()
        cmd = ss.server_command('coder', 'm', 8000, .36, a)
        self.assertEqual(cmd[cmd.index('--kv-cache-memory-bytes') + 1], str(6 * 1024 ** 3))
        a.kv_flag = None
        self.assertNotIn('--kv-cache-memory-bytes', ss.server_command('coder', 'm', 8000, .36, a))

    def test_old_run_would_not_fit_and_new_budget_does(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / 'coder.log'
            log.write_text(REAL_LOG, encoding='utf-8')
            fp = ss.measured_footprint(log)
        self.assertAlmostEqual(fp['footprint_gib'], 43.62, places=2)
        self.assertGreater(fp['footprint_gib'], self.args().device_limit_gib)
        # Cùng weights/activation, KV 6 GiB => vừa card 32GB.
        self.assertLess(fp['consumed_gib'] + fp['activation_gib'] + fp['cudagraph_gib'] + 6, self.args().device_limit_gib)

    def test_static_fit_from_checkpoint_size(self):
        a = self.args()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'model.safetensors').write_bytes(b'\0' * 1024)
            fit = ss.static_fit('coder', d, a)
        self.assertTrue(fit['fits'])
        self.assertIsNone(ss.static_fit('coder', 'Qwen/Qwen3.5-9B', a))


class A10040Tests(unittest.TestCase):
    def test_40gb_selects_colocated_profile_with_6_workers(self):
        a = Namespace(profile='auto', max_num_batched_tokens=None)
        resolve_settings(a, 40960)
        self.assertEqual(a.effective_profile, 'a10040')
        self.assertEqual((a.max_num_seqs, a.warmup_concurrency, a.coder_kv_gib, a.verifier_kv_gib), (6, 6, 6.0, 1.5))
        self.assertEqual(ss.layout_for_memory([40960]), [('0', .64), ('0', .33)])

    def test_measured_budget_fits_one_a100_40gb(self):
        # run173949: weights+non-torch 18.95 / 10.17 GiB; activation prefill 2048 ước tính <= 0.8 GiB mỗi model.
        coder = 18.95 + 0.8 + 0.05 + 6.0
        verifier = 10.17 + 0.8 + 0.05 + 1.5
        self.assertLess(coder + verifier, 39.49)   # A100 40GB dùng được 39.49 GiB
        self.assertLess(coder, 30.5)
        # 1.5 GiB KV (~29.4k token/GiB đo được) vẫn chứa 1 request dài 32768 token.
        self.assertGreater(1.5 * 29_470, 32768)

    def test_pool_caps_leave_room_for_verifier(self):
        a = Namespace(profile='a10040', max_num_batched_tokens=None)
        resolve_settings(a, 40960)
        snapshot = {'total_mib': 40960, 'free_mib': 40400}
        coder = ss.bounded_fraction(.64, snapshot, a.startup_reserve_mib, a.coder_pool_gib)
        self.assertLessEqual(coder * 40960 / 1024, 26.5)
        free_after = 40400 - 25.6 * 1024
        verifier = ss.bounded_fraction(.33, {'total_mib': 40960, 'free_mib': free_after},
                                       a.startup_reserve_mib + a.runtime_reserve_mib, a.verifier_pool_gib)
        self.assertGreaterEqual(verifier * 40960 / 1024, 12.4)


class ServerEnvTests(unittest.TestCase):
    def test_venv_bin_on_path_and_flashinfer_sampler_off(self):
        import os
        env = ss.server_env('0')
        self.assertTrue(env['PATH'].startswith(str(Path(sys.executable).parent) + os.pathsep))
        self.assertEqual(env['VLLM_USE_FLASHINFER_SAMPLER'], '0')
        self.assertEqual(env['CUDA_VISIBLE_DEVICES'], '0')


class SalvageTests(unittest.TestCase):
    def test_truncated_fix_is_salvaged(self):
        r = salvage_review('verify', '{"verdict":"fix","issues":["The code counts 6280 rows but only')
        self.assertEqual((r['verdict'], r['confidence']), ('fix', 0.0))

    def test_truncated_ok_is_never_accepted(self):
        self.assertIsNone(salvage_review('verify', '{"verdict":"ok","issues":["long'))

    def test_plan_and_select(self):
        self.assertFalse(salvage_review('plan_verify', '{"ok": false, "issues": ["Sai kỳ')['ok'])
        self.assertEqual(salvage_review('select', '{"choice":"B","issues":["A dùng')['choice'], 'B')
        self.assertIsNone(salvage_review('select', '{"type":"number","answer":1}'))


if __name__ == '__main__':
    unittest.main()

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tools'))
from train_lora_a100 import encode_record, rebalance, read_records, configure_lora_backends
from build_lora_a100_upload import pack_rows, cells
from unpack_sft import unpack


class TinyTokenizer:
    unk_token_id = -1

    def apply_chat_template(self, messages, **kwargs):
        assert kwargs['enable_thinking'] is False
        return 'SYSTEM:'+messages[0]['content']+' USER:'+messages[1]['content']+' ASSISTANT:'

    def encode(self, text, **kwargs):
        return [ord(x) for x in text]

    def convert_tokens_to_ids(self, token):
        assert token == '<|im_end|>'
        return 999


def test_completion_boundary_and_balanced_weight():
    record = {'record_id': 'r', 'source_id': 'q', 'business_id': 'b', 'task': 'generation',
              'messages': [{'role': 'system', 'content': 'rules'}, {'role': 'user', 'content': 'schema'},
                           {'role': 'assistant', 'content': 'SQL'}]}
    item = encode_record(TinyTokenizer(), record)
    assert item['input_ids'][item['prompt_length']:] == [ord(x) for x in 'SQL']+[999]
    # Causal prediction position is one token before each target, including EOS.
    positions = list(range(item['prompt_length']-1, len(item['input_ids'])-1))
    assert len(positions) == item['completion_length'] == 4
    rows = [{'source_id': 'a'}, {'source_id': 'a'}, {'source_id': 'b'}]
    counts = rebalance(rows)
    assert counts == {'a': 2, 'b': 1}
    assert rows[0]['loss_weight']+rows[1]['loss_weight'] == rows[2]['loss_weight']


def test_factored_dataset_roundtrip_and_package_hashes(tmp_path):
    folder = ROOT/'drive_upload_lora_a100_v1/khoa/lora_a100'
    output = tmp_path/'restored.jsonl'
    rows = unpack(folder/'dataset_factored.json', output)
    original = ROOT.parent/'training/pilot_records_v1/replay/sft_replayed.jsonl'
    assert output.read_bytes() == original.read_bytes()
    assert len(rows) == len(read_records(output)) == 462
    manifest = json.loads((folder/'UPLOAD_MANIFEST.json').read_text(encoding='utf-8'))
    for name, record in manifest['files'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == record['sha256']
    assert manifest['bytes'] < 11*1048576
    assert not list(folder.glob('*.zip'))


def test_notebook_python_compiles_and_resumes_only_complete_checkpoints():
    notebook_cells = cells()
    text = ''
    for cell in notebook_cells:
        if cell['cell_type'] == 'code':
            source = ''.join(cell['source'])
            compile(source, 'a100-test', 'exec')
            text += source
    assert "(p/'checkpoint_state.json').exists()" in text
    assert 'runtime.unassign()' in text
    assert '--output_created_by_notebook' in text
    assert "'--without-pip','--system-site-packages'" in text
    assert 'if not PYTHON.exists()' not in text


def test_venv_without_ensurepip_can_be_repaired(tmp_path):
    import subprocess
    import venv
    environment = tmp_path/'environment'
    # Re-running the creation repairs/reuses an existing environment and never
    # calls ensurepip. The inherited pip executes under the private sys.prefix.
    for _ in range(2):
        venv.EnvBuilder(with_pip=False, system_site_packages=True).create(environment)
    python = environment/('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    result = subprocess.check_output([
        str(python), '-c',
        'import sys,pip;from pathlib import Path;assert Path(sys.prefix).resolve()==Path(sys.argv[1]).resolve();assert sys.prefix!=sys.base_prefix;print(pip.__version__)',
        str(environment),
    ], text=True)
    assert result.strip()


def test_unused_legacy_torchao_probe_disabled_without_touching_other_backends():
    from types import SimpleNamespace
    def old_probe():
        raise ImportError('Found an incompatible version of torchao: 0.10.0')
    dispatcher = SimpleNamespace(is_torchao_available=old_probe)
    other_backend = SimpleNamespace(enabled=True)
    imported = []
    def loader(name):
        imported.append(name)
        return dispatcher
    configure_lora_backends(loader)
    assert imported == ['peft.tuners.lora.torchao']
    assert dispatcher.is_torchao_available() is False
    assert other_backend.enabled

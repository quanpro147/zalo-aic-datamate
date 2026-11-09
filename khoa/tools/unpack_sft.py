"""Restore factored SFT messages exactly, with hash verification and progress."""
import argparse
import hashlib
import json
from pathlib import Path


def unpack(package, out):
    data = json.loads(package.read_text(encoding='utf-8'))
    if data['version'] != 'factored-sft-v1':
        raise ValueError('Unsupported message package')
    rows = []
    for index, record in enumerate(data['records'], 1):
        rows.append({**{k: v for k, v in record.items() if k not in ('system_id', 'user_suffix', 'assistant')},
                     'messages': [
                         {'role': 'system', 'content': data['systems'][record['system_id']]},
                         {'role': 'user', 'content': data['user_prefixes'][record['source_id']]+record['user_suffix']},
                         {'role': 'assistant', 'content': record['assistant']},
                     ]})
        if index % 50 == 0 or index == len(data['records']):
            print(f'[{index}/{len(data["records"])}] restored messages', flush=True)
    text = ''.join(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n' for row in rows)
    payload = text.encode('utf-8')
    if hashlib.sha256(payload).hexdigest() != data['original_jsonl_sha256']:
        # Source artifacts written on Windows use CRLF. Restore the exact
        # original bytes even when this script runs on Colab/Linux.
        payload = text.replace('\n', '\r\n').encode('utf-8')
    if hashlib.sha256(payload).hexdigest() != data['original_jsonl_sha256']:
        raise ValueError('Reconstructed SFT SHA256 differs')
    if out.exists() and out.read_bytes() != payload:
        raise FileExistsError('Output exists with different content: '+str(out))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(payload)
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    unpack(args.package, args.out)

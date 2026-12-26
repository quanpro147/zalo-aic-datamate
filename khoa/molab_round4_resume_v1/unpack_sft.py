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
        messages = [
            {'role': 'system', 'content': data['systems'][record['system_id']]},
            {'role': 'user', 'content': data['user_prefixes'][record['source_id']]+record['user_suffix']},
            {'role': 'assistant', 'content': record['assistant']},
        ]
        clean = {k: v for k, v in record.items()
                 if k not in ('system_id', 'user_suffix', 'assistant', 'messages_index')}
        # JSON object order is semantically irrelevant, but the byte-level source
        # hash includes it. New packages record the exact position. Teacher-v1
        # packages predate that field and placed messages immediately before
        # provenance on reviewed records (identified by their quality receipt).
        message_index = record.get('messages_index')
        if message_index is None and 'quality' in clean and 'provenance' in clean:
            message_index = list(clean).index('provenance')
        if message_index is None:
            message_index = len(clean)
        row = {}
        for position, (key, value) in enumerate(clean.items()):
            if position == message_index:
                row['messages'] = messages
            row[key] = value
        if 'messages' not in row:
            row['messages'] = messages
        rows.append(row)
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

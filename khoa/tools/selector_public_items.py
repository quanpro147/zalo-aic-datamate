"""Build 4B-selector items for the abstained questions of one public run (no labels, no gold)."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/'tools'))
from build_selector_data import item_from_log  # noqa: E402
from selector4b import read_jsonl, write_jsonl  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    items, abstains, no_candidates = [], 0, 0
    for row in read_jsonl(a.run_dir/'submission.jsonl'):
        if row.get('type') != 'abstain':
            continue
        abstains += 1
        path = a.run_dir/'logs'/f"{row['id']}.json"
        item = item_from_log(json.loads(path.read_text(encoding='utf-8')), row['id']) if path.exists() else None
        if item is None:
            no_candidates += 1
            continue
        items.append(item)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(a.out, items)
    print(json.dumps({'abstains': abstains, 'items': len(items), 'no_candidates': no_candidates,
                      'candidates': sum(len(i['candidates']) for i in items)}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

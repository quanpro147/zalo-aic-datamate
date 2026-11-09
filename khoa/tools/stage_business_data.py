"""Copy selected business folders to local SSD with bounded parallelism."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import shutil


def tree_signature(directory: Path) -> dict[str, int]:
    return {
        path.relative_to(directory).as_posix(): path.stat().st_size
        for path in directory.rglob("*") if path.is_file()
    }


def stage_one(source_root: Path, destination_root: Path, business: str) -> tuple[str, str]:
    source = (source_root / business).resolve()
    destination = (destination_root / business).resolve()
    if source.parent != source_root or destination.parent != destination_root:
        raise ValueError(f"Unsafe business path: {business!r}")
    if not source.is_dir():
        raise FileNotFoundError(source)
    if destination.is_dir() and tree_signature(source) == tree_signature(destination):
        return business, "reused"
    shutil.copytree(source, destination, dirs_exist_ok=True)
    if tree_signature(source) != tree_signature(destination):
        raise IOError(f"Staged tree differs for {business}")
    return business, "copied"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--businesses_json", required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    source = args.source.resolve()
    destination = args.destination.resolve()
    businesses = json.loads(args.businesses_json)
    if not isinstance(businesses, list) or not businesses or any(not isinstance(x, str) for x in businesses):
        raise ValueError("businesses_json must be a non-empty JSON string list")
    if len(businesses) != len(set(businesses)):
        raise ValueError("Duplicate businesses")
    if args.workers < 1:
        raise ValueError("workers must be positive")
    destination.mkdir(parents=True, exist_ok=True)
    completed = 0
    counts = {"copied": 0, "reused": 0}
    with ThreadPoolExecutor(max_workers=min(args.workers, len(businesses))) as pool:
        futures = {
            pool.submit(stage_one, source, destination, business): business
            for business in sorted(businesses)
        }
        for future in as_completed(futures):
            business, status = future.result()
            completed += 1
            counts[status] += 1
            print(f"[{completed}/{len(businesses)}] {status} {business}", flush=True)
    print(json.dumps({"businesses": len(businesses), **counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()

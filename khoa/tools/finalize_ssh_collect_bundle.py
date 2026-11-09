"""Write an integrity manifest and create the handoff ZIP for the SSH collector."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import zipfile


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--zip", required=True, type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    output = args.zip.resolve()
    if not bundle.is_dir():
        raise FileNotFoundError(bundle)
    if output.exists():
        raise FileExistsError(output)
    manifest_path = bundle / "SERVER_BUNDLE_MANIFEST.json"
    files = sorted(path for path in bundle.rglob("*") if path.is_file() and path != manifest_path)
    rows = {path.relative_to(bundle).as_posix(): {"bytes": path.stat().st_size, "sha256": digest(path)}
            for path in files}
    manifest = {"version": "collect1319-ssh-a10040-v1", "created_date": datetime.date.today().isoformat(),
                "file_count": len(rows), "total_bytes": sum(row["bytes"] for row in rows.values()),
                "external_required": ["adapter v1 training run",
                    "Qwen/Qwen3.5-9B pinned revision downloaded by script"], "files": rows}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    files.append(manifest_path)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for index, path in enumerate(sorted(files), 1):
            archive.write(path, (Path(output.stem) / path.relative_to(bundle)).as_posix())
            if index % 25 == 0 or index == len(files):
                print(f"[{index}/{len(files)}] packed", flush=True)
    print(json.dumps({"zip": str(output), "bytes": output.stat().st_size,
                      "sha256": digest(output), "bundle_files": len(files)}, indent=2))


if __name__ == "__main__":
    main()

"""Install into --target only the pinned packages that the base image does not already provide.

python scripts/install_missing.py requirements.txt --target /code/pylib [--dry_run]

The vLLM base image ships its own numpy/requests/torch; shadowing them could break vLLM, so packages
that are already installed are left alone. This mirrors the submitted image (khoa/tools/build_docker_bundle.py).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path


def pinned(path: Path) -> dict[str, str]:
    lines = (line.split('#', 1)[0].strip() for line in path.read_text(encoding='utf-8').splitlines())
    return dict(re.fullmatch(r'([A-Za-z0-9_.-]+)==(\S+)', line).groups() for line in lines if line)


def installed(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('requirements', type=Path)
    parser.add_argument('--target', type=Path, required=True)
    parser.add_argument('--dry_run', action='store_true')
    args = parser.parse_args()
    pins = pinned(args.requirements)
    present = {name: installed(name) for name in pins}
    missing = [f'{name}=={version}' for name, version in pins.items() if present[name] is None]
    print(json.dumps({'from_base_image': {k: v for k, v in present.items() if v}, 'to_install': missing}, indent=2))
    if args.dry_run or not missing:
        return
    has_pip = subprocess.run([sys.executable, '-m', 'pip', '--version'],
                             capture_output=True, check=False).returncode == 0
    if not has_pip and not shutil.which('uv'):
        raise SystemExit('Neither pip nor uv is available in the base image')
    installer = [sys.executable, '-m', 'pip'] if has_pip else ['uv', 'pip']
    subprocess.run([*installer, 'install', '--no-deps', '--target', str(args.target), *missing], check=True)


if __name__ == '__main__':
    main()

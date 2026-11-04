"""Stop only the Colab model process groups recorded by start_servers.py."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import time


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def send(pid: int, sig) -> None:
    try:
        if os.name == 'nt':
            os.kill(pid, sig)
        else:
            os.killpg(pid, sig)
    except ProcessLookupError:
        pass


def stop(log_dir: Path, grace_seconds: float = 20) -> dict:
    path = log_dir / 'pids.json'
    pids = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    valid = {role: int(pid) for role, pid in pids.items() if isinstance(pid, int) and pid > 1}
    for pid in valid.values():
        send(pid, signal.SIGTERM)
    deadline = time.monotonic() + grace_seconds
    while any(alive(pid) for pid in valid.values()) and time.monotonic() < deadline:
        time.sleep(.2)
    remaining = {role: pid for role, pid in valid.items() if alive(pid)}
    for pid in remaining.values():
        send(pid, signal.SIGKILL)
    result = {'recorded': valid, 'forced': remaining,
              'stopped': {role: not alive(pid) for role, pid in valid.items()}}
    (log_dir / 'stop_status.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--log_dir', required=True, type=Path)
    parser.add_argument('--grace_seconds', type=float, default=20)
    args = parser.parse_args()
    print(json.dumps(stop(args.log_dir, args.grace_seconds), indent=2))

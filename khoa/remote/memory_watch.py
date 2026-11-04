"""Local watchdog: attribute host GPU PIDs through container process ancestry.

No script or report is uploaded. Only the two service process groups can be stopped.
This samples usage; it is not a hardware memory partition.
"""
import argparse
import csv
import json
from pathlib import Path
import shlex
import subprocess
import time


def usage_by_role(top, gpu, directory):
    parents, roots = {}, {}
    for line in top.splitlines()[1:]:
        bits = line.strip().split(None, 2)
        if len(bits) != 3 or not bits[0].isdigit() or not bits[1].isdigit():
            continue
        pid, parent, command = int(bits[0]), int(bits[1]), bits[2]
        parents[pid] = parent
        for role in ('coder', 'verifier'):
            if '--model ' + directory + '/models/' + role in command:
                roots[role] = pid
    if set(roots) != {'coder', 'verifier'}:
        raise RuntimeError('Cannot identify both owned model processes')
    memory = {}
    for row in csv.reader(gpu.splitlines()):
        if len(row) != 2:
            continue
        try:
            pid, mib = int(row[0]), float(row[1])
        except ValueError:
            continue
        memory[pid] = memory.get(pid, 0) + mib
    result = {}
    for role, root in roots.items():
        family = {root}
        while True:
            updated = family | {pid for pid, parent in parents.items() if parent in family}
            if updated == family:
                break
            family = updated
        owned = family & memory.keys()
        if not owned:
            raise RuntimeError('No GPU PID attributed to ' + role)
        result[role] = sum(memory[pid] for pid in owned) / 1024
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--host', required=True)
    p.add_argument('--container', required=True)
    p.add_argument('--directory', required=True)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--once', action='store_true')
    p.add_argument('--limit', type=float, default=30.0)
    a = p.parse_args()
    if not a.directory.startswith('/home/coder/') or not a.directory.endswith('/viettle-sql-agent'):
        p.error('Service directory outside allowed workspace')
    a.out.mkdir(parents=True, exist_ok=True)
    ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', a.host]
    def remote(command):
        return subprocess.check_output(ssh + [command], text=True, timeout=25)
    def stop_owned():
        for role in ('coder', 'verifier'):
            path = shlex.quote(a.directory + '/run/' + role + '.pid')
            command = 'read -r p < ' + path + '; case "$p" in ""|*[!0-9]*) exit 2;; esac; kill -TERM -- -"$p"'
            subprocess.run(ssh + ['docker exec -u coder ' + shlex.quote(a.container) + ' bash -c ' + shlex.quote(command)], timeout=25, check=False)
    peaks = {'coder': 0, 'verifier': 0}
    try:
        while True:
            top = remote('docker top ' + shlex.quote(a.container) + ' -eo pid,ppid,args')
            gpu = remote('nvidia-smi --query-compute-apps=pid,used_gpu_memory --format=csv,noheader,nounits')
            usage = usage_by_role(top, gpu, a.directory)
            peaks = {role: max(peaks[role], usage[role]) for role in peaks}
            row = {'time': time.time(), 'gib': usage, 'peak_gib': peaks, 'limit_gib': a.limit}
            with (a.out / 'memory.jsonl').open('a') as f:
                f.write(json.dumps(row) + '\n')
            (a.out / 'memory_status.json').write_text(json.dumps(row, indent=2))
            if any(value >= a.limit for value in usage.values()):
                raise RuntimeError('Owned model reached memory limit')
            if a.once:
                print(json.dumps(row))
                return
            time.sleep(1)
    except Exception as exc:
        (a.out / 'memory_failure.json').write_text(json.dumps({'error': str(exc)}))
        stop_owned()
        raise


if __name__ == '__main__':
    main()

"""Sample owned model processes via NVML; stop owned servers if a measured cap is exceeded.

This is a runtime guard, not a hard GPU memory partition. Short peaks between
samples require validation on the actual 32GB target hardware.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import time


def process_family(root, parents):
    family={root}
    while True:
        updated=family | {pid for pid,parent in parents.items() if parent in family}
        if updated==family: return family
        family=updated


def linux_parents():
    parents={}
    for path in Path('/proc').glob('[0-9]*/stat'):
        try:
            fields=path.read_text().rsplit(')',1)[1].split()
            if fields[0]!='Z': parents[int(path.parent.name)]=int(fields[1])
        except (OSError,ValueError,IndexError): pass
    return parents


def measured_gib(processes,pids):
    return sum(p['bytes'] for p in processes if p['pid'] in pids)/1024**3


def main():
    p=argparse.ArgumentParser();p.add_argument('--log_dir',required=True,type=Path)
    p.add_argument('--coder_limit_gib',type=float,default=30.0);p.add_argument('--verifier_limit_gib',type=float,default=30.0);p.add_argument('--interval',type=float,default=1)
    args=p.parse_args()
    import pynvml
    pynvml.nvmlInit()
    recorded=json.loads((args.log_dir/'pids.json').read_text())
    roots={role:recorded[role] for role in ('coder','verifier') if role in recorded}
    if not roots: raise RuntimeError('No model PIDs recorded')
    devices={role:pynvml.nvmlDeviceGetHandleByIndex(int(json.loads((args.log_dir/(role+'.config.json')).read_text())['gpu'])) for role in roots}
    peaks={role:0 for role in roots}
    limits={'coder':args.coder_limit_gib,'verifier':args.verifier_limit_gib}
    (args.log_dir/'vram_monitor_ready.json').write_text(json.dumps({'pid':os.getpid(),'coder_limit_gib':args.coder_limit_gib,'verifier_limit_gib':args.verifier_limit_gib}))
    try:
        while True:
            parents=linux_parents()
            if not any(root in parents for root in roots.values()): break
            row={'time':time.time(),'gib':{}}
            for role,root in roots.items():
                total=pynvml.nvmlDeviceGetMemoryInfo(devices[role]).total
                processes=[{'pid':x.pid,'bytes':int(x.usedGpuMemory)} for x in pynvml.nvmlDeviceGetComputeRunningProcesses(devices[role])
                           if x.usedGpuMemory is not None and 0<=int(x.usedGpuMemory)<=total]
                value=measured_gib(processes,process_family(root,parents))
                row['gib'][role]=round(value,4);peaks[role]=max(peaks[role],value)
            with (args.log_dir/'model_vram.jsonl').open('a') as output: output.write(json.dumps(row)+'\n')
            (args.log_dir/'model_vram_peaks.json').write_text(json.dumps(peaks,indent=2))
            over=[role for role in roots if row['gib'][role]>limits[role]]
            if over:
                (args.log_dir/'vram_limit_failure.json').write_text(json.dumps({'roles':over,'limits_gib':limits,**row},indent=2))
                for root in roots.values():
                    try:
                        if os.getpgid(root)==root: os.killpg(root,signal.SIGTERM)
                    except ProcessLookupError: pass
                raise SystemExit(f'{over} measured VRAM exceeded the single-GPU guard; owned servers stopped')
            time.sleep(args.interval)
    finally: pynvml.nvmlShutdown()


if __name__=='__main__':main()

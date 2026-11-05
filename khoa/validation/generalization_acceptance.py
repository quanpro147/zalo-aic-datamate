"""CPU-only release receipt: unit suite + fully synthetic mock100 + frozen hashes."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--name',default='generalization_20261104_v1')
    args=parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+',args.name): raise ValueError('Use a simple receipt name')
    root=Path(__file__).resolve().parents[1]
    receipt_path=root/'validation'/(args.name+'_acceptance.json')
    test_log=root/'validation'/(args.name+'_tests.log')
    if receipt_path.exists() or test_log.exists(): raise FileExistsError('Choose a new receipt name')
    begun=time.monotonic()
    result=subprocess.run([sys.executable,'-m','unittest','discover','-s',str(root/'tests'),'-v'],
                          cwd=root.parent,capture_output=True,text=True,encoding='utf-8',errors='replace')
    output=result.stdout+result.stderr
    test_log.write_text(output,encoding='utf-8')
    match=re.search(r'Ran (\d+) tests in ([\d.]+)s',output)
    receipt={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
             'status':'failed' if result.returncode else 'passed',
             'tests':{'returncode':result.returncode,'count':int(match[1]) if match else None,
                      'seconds':float(match[2]) if match else None,'log':test_log.name},
             'scope':'CPU/synthetic/mock only; no model inference, no public labels, no private accuracy estimate'}
    if result.returncode==0:
        smoke=subprocess.run([sys.executable,str(root/'validation/context_tools_probe_smoke.py'),args.name+'_synthetic100'],
                             cwd=root.parent,capture_output=True,text=True,encoding='utf-8',errors='replace')
        (root/'validation'/(args.name+'_mock.log')).write_text(smoke.stdout+smoke.stderr,encoding='utf-8')
        receipt['mock_returncode']=smoke.returncode
        if smoke.returncode:
            receipt['status']='failed'
        else:
            receipt['mock100']=json.loads((root/'validation'/(args.name+'_synthetic100_mock100.json')).read_text(encoding='utf-8'))
    files=list((root/'datamate').glob('*.py'))+[root/name for name in
        ('run.py','runtime_profiles.py','start_servers.py','warmup_servers.py','export_debug.py','colab_public_workflow.py','colab_run.ipynb')]
    receipt['source_sha256']={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    receipt['wall_seconds']=round(time.monotonic()-begun,3)
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(receipt,ensure_ascii=False,indent=2))
    if receipt['status']!='passed': raise SystemExit(1)


if __name__=='__main__':main()

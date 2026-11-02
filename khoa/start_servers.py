"""Start two local vLLM servers. Use local model paths for offline deployment."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import requests


def gpu_layout():
    try:
        rows=subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True)
        memory=[int(x) for x in rows.splitlines() if x.strip()]
    except (OSError,subprocess.CalledProcessError):
        raise RuntimeError('nvidia-smi failed; a CUDA GPU is required')
    if len(memory)>=2: return [('0',.85),('1',.80)]
    return [('0',.45 if memory[0]>=70000 else .55),('0',.25 if memory[0]>=70000 else .33)]


def main():
    p=argparse.ArgumentParser(); p.add_argument('--coder_model',default='Qwen/Qwen3.5-9B')
    p.add_argument('--verifier_model',default='Qwen/Qwen3.5-4B'); p.add_argument('--log_dir',type=Path,default=Path('khoa/server_logs'))
    p.add_argument('--quantization',default=None); p.add_argument('--max_model_len',type=int,default=32768)
    p.add_argument('--startup_timeout',type=int,default=900); p.add_argument('--offline',action='store_true')
    a=p.parse_args(); a.log_dir.mkdir(parents=True,exist_ok=True)
    layout=gpu_layout(); launched=[]
    try:
        for i,(role,model) in enumerate([('coder',a.coder_model),('verifier',a.verifier_model)]):
            gpu,fraction=layout[i]; port=8000+i
            import socket
            with socket.socket() as sock:
                if sock.connect_ex(('127.0.0.1',port))==0:
                    raise RuntimeError(f'Port {port} is already in use; stop the previous server before launching.')
            base=[sys.executable,'-m','vllm.entrypoints.openai.api_server','--model',model,
                  '--served-model-name',role,'--host','127.0.0.1','--port',str(port),
                  '--enable-prefix-caching','--seed','0','--dtype','bfloat16',
                  '--max-model-len',str(a.max_model_len),'--gpu-memory-utilization',str(fraction),
                  '--max-num-seqs','4']
            if a.quantization: base+=['--quantization',a.quantization]
            env={**os.environ,'CUDA_VISIBLE_DEVICES':gpu,'TOKENIZERS_PARALLELISM':'false'}
            if a.offline: env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
            logfile=a.log_dir/(role+'.log')
            for use_mm in [True,False]:
                command=base+(['--limit-mm-per-prompt',json.dumps({'image':0,'video':0})] if use_mm else [])
                with logfile.open('a',encoding='utf-8') as log:
                    proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,
                                          creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
                                          start_new_session=os.name!='nt')
                deadline=time.monotonic()+a.startup_timeout
                ready=False
                while time.monotonic()<deadline and proc.poll() is None:
                    try:
                        if requests.get(f'http://127.0.0.1:{port}/health',timeout=2).ok: ready=True; break
                    except requests.RequestException: pass
                    time.sleep(2)
                if ready: launched.append(proc); break
                if proc.poll() is None: proc.terminate(); proc.wait(timeout=20)
                if not use_mm: raise RuntimeError(f'{role} failed; inspect {logfile}. For OOM try --quantization fp8 or shorter context.')
            print(f'{role}: http://127.0.0.1:{port}/v1 pid={proc.pid}',flush=True)
        (a.log_dir/'pids.json').write_text(json.dumps({role:proc.pid for role,proc in zip(['coder','verifier'],launched)}),encoding='utf-8')
        print('Servers ready. Stop by terminating the PIDs in pids.json.',flush=True)
    except BaseException:
        for proc in launched:
            if proc.poll() is None: proc.terminate()
        raise


if __name__=='__main__': main()

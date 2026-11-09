"""Start two local vLLM servers. Use local model paths for offline deployment."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import signal
import math
import re

import requests
from runtime_profiles import resolve_settings


def gpu_layout():
    try:
        rows=subprocess.check_output(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],text=True)
        memory=[int(x) for x in rows.splitlines() if x.strip()]
    except (OSError,subprocess.CalledProcessError):
        raise RuntimeError('nvidia-smi failed; a CUDA GPU is required')
    return layout_for_memory(memory)


def layout_for_memory(memory):
    if not memory: raise RuntimeError('No CUDA GPU found')
    if len(memory)>=2: return [('0',.99),('1',.99)]
    if memory[0]<38000:
        raise RuntimeError('Two BF16 models need more VRAM than this single GPU provides. Select an A100 40/80GB or configure a separately validated quantized deployment.')
    # Fractions chỉ là ngưỡng kiểm tra lúc khởi động; KV thực cấp tuyệt đối, pool cap GiB chặn thêm.
    return [('0',.55),('0',.30)] if memory[0]>=70000 else [('0',.64),('0',.33)]


def gpu_memory_snapshot(gpu):
    output=subprocess.check_output(['nvidia-smi','-i',str(gpu),
        '--query-gpu=memory.total,memory.free,memory.used','--format=csv,noheader,nounits'],text=True)
    total,free,used=[float(x.strip()) for x in output.strip().splitlines()[0].split(',')]
    return {'gpu':str(gpu),'total_mib':total,'free_mib':free,'used_mib':used,'time':time.time()}


def bounded_fraction(target, snapshot, reserve_mib=768, pool_gib=None):
    """The fraction is of TOTAL VRAM, bounded by current FREE VRAM minus startup overhead."""
    available=(snapshot['free_mib']-reserve_mib)/snapshot['total_mib']
    ceiling=min(target,pool_gib*1024/snapshot['total_mib']) if pool_gib is not None else target
    fraction=min(ceiling,math.floor(available*10000)/10000)
    if fraction<=0:
        raise RuntimeError(f"Not enough free GPU memory after {reserve_mib} MiB startup reserve: {snapshot}")
    return fraction


def read_attempt_log(logfile):
    return logfile.read_text(encoding='utf-8',errors='replace').rsplit('\nLAUNCH ',1)[-1] if logfile.exists() else '(no server log)'


def free_memory_failure(logfile):
    match=re.search(r'Free memory on device[^\(]*\(([\d.]+)/([\d.]+) GiB\).*?less than desired',read_attempt_log(logfile),re.S)
    if not match: return None
    free,total=map(float,match.groups())
    return {'free_mib':free*1024,'total_mib':total*1024}


def record_snapshot(path, stage, role, snapshot):
    with path.open('a',encoding='utf-8') as output:
        output.write(json.dumps({'stage':stage,'role':role,**snapshot})+'\n')


def monitor_ready_for(path,pid):
    try: return json.loads(Path(path).read_text()).get('pid')==pid
    except (OSError,ValueError): return False


_KV_FLAG=None


def kv_cache_flag():
    """'--kv-cache-memory-bytes' nếu vLLM đã cài hỗ trợ KV tuyệt đối, ngược lại None."""
    global _KV_FLAG
    if _KV_FLAG is None:
        try:
            out=subprocess.run([sys.executable,'-c','from vllm.engine.arg_utils import EngineArgs as E;'
                                'print("kv_cache_memory_bytes" in E.__dataclass_fields__)'],
                               capture_output=True,text=True,timeout=120).stdout
            _KV_FLAG='--kv-cache-memory-bytes' if out.strip().endswith('True') else ''
        except (OSError,subprocess.SubprocessError):
            _KV_FLAG=''
    return _KV_FLAG or None


def server_command(role, model, port, fraction, args):
    command=[sys.executable,'-m','vllm.entrypoints.openai.api_server','--model',model,
             '--served-model-name',role,'--host','127.0.0.1','--port',str(port),
             '--enable-prefix-caching','--seed','0','--dtype','bfloat16',
             '--max-model-len',str(args.max_model_len),'--gpu-memory-utilization',str(fraction),
             '--max-num-seqs',str(args.max_num_seqs),
             '--max-num-batched-tokens',str(getattr(args,role+'_max_num_batched_tokens',None) or args.max_num_batched_tokens),
             '--enable-chunked-prefill','--language-model-only']
    # KV tuyệt đối: footprint không phụ thuộc kích thước card (A100 80GB thử == 5090 32GB chấm).
    kv_gib=getattr(args,role+'_kv_gib',None)
    if kv_gib and getattr(args,'kv_flag',None):
        command+=[args.kv_flag,str(int(kv_gib*1024**3))]
    # Separates <think> from content so strict JSON schemas apply only to the final answer.
    if getattr(args,'reasoning_parser','qwen3'): command+=['--reasoning-parser',getattr(args,'reasoning_parser','qwen3')]
    if args.quantization: command+=['--quantization',args.quantization]
    if args.enforce_eager: command+=['--enforce-eager']
    return command


def server_env(gpu):
    """Môi trường cho vLLM chạy bằng Python của venv mà không 'activate' venv.

    - PATH thêm thư mục bin của venv: các công cụ cài bằng pip (ninja...) nằm ở đó; thiếu thì JIT báo
      "No such file or directory: 'ninja'".
    - Tắt sampler FlashInfer: agent luôn greedy (temperature 0) nên không cần top-k/top-p của FlashInfer,
      và tránh biên dịch JIT kernel lúc khởi động (cần ninja + nvcc khớp CUDA của torch).
    """
    env={**os.environ,'CUDA_VISIBLE_DEVICES':gpu,'TOKENIZERS_PARALLELISM':'false'}
    bin_dir=str(Path(sys.executable).parent)
    env['PATH']=bin_dir+os.pathsep+env.get('PATH','')
    env.setdefault('VLLM_USE_FLASHINFER_SAMPLER','0')
    return env


def weights_gib(model):
    """Dung lượng checkpoint trên đĩa (GiB) nếu model là thư mục local, ngược lại None."""
    path=Path(model)
    if not path.is_dir(): return None
    files=list(path.glob('*.safetensors')) or list(path.glob('*.bin'))
    return sum(f.stat().st_size for f in files)/1024**3 if files else None


# Đo ở run173949: non-torch ~2.2 GiB + activation ~0.7 GiB (prefill 2048) + CUDA graph <0.1 GiB ~ 3 GiB.
# Dung lượng file trên đĩa gồm cả vision encoder không nạp (9B: 17.98 vs 16.71; 4B: 8.68 vs 7.94 GiB),
# nên chỉ cộng 2.5 GiB. Đây là ước lượng để báo sớm; số đo thật lấy sau khi server sẵn sàng.
STATIC_OVERHEAD_GIB=2.5


def static_fit(role, model, args):
    """Ước lượng trước khi launch; None nếu không biết dung lượng weights."""
    w=weights_gib(model)
    if w is None: return None
    kv=getattr(args,role+'_kv_gib',0) or 0
    estimate=w+kv+STATIC_OVERHEAD_GIB
    return {'weights_gib':round(w,2),'kv_gib':kv,'estimate_gib':round(estimate,2),
            'device_limit_gib':args.device_limit_gib,'fits':estimate<=args.device_limit_gib}


def measured_footprint(logfile):
    """Footprint thật từ log vLLM: weights+non-torch + peak activation + CUDA graph + KV đang cấp."""
    text=read_attempt_log(logfile)
    usage=re.search(r'Actual usage is ([\d.]+) GiB for consumed memory.*?([\d.]+) GiB for peak activation.*?([\d.]+) GiB for CUDAGraph',text,re.S)
    kv=re.findall(r'Current kv cache memory in use is ([\d.]+) GiB',text) or re.findall(r'Available KV cache memory: ([\d.]+) GiB',text)
    if not usage or not kv: return None
    consumed,activation,graph=map(float,usage.groups())
    kv_gib=float(kv[-1])
    return {'consumed_gib':consumed,'activation_gib':activation,'cudagraph_gib':graph,'kv_gib':kv_gib,
            'footprint_gib':round(consumed+activation+graph+kv_gib,2)}


def failure_message(role, logfile, timed_out=False):
    tail=read_attempt_log(logfile)[-14000:]
    hint=''
    if free_memory_failure(logfile):
        hint='The request exceeds actual free VRAM after CUDA/process overhead. This is a startup reservation failure, before model/KV loading. See gpu_memory.jsonl for measured budgets.'
    elif 'KV cache' in tail and ('larger than' in tail or 'No available memory' in tail):
        hint='KV cache budget is insufficient. Adjust --coder_gpu_memory/--verifier_gpu_memory, prefill budget or context after checking both model budgets.'
    elif 'unrecognized arguments' in tail:
        hint='Installed vLLM does not accept a required flag. Check its version; do not silently re-enable the vision encoder.'
    return f"{role} {'startup timed out' if timed_out else 'failed'}. Inspect {logfile}. {hint}\n--- server log tail ---\n{tail}"


def stop_process(proc):
    # Each server was started in its own POSIX session; also clean engine children.
    if os.name!='nt':
        try: os.killpg(proc.pid,signal.SIGTERM)
        except ProcessLookupError: pass
    elif proc.poll() is None: proc.terminate()
    try: proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        if os.name!='nt':
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        else: proc.kill()
        proc.wait(timeout=10)


def main():
    p=argparse.ArgumentParser(); p.add_argument('--coder_model',default='Qwen/Qwen3.5-9B')
    p.add_argument('--verifier_model',default='Qwen/Qwen3.5-4B'); p.add_argument('--log_dir',type=Path,default=Path('khoa/server_logs'))
    p.add_argument('--profile',choices=['auto','g4','g4_coder','a10080','a10040','conservative'],default='auto')
    p.add_argument('--quantization',default=None); p.add_argument('--max_model_len',type=int)
    p.add_argument('--startup_timeout',type=int,default=900); p.add_argument('--offline',action='store_true')
    p.add_argument('--max_num_seqs',type=int,help='Maximum active sequences per model server')
    p.add_argument('--max_num_batched_tokens',type=int,help='Override prefill budget for both models')
    p.add_argument('--coder_max_num_batched_tokens',type=int); p.add_argument('--verifier_max_num_batched_tokens',type=int)
    p.add_argument('--coder_gpu_memory',type=float); p.add_argument('--verifier_gpu_memory',type=float)
    p.add_argument('--coder_pool_gib',type=float,help='Absolute coder pool cap; default 30 GiB, excluding process overhead')
    p.add_argument('--verifier_pool_gib',type=float,help='Absolute verifier pool cap; default 24 GiB')
    p.add_argument('--enforce_eager',action='store_true',help='Disable compilation/CUDA graphs for diagnosis; may reduce throughput')
    p.add_argument('--startup_reserve_mib',type=float,help='Reserve actual free VRAM for child CUDA startup before sizing each server')
    p.add_argument('--runtime_reserve_mib',type=float,help='Keep free VRAM for overlapping inference after the last server starts')
    p.add_argument('--warmup_concurrency',type=int); p.add_argument('--warmup_prompt_chars',type=int)
    p.add_argument('--skip_warmup',action='store_true',help='Diagnostic only: bypass real chat smoke test')
    p.add_argument('--skip_vram_monitor',action='store_true',help='Diagnostic only: disable measured coder VRAM guard')
    p.add_argument('--coder_kv_gib',type=float,help='Absolute KV cache per coder server (GiB); default from profile')
    p.add_argument('--verifier_kv_gib',type=float,help='Absolute KV cache per verifier server (GiB); default from profile')
    p.add_argument('--device_limit_gib',type=float,help='Each model must fit within this many GiB (target card); default 30 for 32GB (2 GiB reserve)')
    p.add_argument('--allow_fraction_fallback',action='store_true',
                   help='Allow launching when vLLM lacks --kv-cache-memory-bytes (footprint then depends on card size)')
    p.add_argument('--coder_process_limit_gib',type=float,default=None,help='Measured process-family guard; default = device_limit_gib')
    p.add_argument('--reasoning_parser',default='qwen3',help="vLLM reasoning parser (Qwen3.5 model card: qwen3); '' disables")
    p.add_argument('--no_thinking',action='store_true',help='Warm up with thinking disabled (must match run.py)')
    p.add_argument('--coder_only',action='store_true',help='Launch only the 9B coder (for --code_vote --no_verifier)')
    p.add_argument('--code_vote',action='store_true',help='Warm only stages used by the code-vote pipeline')
    p.add_argument('--chase_vote',action='store_true',help='Warm chase planning and pairwise selector stages')
    a=p.parse_args(); a.log_dir.mkdir(parents=True,exist_ok=True)
    if a.profile=='g4_coder' and not a.coder_only:
        p.error('--profile g4_coder requires --coder_only (no memory is reserved for a verifier)')
    layout=gpu_layout(); launched=[]
    roles=[('coder',a.coder_model)] if a.coder_only else [('coder',a.coder_model),('verifier',a.verifier_model)]
    layout=layout[:len(roles)]
    a.kv_flag=kv_cache_flag()
    if not a.kv_flag:
        msg='Installed vLLM does not support --kv-cache-memory-bytes; KV would be sized from a VRAM fraction and the footprint would differ between A100 and the 32GB target.'
        if not a.allow_fraction_fallback: p.error(msg+' Upgrade vLLM or pass --allow_fraction_fallback for diagnosis only.')
        print('WARNING: '+msg,flush=True)
    for value in [a.startup_reserve_mib,a.runtime_reserve_mib]:
        if value is not None and value<0: p.error('Memory reserves must be nonnegative')
    for i,override in enumerate([a.coder_gpu_memory]+([] if a.coder_only else [a.verifier_gpu_memory])):
        if override is not None:
            if not 0<override<1: p.error('GPU memory fractions must be between 0 and 1')
            layout[i]=(layout[i][0],override)
    if len(layout)>1 and layout[0][0]==layout[1][0] and sum(x[1] for x in layout)>.99+1e-9:
        p.error('Two servers on one GPU must use combined fractions <= 0.99')
    try:
        for i,(role,model) in enumerate(roles):
            gpu,target_fraction=layout[i]; port=8000+i
            import socket
            with socket.socket() as sock:
                if sock.connect_ex(('127.0.0.1',port))==0:
                    raise RuntimeError(f'Port {port} is already in use; stop the previous server before launching.')
            env=server_env(gpu)
            if a.offline: env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
            logfile=a.log_dir/(role+'.log')
            attempt_history=[]; retry_ceiling=target_fraction
            for attempt in range(2):
                snapshot=gpu_memory_snapshot(gpu)
                if not hasattr(a,'effective_profile'):
                    resolve_settings(a,snapshot['total_mib'])
                    if min(a.max_model_len,a.max_num_seqs,a.coder_max_num_batched_tokens,a.verifier_max_num_batched_tokens,a.warmup_concurrency)<1:
                        p.error('Context, sequence, batch and warmup settings must be positive')
                    if a.coder_process_limit_gib is None: a.coder_process_limit_gib=a.device_limit_gib
                    print(f'Profile: {a.effective_profile}; runtime reserve={a.runtime_reserve_mib:.0f} MiB; '
                          f'KV coder/verifier={a.coder_kv_gib}/{a.verifier_kv_gib} GiB; per-model limit={a.device_limit_gib} GiB',flush=True)
                if attempt==0 and i==0 and len(layout)>1 and layout[0][0]==layout[1][0]:
                    fits=[static_fit(r,m,a) for r,m in (('coder',a.coder_model),('verifier',a.verifier_model))]
                    if all(fits):
                        total=round(sum(f['estimate_gib'] for f in fits),2)
                        print(f'Colocated estimate on GPU {gpu}: {total} GiB (limit {a.colocated_limit_gib} GiB)',flush=True)
                        if total>a.colocated_limit_gib:
                            print(f'WARNING: colocated estimate {total} GiB is above {a.colocated_limit_gib} GiB; '
                                  'if the verifier fails with OOM, lower --coder_kv_gib/--verifier_kv_gib.',flush=True)
                if attempt==0:
                    fit=static_fit(role,model,a)
                    if fit:
                        print(f'{role}: static fit estimate {fit}',flush=True)
                        if not fit['fits']:
                            raise RuntimeError(f'{role} cannot fit one {a.device_limit_gib} GiB GPU: {fit}. '
                                               'Lower --'+role+'_kv_gib or use a validated quantized checkpoint.')
                record_snapshot(a.log_dir/'gpu_memory.jsonl','before_launch',role,snapshot)
                last_on_gpu=not any(other_gpu==gpu for other_gpu,_ in layout[i+1:])
                reserve=a.startup_reserve_mib+(a.runtime_reserve_mib if last_on_gpu else 0)
                pool_gib=getattr(a,role+'_pool_gib')
                if pool_gib<=0: p.error('Model pool GiB caps must be positive')
                fraction=bounded_fraction(retry_ceiling,snapshot,reserve,pool_gib)
                base=server_command(role,model,port,fraction,a)
                config={'attempt':attempt+1,'model':model,'gpu':gpu,
                    'target_gpu_memory_utilization':target_fraction,'gpu_memory_utilization':fraction,
                    'startup_reserve_mib':a.startup_reserve_mib,'memory_before_launch':snapshot,
                    'runtime_reserve_mib':a.runtime_reserve_mib,'effective_reserve_mib':reserve,'profile':a.effective_profile,
                    'pool_cap_gib':pool_gib,'requested_pool_gib':fraction*snapshot['total_mib']/1024,
                    'max_model_len':a.max_model_len,'max_num_seqs':a.max_num_seqs,
                    'kv_cache_gib':getattr(a,role+'_kv_gib',None) if a.kv_flag else None,'kv_flag':a.kv_flag,
                    'device_limit_gib':a.device_limit_gib,
                    'quantization':a.quantization,'offline':a.offline,'language_model_only':True,
                    'max_num_batched_tokens':getattr(a,role+'_max_num_batched_tokens'),'enforce_eager':a.enforce_eager,'command':base}
                attempt_history.append(config)
                (a.log_dir/(role+'.config.json')).write_text(json.dumps({**config,'attempts':attempt_history},ensure_ascii=False,indent=2),encoding='utf-8')
                print(f'{role}: free={snapshot["free_mib"]/1024:.2f} GiB, target={target_fraction:.4f}, actual fraction={fraction:.4f}',flush=True)
                with logfile.open('a',encoding='utf-8') as log:
                    log.write('\nLAUNCH '+json.dumps(base)+'\n'); log.flush()
                    proc=subprocess.Popen(base,stdout=log,stderr=subprocess.STDOUT,env=env,
                                          creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
                                          start_new_session=os.name!='nt')
                launched.append(proc)
                deadline=time.monotonic()+a.startup_timeout
                ready=False
                while time.monotonic()<deadline and proc.poll() is None:
                    try:
                        if requests.get(f'http://127.0.0.1:{port}/health',timeout=2).ok: ready=True; break
                    except requests.RequestException: pass
                    time.sleep(2)
                after=gpu_memory_snapshot(gpu)
                record_snapshot(a.log_dir/'gpu_memory.jsonl','ready' if ready else 'failed',role,after)
                if ready:
                    footprint=measured_footprint(logfile)
                    if footprint is None:
                        # vLLM không in dòng tổng hợp khi KV cấp tuyệt đối: đo chênh lệch VRAM của card.
                        delta=(after['used_mib']-snapshot['used_mib'])/1024
                        footprint={'source':'nvidia-smi delta','footprint_gib':round(delta,2)}
                    config.update(footprint=footprint,
                                  fits_single_gpu=None if footprint is None else footprint['footprint_gib']<=a.device_limit_gib)
                    (a.log_dir/(role+'.config.json')).write_text(json.dumps({**config,'attempts':attempt_history},ensure_ascii=False,indent=2),encoding='utf-8')
                    print(f'{role}: measured footprint {footprint} (limit {a.device_limit_gib} GiB)',flush=True)
                    if footprint and footprint['footprint_gib']>a.device_limit_gib:
                        raise RuntimeError(f'{role} footprint {footprint["footprint_gib"]} GiB exceeds the single-GPU limit '
                                           f'{a.device_limit_gib} GiB; it would not fit the 32GB grading card.')
                    break
                measured=free_memory_failure(logfile)
                if attempt==0 and measured:
                    # Only retry this early reservation error, using the exact engine measurement.
                    retry_ceiling=bounded_fraction(fraction,measured,512+(a.runtime_reserve_mib if last_on_gpu else 0))
                    if retry_ceiling<fraction:
                        stop_process(proc); launched.remove(proc)
                        print(f'{role}: retry once using engine-measured free VRAM, ceiling={retry_ceiling:.4f}',flush=True)
                        continue
                raise RuntimeError(failure_message(role,logfile,proc.poll() is None))
            print(f'{role}: http://127.0.0.1:{port}/v1 pid={proc.pid}',flush=True)
        if len(layout)>1 and layout[0][0]==layout[1][0]:
            used={r:json.loads((a.log_dir/(r+'.config.json')).read_text(encoding='utf-8')).get('footprint') or {} for r in ('coder','verifier')}
            total=round(sum(f.get('footprint_gib',0) for f in used.values()),2)
            (a.log_dir/'colocated_footprint.json').write_text(json.dumps({'gpu':layout[0][0],'total_gib':total,
                'limit_gib':a.colocated_limit_gib,**{r:f.get('footprint_gib') for r,f in used.items()}},indent=2),encoding='utf-8')
            print(f'Both models on GPU {layout[0][0]}: measured total {total} GiB',flush=True)
        pids={role:proc.pid for (role,_),proc in zip(roles,launched)}
        (a.log_dir/'pids.json').write_text(json.dumps(pids),encoding='utf-8')
        if not a.skip_vram_monitor:
            with (a.log_dir/'vram_monitor.log').open('a') as monitor_log:
                monitor=subprocess.Popen([sys.executable,str(Path(__file__).with_name('monitor_vram.py')),
                    '--log_dir',str(a.log_dir),'--coder_limit_gib',str(a.coder_process_limit_gib),
                    '--verifier_limit_gib',str(a.device_limit_gib)],
                    stdout=monitor_log,stderr=subprocess.STDOUT,start_new_session=os.name!='nt',
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            launched.append(monitor);pids['vram_monitor']=monitor.pid
            ready_deadline=time.monotonic()+10
            while not monitor_ready_for(a.log_dir/'vram_monitor_ready.json',monitor.pid) and monitor.poll() is None and time.monotonic()<ready_deadline:
                time.sleep(.1)
            if monitor.poll() is not None or not monitor_ready_for(a.log_dir/'vram_monitor_ready.json',monitor.pid):
                raise RuntimeError('VRAM monitor did not start; inspect vram_monitor.log')
        if not a.skip_warmup:
            from warmup_servers import warmup_servers
            report=warmup_servers(a.log_dir/'warmup.json',a.warmup_concurrency,a.warmup_prompt_chars,
                                  thinking=not a.no_thinking,coder_only=a.coder_only,code_vote=a.code_vote,
                                  chase_vote=a.chase_vote)
            for gpu in sorted({x[0] for x in layout}):
                record_snapshot(a.log_dir/'gpu_memory.jsonl','after_chat_warmup','both',gpu_memory_snapshot(gpu))
            print(f'Real chat warmup passed: {len(report["calls"])} calls in {report["seconds"]:.1f}s',flush=True)
        if not a.skip_vram_monitor and monitor.poll() is not None:
            raise RuntimeError('VRAM monitor stopped during warmup; inspect vram_monitor.log/model_vram_peaks.json')
        (a.log_dir/'pids.json').write_text(json.dumps(pids),encoding='utf-8')
        print('Servers ready. Stop by terminating the PIDs in pids.json.',flush=True)
    except BaseException:
        for proc in launched:
            stop_process(proc)
        raise


if __name__=='__main__': main()

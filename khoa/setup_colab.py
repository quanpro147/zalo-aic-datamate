"""Prepare persistent assets on CPU; restore an isolated project environment on Colab.

All package installs target a project venv or a private bootstrap directory. Never
install GPU dependencies into the notebook kernel's site-packages.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import sysconfig
import time

SOURCE=Path(__file__).resolve().parent
REQUIREMENTS=SOURCE/'requirements-gpu.txt'
MODELS={'coder':'Qwen/Qwen3.5-9B','verifier':'Qwen/Qwen3.5-4B'}


def clean_env():
    env=os.environ.copy()
    env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None)
    env['PYTHONNOUSERSITE']='1'
    return env


def run(command):
    print('SETUP',repr([str(x) for x in command]),flush=True)
    subprocess.run([str(x) for x in command],check=True,env=clean_env())


PLATFORM_KEYS=('python','platform','machine','abi')


def requirement_specs():
    """Dòng yêu cầu thật (bỏ comment, dòng trống, -r, CRLF): upload từ Windows hay sửa comment không đổi key."""
    specs=[]
    for p in (REQUIREMENTS,SOURCE/'requirements.txt'):
        for line in p.read_text(encoding='utf-8').splitlines():
            line=line.split('#',1)[0].strip()
            if line and not line.startswith('-'): specs.append(line)
    return sorted(set(specs))


def identity():
    specs=requirement_specs()
    config={'python':f'{sys.version_info.major}.{sys.version_info.minor}',
            'platform':sys.platform,'machine':platform.machine(),'abi':sysconfig.get_config_var('SOABI'),
            'requirements':hashlib.sha256('\n'.join(specs).encode()).hexdigest(),'requirement_specs':specs}
    return hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()[:16],config


def lock_satisfies(lock_text,specs):
    """lock.txt (pip freeze) có đủ mọi gói, đúng phiên bản yêu cầu? Trả list gói không thỏa."""
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError:
        return ['packaging not available']
    pinned={}
    for line in lock_text.splitlines():
        if '==' in line:
            name,version=line.split('==',1)
            pinned[canonicalize_name(name.strip())]=version.strip()
    missing=[]
    for spec in specs:
        req=Requirement(spec);version=pinned.get(canonicalize_name(req.name))
        if version is None or (req.specifier and not req.specifier.contains(version,prereleases=True)):
            missing.append(spec)
    return missing


def find_environment(assets,key,config):
    """Môi trường đã prepare: đúng key, hoặc bản cũ cùng Python/platform/ABI mà lock.txt thỏa mọi yêu cầu.

    Trả (thư mục, ghi chú). Không tìm được thì ném lỗi liệt kê lý do từng bản trên Drive.
    """
    root=Path(assets)/'environments';exact=root/key
    names=('manifest.json','lock.txt','wheels.tar')
    if all((exact/n).exists() for n in names): return exact,'exact key'
    reasons=[]
    for env in sorted(root.glob('*')) if root.exists() else []:
        if not env.is_dir() or env==exact: continue
        absent=[n for n in names if not (env/n).exists()]
        if absent: reasons.append(f'{env.name}: thiếu {absent} (prepare chưa chạy xong)'); continue
        manifest=json.loads((env/'manifest.json').read_text())
        diff={k:(manifest.get(k),config[k]) for k in PLATFORM_KEYS if manifest.get(k)!=config[k]}
        if diff: reasons.append(f'{env.name}: khác runtime {diff}'); continue
        missing=lock_satisfies((env/'lock.txt').read_text(),config['requirement_specs'])
        if missing: reasons.append(f'{env.name}: lock.txt không thỏa {missing}'); continue
        return env,f'compatible environment {env.name} (requirements text changed, packages still satisfy)'
    detail='\n  - '.join(reasons) if reasons else ('chưa có môi trường nào trong '+str(root))
    raise FileNotFoundError(
        f'Không tìm thấy wheels/venv đã chuẩn bị cho runtime này (key {key}, Python {config["python"]}, ABI {config["abi"]}).\n'
        f'  - {detail}\n'
        'Cách sửa: upload bản khoa/ mới nhất lên Drive, mở prepare_assets.ipynb trên runtime CPU, chạy hết các cell '
        '(tải wheels + 2 model, lần đầu mất khá lâu), rồi chạy lại colab_run.ipynb trên GPU.')


def pack_directory(source,archive):
    source,archive=Path(source),Path(archive)
    archive.parent.mkdir(parents=True,exist_ok=True)
    temporary=archive.with_name(archive.name+'.tmp')
    with tarfile.open(temporary,'w') as tar:
        for path in sorted(source.rglob('*')):
            if path.is_file() and not path.is_symlink(): tar.add(path,arcname=path.relative_to(source),recursive=False)
    temporary.replace(archive)


def unpack_directory(archive,destination):
    destination=Path(destination).resolve();destination.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive) as tar:
        members=tar.getmembers()
        for member in members:
            target=(destination/member.name).resolve()
            if not target.is_relative_to(destination) or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe cache archive member: '+member.name)
        if hasattr(tarfile,'data_filter'): tar.extractall(destination,members=members,filter='data')
        else: tar.extractall(destination,members=members)


def python_in(env):
    return Path(env)/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def ensure_uv(wheels,work):
    # pip --target modifies only this private directory, never Colab packages.
    target=Path(work)/'bootstrap'
    executable=target/('Scripts/uv.exe' if os.name=='nt' else 'bin/uv')
    if not executable.exists():
        run([sys.executable,'-m','pip','install','--no-deps','--no-index',
             '--find-links',wheels,'--target',target,'uv'])
    return executable


def ensure_environment(wheels,work,lock=None):
    work=Path(work);env=work/'env';marker=env/'.zaic_complete.json'
    lock_text=Path(lock).read_text() if lock else REQUIREMENTS.read_text()+(SOURCE/'requirements.txt').read_text()
    signature=hashlib.sha256(lock_text.encode()).hexdigest()
    if marker.exists() and json.loads(marker.read_text()).get('signature')==signature and python_in(env).exists():
        print('Reuse project environment:',env,flush=True);return python_in(env)
    uv=ensure_uv(wheels,work)
    if not python_in(env).exists(): run([uv,'venv','--python',sys.executable,env])
    args=[uv,'pip','install','--python',python_in(env),'--no-index','--find-links',wheels,'-r',lock or REQUIREMENTS]
    if not lock: args+=['pip']
    run(args)
    # lock.txt (pip freeze) không chứa pip nên venv khôi phục không có pip: kiểm tra bằng uv.
    run([uv,'pip','check','--python',python_in(env)])
    marker.write_text(json.dumps({'signature':signature}),encoding='utf-8')
    return python_in(env)


def download_models(assets):
    from huggingface_hub import HfApi,snapshot_download
    root=Path(assets)/'models';root.mkdir(parents=True,exist_ok=True)
    manifest_path=root/'manifest.json'
    manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    for role,repo in MODELS.items():
        record=manifest.get(role)
        revision=record['revision'] if record else HfApi().model_info(repo).sha
        relative=f"{repo.rsplit('/',1)[1]}/{revision}"
        folder=root/relative
        snapshot_download(repo,revision=revision,local_dir=str(folder))
        files={p.relative_to(folder).as_posix():p.stat().st_size for p in folder.rglob('*')
               if p.is_file() and not p.is_symlink() and '.cache' not in p.relative_to(folder).parts}
        if not any(name.endswith('.safetensors') for name in files): raise ValueError('Missing weights: '+repo)
        manifest[role]={'repo':repo,'revision':revision,'directory':relative,'files':files}
        manifest_path.write_text(json.dumps(manifest,indent=2),encoding='utf-8')


def fetch_model(repo,revision,dest):
    """Tải checkpoint thẳng từ Hugging Face xuống SSD (chạy bằng Python của project venv).

    Nhanh hơn copy ~27 GiB từ Drive FUSE. revision=None -> bản mới nhất, được ghi vào marker.
    """
    from huggingface_hub import HfApi,snapshot_download
    os.environ.setdefault('HF_XET_HIGH_PERFORMANCE','1')
    dest=Path(dest);marker=dest/'.zaic_revision'
    revision=revision or HfApi().model_info(repo).sha
    if marker.exists() and marker.read_text()==revision and any(dest.glob('*.safetensors')):
        print(f'Model already on SSD: {repo}@{revision[:10]} -> {dest}',flush=True);return
    print(f'Downloading {repo}@{revision[:10]} from Hugging Face -> {dest}',flush=True)
    started=time.monotonic()
    snapshot_download(repo,revision=revision,local_dir=str(dest),max_workers=16)
    if not any(dest.glob('*.safetensors')): raise ValueError('Missing weights after download: '+repo)
    size=sum(p.stat().st_size for p in dest.rglob('*') if p.is_file() and '.cache' not in p.parts)
    seconds=time.monotonic()-started
    print(f'  {size/1024**3:.1f} GiB in {seconds:.0f}s ({size/1024**2/max(seconds,1e-3):.0f} MB/s)',flush=True)
    marker.write_text(revision,encoding='utf-8')


def prepare(assets,local_root,with_models=False):
    """Chỉ chuẩn bị wheels/lock trên Drive. Model tải thẳng từ Hugging Face ở phiên GPU (nhanh hơn copy từ Drive)."""
    key,config=identity();work=Path(local_root)/key;wheels=work/'wheels'
    wheels.mkdir(parents=True,exist_ok=True)
    environment=Path(assets)/'environments'/key
    try:
        existing,how=find_environment(assets,key,config)
    except FileNotFoundError:
        existing=None
    if existing is not None and not with_models:
        print(f'Persistent wheel environment already complete: {existing} ({how})',flush=True);return
    # Downloads do not modify the host environment and require no GPU.
    run([sys.executable,'-m','pip','download','--only-binary=:all:','-r',REQUIREMENTS,'pip','uv','--dest',wheels])
    py=ensure_environment(wheels,work)
    freeze=subprocess.check_output([str(py),'-m','pip','freeze'],text=True,env=clean_env())
    environment.mkdir(parents=True,exist_ok=True)
    (environment/'lock.txt').write_text(freeze,encoding='utf-8')
    pack_directory(wheels,environment/'wheels.tar')
    (environment/'manifest.json').write_text(json.dumps({'key':key,**config},indent=2),encoding='utf-8')
    if with_models: run([py,SOURCE/'setup_colab.py','download-models','--assets_dir',assets])
    print('Persistent assets prepared:',assets,flush=True)


def restore(assets,local_root,state_file,coder_only=False,profile='a10080'):
    started=time.monotonic();timing={}
    assets=Path(assets).resolve();key,config=identity()
    persistent,how=find_environment(assets,key,config)
    print(f'Wheel environment: {persistent} ({how})',flush=True)
    key=persistent.name;work=Path(local_root)/key
    manifest=json.loads((persistent/'manifest.json').read_text())
    if any(manifest.get(k)!=config[k] for k in PLATFORM_KEYS): raise ValueError('Cached wheel environment is incompatible with this runtime')
    # Ghim revision đã dùng trước đây (manifest model cũ trên Drive) để kết quả tái lập được.
    model_manifest=assets/'models/manifest.json'
    pinned={role:r['revision'] for role,r in json.loads(model_manifest.read_text()).items()} if model_manifest.exists() else {}
    wheels=work/'wheels';extracted=work/'wheels_ready'
    work.mkdir(parents=True,exist_ok=True)
    stamp=str((persistent/'wheels.tar').stat().st_size)+hashlib.sha256((persistent/'lock.txt').read_bytes()).hexdigest()
    if not extracted.exists() or extracted.read_text()!=stamp:
        unpack_directory(persistent/'wheels.tar',wheels);extracted.write_text(stamp)
    timing['restore_wheels_seconds']=round(time.monotonic()-started,3)
    py=ensure_environment(wheels,work,persistent/'lock.txt')
    timing['venv_ready_seconds']=round(time.monotonic()-started,3)
    selected_models={role:repo for role,repo in MODELS.items() if not coder_only or role=='coder'}
    print('Wheels + venv ready; restoring models: '+', '.join(selected_models),flush=True)
    models={};revisions={}
    for index,(role,repo) in enumerate(selected_models.items(),1):
        print(f'[{index}/{len(selected_models)}] Restoring {role}: {repo}',flush=True)
        dest=Path(local_root)/'models'/role
        command=[py,SOURCE/'setup_colab.py','fetch-model','--repo',repo,'--dest',dest]
        if pinned.get(role): command+=['--revision',pinned[role]]
        run(command)
        models[role]=str(dest);revisions[role]=(dest/'.zaic_revision').read_text().strip()
    timing['models_ready_seconds']=round(time.monotonic()-started,3)
    gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip()
    from runtime_profiles import PROFILES
    compatibility={'environment':key,'lock':hashlib.sha256((persistent/'lock.txt').read_bytes()).hexdigest(),
                   'gpu':gpu,'profile':PROFILES[profile],'models':revisions}
    compile_key=hashlib.sha256(json.dumps(compatibility,sort_keys=True).encode()).hexdigest()[:16]
    compile_root=Path(local_root)/'compiled'/compile_key;archive=assets/'compiled'/(compile_key+'.tar')
    if archive.exists() and not compile_root.exists(): unpack_directory(archive,compile_root)
    compile_root.mkdir(parents=True,exist_ok=True)
    state={'python':str(py),'environment_key':key,'assets_dir':str(assets),'models':models,'coder_only':coder_only,'profile':profile,
           'setup_seconds':round(time.monotonic()-started,3),'setup_timing_cumulative':timing,
           'model_revisions':revisions,
           'compile_key':compile_key,'compile_root':str(compile_root),'compile_archive':str(archive),
           'environment_variables':{'VLLM_CACHE_ROOT':str(compile_root/'vllm'),
               'TRITON_CACHE_DIR':str(compile_root/'triton'),'TORCHINDUCTOR_CACHE_DIR':str(compile_root/'inductor')}}
    Path(state_file).parent.mkdir(parents=True,exist_ok=True)
    Path(state_file).write_text(json.dumps(state,indent=2),encoding='utf-8')
    print('Project environment and models restored. State:',state_file,flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['prepare','restore','download-models','fetch-model','save-compiled'])
    p.add_argument('--assets_dir',type=Path);p.add_argument('--local_root',type=Path,default=Path('/content/zaic_runtime'))
    p.add_argument('--state_file',type=Path)
    p.add_argument('--with_models',action='store_true',help='prepare: also store model weights on Drive (old flow)')
    p.add_argument('--coder_only',action='store_true',help='restore: download/restore only the coder checkpoint')
    p.add_argument('--profile',default='a10080',choices=['a10040','a10080','g4','g4_coder','conservative'],help='restore: profile included in compile-cache identity')
    p.add_argument('--repo');p.add_argument('--revision');p.add_argument('--dest',type=Path)
    a=p.parse_args()
    if a.action in ('prepare','restore','download-models') and a.assets_dir is None: p.error('--assets_dir required')
    if a.action=='fetch-model':
        if not a.repo or not a.dest: p.error('--repo and --dest required')
        fetch_model(a.repo,a.revision,a.dest);return
    if a.action=='prepare': prepare(a.assets_dir,a.local_root,a.with_models)
    elif a.action=='download-models': download_models(a.assets_dir)
    elif a.action=='restore':
        if a.state_file is None:p.error('--state_file required')
        restore(a.assets_dir,a.local_root,a.state_file,coder_only=a.coder_only,profile=a.profile)
    else:
        if a.state_file is None:p.error('--state_file required')
        state=json.loads(a.state_file.read_text())
        if not Path(state['compile_archive']).exists(): pack_directory(state['compile_root'],state['compile_archive'])
        print('Compile cache saved:',state['compile_archive'])


if __name__=='__main__': main()

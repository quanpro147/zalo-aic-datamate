"""Download a Colab checkpoint from Drive, resume on molab, upload checkpoints.

This deliberately writes to a NEW remote run. It never mutates the Colab run.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path, PurePosixPath


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def remote_join(*parts):
    return str(PurePosixPath(*[str(x).strip("/") for x in parts if str(x)]))


def locate_drive_root(fs, requested="AUTO"):
    """Inspect only Drive entry points and their named containers, never all files."""
    roots = ([requested] if requested != "AUTO" else
             ["ZAIC", "MyDrive/ZAIC", "My Drive/ZAIC", "root/ZAIC"])
    listings = {}
    if requested == "AUTO":
        queue = [(path, 0) for path in ("", "/", "root", "MyDrive", "My Drive")]
        seen = set()
        while queue:
            path, depth = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            try:
                entries = fs.ls(path, detail=True)
            except Exception as exc:
                listings[path] = f"{type(exc).__name__}: {exc}"
                continue
            names = [entry["name"] if isinstance(entry, dict) else entry for entry in entries]
            listings[path] = names[:30]
            print(f"Drive listing {path or '<root>'}: {names[:30]}", flush=True)
            for name in names:
                leaf = PurePosixPath(name).name
                if leaf == "ZAIC":
                    roots.append(name)
                elif leaf == "khoa":
                    roots.append(str(PurePosixPath(name).parent))
                elif depth < 2 and leaf in ("MyDrive", "My Drive", "root"):
                    queue.append((name, depth + 1))
    found = []
    for root in dict.fromkeys(roots):
        manifest = remote_join(root, "khoa/lora_v2_train/DATA_MANIFEST.json")
        try:
            exists = fs.exists(manifest)
        except Exception as exc:
            print(f"Cannot inspect {manifest}: {type(exc).__name__}: {exc}", flush=True)
            continue
        if exists:
            found.append(root)
    if len(found) != 1:
        raise RuntimeError(
            f"Could not uniquely locate training package; matching roots={found}. "
            f"Checked roots={list(dict.fromkeys(roots))}. "
            f"Drive entry listings={listings}. "
            "Verify the authenticated Google account contains ZAIC/khoa/lora_v2_train/"
            "DATA_MANIFEST.json; set Drive root to the ZAIC path shown in the listing."
        )
    return found[0]


def download_tree(fs, remote, local):
    local=Path(local);local.mkdir(parents=True,exist_ok=True)
    files=fs.find(remote)
    if not files: raise FileNotFoundError(f"Drive folder is empty/missing: {remote}")
    for index,path in enumerate(files,1):
        info=fs.info(path)
        if info.get("type")=="directory": continue
        rel=PurePosixPath(path).relative_to(PurePosixPath(remote))
        target=local.joinpath(*rel.parts);target.parent.mkdir(parents=True,exist_ok=True)
        fs.get_file(path,str(target))
        print(f"[{index}/{len(files)}] downloaded {rel}",flush=True)


def upload_tree(fs, local, remote):
    local=Path(local);files=[p for p in local.rglob("*") if p.is_file()]
    for index,path in enumerate(files,1):
        rel=path.relative_to(local).as_posix();target=remote_join(remote,rel)
        parent=str(PurePosixPath(target).parent)
        fs.makedirs(parent,exist_ok=True);fs.put_file(str(path),target)
        print(f"[{index}/{len(files)}] uploaded {rel}",flush=True)


def make_venv(env, package):
    env=Path(env);python=env/"bin/python"
    if not python.exists():
        # Isolated venv: molab's system torch 2.11/torchvision must not leak into training.
        subprocess.run([sys.executable,"-m","venv",str(env)],check=True)
        subprocess.run([str(python),"-m","pip","install","--progress-bar","off","--upgrade","pip"],check=True)
    for name,command in (("install_train",[python,"-m","pip","install","--progress-bar","off","-r",package/"requirements-train.txt"]),
                         ("install_kernels",[python,package/"install_kernels_molab.py"])):
        with (package.parent/(name+".log")).open("w",encoding="utf-8") as log:
            proc=subprocess.Popen(list(map(str,command)),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
            for line in proc.stdout:
                print(line,end="",flush=True);log.write(line);log.flush()
            code=proc.wait()
            if code: raise subprocess.CalledProcessError(code,command)
    return python


def main(argv=None, fs=None):
    p=argparse.ArgumentParser()
    p.add_argument("--drive_root",default="AUTO",help="AUTO detects ZAIC, MyDrive/ZAIC, or My Drive/ZAIC")
    p.add_argument("--source_run",required=True,help="Colab run currently containing checkpoint-XXXX")
    p.add_argument("--source_checkpoint",required=True,help="Example: checkpoint-0040")
    p.add_argument("--molab_run",required=True,help="New Drive run name; source run is never overwritten")
    p.add_argument("--stop_after_step",required=True,type=int,help="Use source step + 10 for the first benchmark")
    p.add_argument("--work",type=Path,default=Path("/tmp/zaic_molab"))
    p.add_argument("--reuse_local",action="store_true",help="Reuse verified downloads and repaired environment after a setup failure")
    a=p.parse_args(argv)
    # The marimo kernel exports PYTHONSAFEPATH=1 (hides the trainer's own folder from sys.path) and
    # PYTHONPATH/LD_LIBRARY_PATH/CUDA_HOME for its CUDA-13 stack; none may leak into the torch-2.10 venv.
    for name in ("PYTHONSAFEPATH","PYTHONPATH","LD_LIBRARY_PATH","CUDA_HOME"): os.environ.pop(name,None)
    print("[0/4] Preparing resume probe",flush=True)
    if fs is None:
        from gdrive_fsspec import GoogleDriveFileSystem
        fs=GoogleDriveFileSystem(token="cache",auth_kwargs={"use_local_webserver":False},
                                use_listings_cache=True,skip_instance_cache=True)
    a.drive_root=locate_drive_root(fs,a.drive_root)
    print(f"Detected Drive root: {a.drive_root}",flush=True)
    package_remote=remote_join(a.drive_root,"khoa/lora_v2_train")
    parent_run="lora_v2_a100_20261112_144332_752036";parent_cp="checkpoint-0021"
    source_remote=remote_join(a.drive_root,"khoa/results",a.source_run)
    output_remote=remote_join(a.drive_root,"khoa/results",a.molab_run)
    required=[remote_join(source_remote,a.source_checkpoint,"checkpoint_state.json"),
              remote_join(a.drive_root,"khoa/results",parent_run,parent_cp,"adapter_config.json")]
    for path in required:
        if not fs.exists(path): raise FileNotFoundError(f"Required resume asset missing: {path}")
    print("[1/4] Drive preflight passed; downloading training assets",flush=True)
    work=a.work.resolve();package=work/"package";results=work/"results";output=results/a.molab_run
    parent=results/parent_run
    if a.reuse_local:
        transported=json.loads((output/"transport_manifest.json").read_text())
        if not transported or not (output/a.source_checkpoint/"checkpoint_state.json").is_file():
            raise ValueError("Local recovery has no matching source checkpoint")
        for rel,expected_hash in transported.items():
            if digest(output/rel)!=expected_hash: raise ValueError(f"Local checkpoint hash changed: {rel}")
        if (output/"train_status.json").exists():
            raise RuntimeError("This local run already has training status; inspect it before rerunning")
        python=work/"env_torch210/bin/python"
        if not python.is_file(): raise FileNotFoundError(python)
        print("[2/4] Local checkpoint hashes verified; reusing repaired environment",flush=True)
    else:
        if work.exists(): shutil.rmtree(work)
        work.mkdir(parents=True);results.mkdir()
        download_tree(fs,package_remote,package)
        # Overlay the molab-specific audited trainer/installer from this folder.
        overlay=Path(__file__).resolve().parent
        for name in ("train_lora_molab.py","train_kernels.py","install_kernels_molab.py",
                     "requirements-train.txt","requirements-train-kernels.txt","unpack_sft.py"):
            shutil.copy2(overlay/name,package/name)
        download_tree(fs,remote_join(a.drive_root,"khoa/results",parent_run,parent_cp),parent/parent_cp)
        fs.get_file(remote_join(a.drive_root,"khoa/results",parent_run,"train_config.json"),str(parent/"train_config.json"))
        output.mkdir();download_tree(fs,remote_join(source_remote,a.source_checkpoint),output/a.source_checkpoint)
        transported={p.relative_to(output).as_posix():digest(p) for p in output.rglob("*") if p.is_file()}
        (output/"transport_manifest.json").write_text(json.dumps(transported,indent=2)+"\n",encoding="utf-8")
        print("[2/4] Downloads complete; installing environment and CUDA kernels",flush=True)
        env=work/"env_torch210";python=make_venv(env,package)
    data=work/"sft.jsonl";subprocess.run([python,package/"unpack_sft.py","--package",package/"dataset_factored.json","--out",data],check=True)
    expected=json.loads((package/"DATA_MANIFEST.json").read_text())["output_sha256"]
    if digest(data)!=expected: raise ValueError("Dataset SHA mismatch after Drive transport/unpack")
    command=[python,package/"train_lora_molab.py","--data",data,"--output",output,"--mode","auto",
             "--max_length","32768","--epochs","1","--grad_accum","16","--rank","16",
             "--learning_rate","0.00002","--save_steps","10","--require_fast_kernels",
             "--init_adapter",parent/parent_cp,"--resume",output/a.source_checkpoint,
             "--portable_resume","--stop_after_step",str(a.stop_after_step),
             "--output_created_by_notebook"]
    print("[3/4] Dataset hash verified; starting portable resume",flush=True)
    print("STARTING:"," ".join(map(str,command)),flush=True)
    log=(output/"molab_training.log").open("a",encoding="utf-8")
    process=subprocess.Popen(list(map(str,command)),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
    synced=set()
    for line in process.stdout:
        print(line,end="",flush=True);log.write(line);log.flush()
        match=re.search(r"saved (.+checkpoint-\d+)",line)
        if match:
            checkpoint=Path(match.group(1));upload_tree(fs,checkpoint,remote_join(output_remote,checkpoint.name));synced.add(checkpoint.name)
    code=process.wait();log.close()
    # Upload small audit/status/log files even after failure. Completed checkpoint
    # folders were already uploaded immediately when their marker was written.
    for path in output.iterdir():
        if path.is_file():
            fs.makedirs(output_remote,exist_ok=True);fs.put_file(str(path),remote_join(output_remote,path.name))
    if code: raise RuntimeError(f"molab training failed with code {code}; see {output/'molab_training.log'}")
    status=json.loads((output/"train_status.json").read_text())
    print("[4/4] Probe finished and checkpoint synced to Drive",flush=True)
    print(json.dumps({"status":status,"remote_run":output_remote,"synced_checkpoints":sorted(synced)},indent=2),flush=True)


if __name__=="__main__": main()

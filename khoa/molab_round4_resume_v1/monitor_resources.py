"""Record container memory and upload diagnostics during an interactive probe."""
from contextlib import contextmanager
from pathlib import Path
import json
import threading
import time


def sample_memory():
    result={"time":time.time()}
    try:
        result["meminfo"]={line.split(":",1)[0]:line.split(":",1)[1].strip()
            for line in Path("/proc/meminfo").read_text().splitlines()
            if line.startswith(("MemTotal:","MemAvailable:","SwapFree:"))}
    except OSError:
        result["meminfo"]=None
    try:
        import psutil
        current=psutil.Process()
        processes=[current]+current.children(recursive=True)
        rss=0
        for process in processes:
            try: rss+=process.memory_info().rss
            except psutil.Error: pass
        result["process_tree_rss_bytes"]=rss
    except (ImportError,OSError):
        result["process_tree_rss_bytes"]=None
    for name in ("memory.current","memory.max","memory.peak","memory.events"):
        path=Path("/sys/fs/cgroup")/name
        try: result[name]=path.read_text().strip()
        except OSError: result[name]=None
    return result


@contextmanager
def resource_monitor(fs,remote_run):
    folder=Path("/tmp/zaic_molab_monitor");folder.mkdir(exist_ok=True)
    path=folder/"resources.jsonl"
    stop=threading.Event()

    def worker():
        # A separate Google API client avoids sharing httplib2 across threads.
        upload_fs=None
        last_upload=0
        with path.open("a",encoding="utf-8") as log:
            while True:
                log.write(json.dumps(sample_memory())+"\n");log.flush()
                now=time.monotonic()
                if now-last_upload>=30 or stop.is_set():
                    try:
                        if upload_fs is None:
                            upload_fs=type(fs)(root_file_id=fs.root_file_id,token="cache",
                                auth_kwargs=fs.auth_kwargs,skip_instance_cache=True,
                                use_listings_cache=False)
                        upload_fs.makedirs(remote_run,exist_ok=True)
                        files=[path,Path("/tmp/zaic_molab/install_train.log"),
                               Path("/tmp/zaic_molab/install_kernels.log")]
                        for item in files:
                            if item.is_file():
                                upload_fs.put_file(str(item),remote_run+"/"+item.name)
                    except Exception as exc:
                        with (folder/"sync_errors.log").open("a") as errors:
                            errors.write(f"{time.time()} {type(exc).__name__}: {exc}\n")
                    last_upload=now
                if stop.wait(5):
                    # One final sample/upload on the next iteration.
                    log.write(json.dumps(sample_memory())+"\n");log.flush()
                    try:
                        if upload_fs is not None:
                            upload_fs.put_file(str(path),remote_run+"/"+path.name)
                    except Exception:
                        pass
                    break

    thread=threading.Thread(target=worker,name="probe-resource-monitor",daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set();thread.join(timeout=20)

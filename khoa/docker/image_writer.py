"""Write a `docker load`-able image tarball without a Docker daemon.

    inspect  BASE.tar                      -> python version, site-packages dir, installed distributions
    write    BASE.tar --layer SRC_DIR:/dest ... --tag NAME:TAG  > image.tar   (stream; pipe to pigz)

BASE.tar comes from `crane pull --platform linux/amd64 <ref> BASE.tar` (docker-compatible tarball).
New layers are deterministic uncompressed tars (sorted paths, fixed mtime, uid/gid 0) generated twice:
once to compute the diff_id/size, once streamed into the output. The config keeps the base image and
sets ENTRYPOINT [], CMD ["bash", "/code/predict.sh"], WORKDIR /code and the offline environment.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import threading

MTIME = 1762992000          # 2025-11-13T00:00:00Z, fixed for reproducible layers
ENV = {'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'PIP_NO_CACHE_DIR': '1', 'NCCL_P2P_DISABLE': '1',
       'PYTHONPATH': '/code/src:/code/pylib'}


def base_parts(base):
    tf = tarfile.open(base, 'r:')
    manifest = json.load(tf.extractfile('manifest.json'))[0]
    config = json.load(tf.extractfile(manifest['Config']))
    return tf, manifest, config


def inspect(base):
    tf, manifest, config = base_parts(base)
    site, py, dists = None, None, {}
    pat = re.compile(r'^(.*/python(3\.\d+)/(?:site|dist)-packages)/vllm/__init__\.py$')
    dist = re.compile(r'/(?:site|dist)-packages/([^/]+)-([^/-]+)\.dist-info/METADATA$')
    for layer in manifest['Layers']:
        raw = tf.extractfile(layer)
        head = raw.read(2); raw.seek(0)
        stream = gzip.GzipFile(fileobj=raw) if head == b'\x1f\x8b' else raw
        with tarfile.open(fileobj=stream, mode='r|') as lt:
            for m in lt:
                name = '/' + m.name.lstrip('./')
                hit = pat.match(name)
                if hit:
                    site, py = hit.group(1), hit.group(2)
                d = dist.search(name)
                if d:
                    dists[d.group(1).lower().replace('_', '-')] = d.group(2)
    report = {'python': py, 'site_packages': site, 'env': config.get('config', {}).get('Env'),
              'entrypoint': config.get('config', {}).get('Entrypoint'), 'distributions': dict(sorted(dists.items()))}
    print(json.dumps(report, indent=2))
    return report


class Sink(io.RawIOBase):
    def __init__(self):
        self.h, self.n = hashlib.sha256(), 0

    def writable(self):
        return True

    def write(self, b):
        self.h.update(b); self.n += len(b); return len(b)


def entries(src: Path, dest: str):
    """Deterministic (arcname, path or None) list: parent dirs of dest, then the tree."""
    dest = dest.strip('/')
    parts = dest.split('/')
    out = [('/'.join(parts[:i]), None) for i in range(1, len(parts))]
    if src.is_file():
        return out + [(dest, src)]
    out.append((dest, src))
    for root, dirs, files in os.walk(src):
        dirs.sort()
        rel = Path(root).relative_to(src)
        for name in sorted(dirs) + sorted(files):
            p = Path(root) / name
            out.append(((Path(dest) / rel / name).as_posix(), p))
    return out


def write_layer(fileobj, items):
    with tarfile.open(fileobj=fileobj, mode='w|', format=tarfile.PAX_FORMAT) as tar:
        for arcname, path in items:
            info = tarfile.TarInfo(arcname)
            info.mtime, info.uid, info.gid, info.uname, info.gname = MTIME, 0, 0, 'root', 'root'
            if path is None or path.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            else:
                st = path.stat()
                executable = st.st_mode & stat.S_IXUSR or arcname.endswith('.sh')
                info.size, info.mode = st.st_size, 0o755 if executable else 0o644
                with open(path, 'rb') as fh:
                    tar.addfile(info, fh)


def write(base, layers, tag, out):
    tf, manifest, config = base_parts(base)
    specs = []
    for spec in layers:
        src, dest = spec.split(':', 1)
        items = entries(Path(src), dest)
        sink = Sink(); write_layer(sink, items)
        specs.append((dest, items, sink.h.hexdigest(), sink.n))
        print(f'layer {dest}: {sink.n/2**30:.2f} GiB sha256:{sink.h.hexdigest()[:16]}', file=sys.stderr, flush=True)
    cfg = json.loads(json.dumps(config))
    cfg['rootfs']['diff_ids'] = list(cfg['rootfs']['diff_ids']) + ['sha256:' + d for _, _, d, _ in specs]
    cfg.setdefault('history', []).extend({'created': '2026-11-13T00:00:00Z', 'created_by': f'COPY {dest}'}
                                         for dest, _, _, _ in specs)
    c = cfg.setdefault('config', {})
    env = [e for e in (c.get('Env') or []) if e.split('=', 1)[0] not in ENV]
    c['Env'] = env + [f'{k}={v}' for k, v in ENV.items()]
    c['Entrypoint'] = None
    c['Cmd'] = ['bash', '/code/predict.sh']
    c['WorkingDir'] = '/code'
    cfg_bytes = json.dumps(cfg, separators=(',', ':')).encode()
    cfg_name = hashlib.sha256(cfg_bytes).hexdigest() + '.json'
    layer_names = list(manifest['Layers']) + [d + '.tar' for _, _, d, _ in specs]
    new_manifest = json.dumps([{'Config': cfg_name, 'RepoTags': [tag], 'Layers': layer_names}]).encode()
    total = Sink()

    class Tee(io.RawIOBase):
        def writable(self):
            return True

        def write(self, b):
            total.write(b); return out.write(b)

    with tarfile.open(fileobj=Tee(), mode='w|', format=tarfile.GNU_FORMAT) as outer:
        def add_bytes(name, data):
            info = tarfile.TarInfo(name); info.size, info.mtime, info.mode = len(data), MTIME, 0o644
            outer.addfile(info, io.BytesIO(data))
        add_bytes(cfg_name, cfg_bytes)
        for name in manifest['Layers']:
            member = tf.getmember(name)
            info = tarfile.TarInfo(name); info.size, info.mtime, info.mode = member.size, MTIME, 0o644
            outer.addfile(info, tf.extractfile(member))
            print(f'base layer {name} {member.size/2**30:.2f} GiB', file=sys.stderr, flush=True)
        for dest, items, digest, size in specs:
            r, w = os.pipe()
            def produce(fd=w, it=items):
                with os.fdopen(fd, 'wb', buffering=1 << 20) as fh:
                    write_layer(fh, it)
            t = threading.Thread(target=produce, daemon=True); t.start()
            info = tarfile.TarInfo(digest + '.tar'); info.size, info.mtime, info.mode = size, MTIME, 0o644
            with os.fdopen(r, 'rb', buffering=1 << 20) as fh:
                outer.addfile(info, fh)
            t.join()
            print(f'wrote layer {dest}', file=sys.stderr, flush=True)
        add_bytes('manifest.json', new_manifest)
    out.flush()
    print(json.dumps({'tag': tag, 'uncompressed_tar_bytes': total.n, 'config': cfg_name,
                      'new_layers': [{'dest': d, 'bytes': s, 'diff_id': 'sha256:' + h} for d, _, h, s in specs]}),
          file=sys.stderr, flush=True)


def main():
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest='cmd', required=True)
    i = sub.add_parser('inspect'); i.add_argument('base'); i.add_argument('--out')
    w = sub.add_parser('write'); w.add_argument('base'); w.add_argument('--layer', action='append', required=True)
    w.add_argument('--tag', required=True)
    a = p.parse_args()
    if a.cmd == 'inspect':
        report = inspect(a.base)
        if a.out:
            Path(a.out).write_text(json.dumps(report, indent=2), encoding='utf-8')
    else:
        write(a.base, a.layer, a.tag, sys.stdout.buffer)


if __name__ == '__main__':
    main()

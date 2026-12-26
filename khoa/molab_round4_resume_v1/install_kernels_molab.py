"""Install the pinned Qwen3.5 training kernels on molab WITHOUT compiling anything.

Building causal-conv1d from source (torch 2.11 / CUDA 13 has no prebuilt wheel) terminated the
molab sandbox repeatedly. The venv therefore pins torch 2.10.0, for which the upstream
causal-conv1d v1.7.0 GitHub release ships official prebuilt wheels (cu12 and cu13, cp312/cp313,
C++11 ABI). The wheel is selected from the installed torch/CUDA/Python/ABI, its SHA-256 is checked
against the release asset digest, and a real CUDA forward/backward is run before training.
"""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

RELEASE_API = "https://api.github.com/repos/Dao-AILab/causal-conv1d/releases/tags/v1.7.0"
TORCH_SERIES = "2.10"

if sys.prefix == sys.base_prefix:
    raise RuntimeError("Run inside the private molab venv")
import torch

torch_version = torch.__version__.split("+")[0]
if ".".join(torch_version.split(".")[:2]) != TORCH_SERIES:
    raise RuntimeError(f"venv must use torch {TORCH_SERIES}.x (prebuilt causal-conv1d); found {torch.__version__}")
if not torch.cuda.is_available():
    raise RuntimeError("CUDA is not available in the training venv")
major, minor = torch.cuda.get_device_capability(0)
pinned = {name: importlib.metadata.version(name) for name in ("torch", "triton", "transformers", "peft")}
constraint = Path(sys.prefix) / "kernel_stack_constraints.txt"
constraint.write_text("".join(f"{name}=={version}\n" for name, version in pinned.items()), encoding="utf-8")
env = os.environ.copy()
env.update(PIP_PROGRESS_BAR="off", PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))


def pip(*args):
    subprocess.run([sys.executable, "-m", "pip", *args, "-c", str(constraint)], check=True, env=env)


def fetch(url, accept="application/vnd.github+json"):
    request = urllib.request.Request(url, headers={"User-Agent": "zaic-molab-installer", "Accept": accept})
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


try:
    installed = importlib.metadata.version("causal-conv1d")
except importlib.metadata.PackageNotFoundError:
    installed = None
if installed is None or not installed.startswith("1.7.0"):
    cuda_major = torch.version.cuda.split(".")[0]
    python_tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    abi = "TRUE" if torch._C._GLIBCXX_USE_CXX11_ABI else "FALSE"
    wheel = (f"causal_conv1d-1.7.0+cu{cuda_major}torch{TORCH_SERIES}cxx11abi{abi}-"
             f"{python_tag}-{python_tag}-linux_x86_64.whl")
    release = json.loads(fetch(RELEASE_API).decode("utf-8"))
    asset = next((a for a in release["assets"] if a["name"] == wheel), None)
    if asset is None:
        raise RuntimeError(f"No prebuilt causal-conv1d wheel {wheel}; available: "
                           f"{sorted(a['name'] for a in release['assets'] if python_tag in a['name'])}")
    print(f"Downloading prebuilt {wheel} ({asset['size'] / 1048576:.1f} MiB)", flush=True)
    payload = fetch(asset["browser_download_url"], accept="*/*")
    actual = hashlib.sha256(payload).hexdigest()
    expected = (asset.get("digest") or "").removeprefix("sha256:")
    if expected and actual != expected:
        raise RuntimeError(f"causal-conv1d wheel SHA256 mismatch: {actual} != {expected}")
    if len(payload) != asset["size"]:
        raise RuntimeError("causal-conv1d wheel size mismatch")
    print(f"causal-conv1d wheel sha256 {actual} ({'verified against release digest' if expected else 'release has no digest; size verified'})",
          flush=True)
    with tempfile.TemporaryDirectory(prefix="molab_causal_wheel_") as temp:
        path = Path(temp) / wheel
        path.write_bytes(payload)
        pip("install", "--no-deps", str(path))
# Install the remaining pinned kernels explicitly; causal-conv1d is never re-resolved (no sdist build).
wanted = [line.strip() for line in Path(__file__).with_name("requirements-train-kernels.txt").read_text().splitlines()
          if line.strip() and not line.startswith("#") and not line.startswith("causal-conv1d")]
causal_before = importlib.metadata.version("causal-conv1d")
pip("install", *wanted)
if importlib.metadata.version("causal-conv1d") != causal_before:
    raise RuntimeError("causal-conv1d was replaced while installing FLA")
actual_stack = {name: importlib.metadata.version(name) for name in pinned}
if actual_stack != pinned:
    raise RuntimeError(f"Training stack changed: {pinned} -> {actual_stack}")
# Fail here (not after downloading 9B weights) if the wheel lacks kernels for this GPU.
check = subprocess.run([sys.executable, "-c", (
    "import torch;from causal_conv1d import causal_conv1d_fn as f;"
    "x=torch.randn(1,64,256,device='cuda',dtype=torch.bfloat16,requires_grad=True);"
    "w=torch.randn(64,4,device='cuda',dtype=torch.bfloat16,requires_grad=True);"
    "f(x,w,activation='silu').float().square().mean().backward();torch.cuda.synchronize();"
    "assert torch.isfinite(x.grad).all() and torch.isfinite(w.grad).all();print('causal_conv1d CUDA fwd/bwd ok')")],
    env=env, text=True, capture_output=True)
print(check.stdout + check.stderr, flush=True)
if check.returncode:
    raise RuntimeError(f"Prebuilt causal-conv1d does not run on sm_{major}{minor}")
print(json.dumps({"cuda_arch": f"{major}.{minor}", "torch_cuda": torch.version.cuda,
                  "causal_conv1d": importlib.metadata.version("causal-conv1d"),
                  "preserved_stack": actual_stack}, indent=2), flush=True)

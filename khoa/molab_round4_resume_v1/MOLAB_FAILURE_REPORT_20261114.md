# MoLab resume probe: unresolved sandbox termination

## Training state

- Source: `lora_v2_a100_20261114_071730_113063/checkpoint-0040`.
- Intended destination: `round4_molab_probe_20261114_0040_to_0050`.
- Dataset/parent/source checkpoint presence verified through Google Drive.
- No successful optimizer step or checkpoint-0050 has been confirmed.
- Do not describe this probe as successful or resume from a nonexistent 0050.

## Fixed issues

1. Headless OAuth instead of an in-container browser.
2. Duplicate ZAIC folder/shortcut: selected shortcut target by folder ID.
3. Persistent OAuth cache in private `.env`.
4. Missing CCCL/CUB headers and ninja PATH.
5. Mixed CUDA compiler 13.3 and runtime 13.0: private matching CUDA 13.0 toolkit.
6. Upstream causal-conv1d setup hardcodes many GPU architectures: verified
   1.7.0 sdist patched for sm_120 only, MAX_JOBS=1, NVCC threads=1.
7. Long native notebook UI execution; progress read through file API rather
   than concurrent scratchpad requests.

## Latest actual observation

The last session again returned HTTP 410 `sandbox terminated` during the
single-architecture build. Before termination, a C++ object (16,788,120 bytes)
and the CUDA backward dependency file existed. No final compiler traceback
was obtained. This does NOT establish OOM, GPU failure, or a policy violation.

The notebook monitor attempts to upload these diagnostics every 30 seconds:

`ZAIC/khoa/results/round4_molab_probe_20261114_0040_to_0050/`

- `install_train.log`
- `install_kernels.log`
- `resources.jsonl`

No sync error file was observed, but final remote file completeness must be
checked after reconnect. The running monitor's cgroup memory fields were null:
MoLab did not expose those files. The local monitor source now additionally
samples /proc/meminfo and process-tree RSS; that fallback was added AFTER the
running session imported the older monitor, and was not verified in that run.
Do not claim these logs prove OOM or represent the provider's true memory cap.

## Next diagnostic decision

Do not repeatedly reconnect and retry the identical native build. Ask MoLab
support for termination events using the notebook ID, timestamp and saved
build log, or obtain a matching prebuilt causal-conv1d wheel (Python 3.13,
PyTorch 2.11, CUDA 13, C++ ABI true, sm_120). A wheel must be built/verified
against the target ABI; an A100/Colab wheel is not automatically compatible.
The build configuration patch has syntax/upstream-source checks; a successful
GPU kernel forward/backward test and portable resume remain unverified.

## Resolution chosen (v10)

Native build removed. The venv pins torch 2.10.0 and installs the official prebuilt
causal-conv1d 1.7.0 wheel (cu12, torch 2.10, cp313, C++11 ABI) with SHA-256 checked against the
GitHub release digest, followed by an immediate CUDA forward/backward smoke test. Not yet run on
molab at the time of writing.

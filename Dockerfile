# ZAIC 2026 DataMate inference image: /data (read-only) -> /result/submission.jsonl + /result/logs/
#
# Before building, put the two merged checkpoints in models/ (README.md, section 4):
#   models/qwen35_9b_datamate/          Qwen3.5-9B + LoRA c0414, merged BF16
#   models/qwen35_4b_verifier_merged/   Qwen3.5-4B + verifier LoRA, merged BF16
#
# The archive submitted to the organisers was written without a Docker daemon by khoa/docker/image_writer.py
# from the same base image, sources and entry point (khoa/colab_build_docker.ipynb).
FROM vllm/vllm-openai:v0.33.0
ENTRYPOINT []
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PIP_NO_CACHE_DIR=1 NCCL_P2P_DISABLE=1 \
    PYTHONPATH=/code/src:/code/pylib
WORKDIR /code

COPY requirements.txt /code/requirements.txt
COPY scripts/install_missing.py /tmp/install_missing.py
RUN python3 /tmp/install_missing.py /code/requirements.txt --target /code/pylib && rm /tmp/install_missing.py

COPY models/qwen35_9b_datamate/ /code/models/qwen35_9b_datamate/
COPY models/qwen35_4b_verifier_merged/ /code/models/qwen35_4b_verifier_merged/

# Same file list as INFERENCE / INFERENCE_TOOLS in khoa/tools/build_docker_bundle.py
COPY khoa/run.py khoa/start_servers.py khoa/stop_servers.py khoa/warmup_servers.py khoa/monitor_vram.py \
     khoa/runtime_profiles.py khoa/colab_public_workflow.py khoa/colab_lora_eval_workflow.py \
     khoa/colab_pilot_workflow.py khoa/setup_colab.py khoa/precache.py khoa/prepare_submission.py \
     khoa/evaluate.py khoa/export_debug.py khoa/selector4b.py khoa/docker/pipeline.py /code/src/
COPY khoa/datamate/ /code/src/datamate/
COPY khoa/tools/summarize_public_run.py khoa/tools/selector_public_items.py khoa/tools/build_selector_data.py \
     /code/src/tools/
COPY khoa/docker/README.md /code/README.md
COPY khoa/docker/predict.sh /code/predict.sh
RUN chmod +x /code/predict.sh

CMD ["bash", "/code/predict.sh"]

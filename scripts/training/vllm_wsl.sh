#!/bin/sh
# Run the reviewed Qwen base and one static adapter in the foreground on WSL2.
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
cd "$repo"
lab="$HOME/.local/share/SymonStudio/vllm-0.34.0"
venv="$lab/venv/bin"
base="$repo/models/incoming/qwen25-05b-7ae5576"
adapter="$repo/models/adapters/lora/symon-routing-20261203"
if [ "$(id -u)" = 0 ] || ! grep -qi microsoft-standard-WSL2 /proc/sys/kernel/osrelease; then
    echo 'Use an ordinary user in the dedicated WSL2 guest.' >&2
    exit 1
fi
compiler=/usr/bin
if [ -x "$lab/toolchain-bin/cc" ]; then
    compiler="$lab/toolchain-bin"
fi
listeners=$(ss -Hlnt '( sport = :8091 or sport = :18091 or sport = :18191 )')
if [ -n "$listeners" ]; then
    echo 'Another lab or Studio inference listener is active. Stop its owning session first.' >&2
    exit 1
fi
exec /usr/bin/env -i HOME="$HOME" USER="$(id -un)" LANG=C.UTF-8 \
    PATH="$compiler:$venv:/usr/lib/wsl/lib:/usr/bin:/bin" LD_LIBRARY_PATH=/usr/lib/wsl/lib \
    CC="$compiler/cc" CXX="$compiler/c++" PYTHONPATH="$repo" PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 DO_NOT_TRACK=1 VLLM_NO_USAGE_STATS=1 \
    VLLM_HOST_IP=127.0.0.1 GLOO_SOCKET_IFNAME=lo NCCL_SOCKET_IFNAME='=lo' NCCL_P2P_DISABLE=1 \
    CUDA_VISIBLE_DEVICES=0 OMP_NUM_THREADS=4 TOKENIZERS_PARALLELISM=false \
    "$venv/vllm" serve "$base" --served-model-name symon-qwen-lab --host 127.0.0.1 \
    --port 18191 --max-model-len 512 --max-num-seqs 1 --max-num-batched-tokens 512 \
    --gpu-memory-utilization .35 --dtype bfloat16 --distributed-executor-backend uni \
    --attention-backend TRITON_ATTN --enforce-eager --enable-lora --max-loras 1 --max-lora-rank 8 \
    --lora-modules "symon-lora-lab=$adapter" --worker-cls runtime.vllm_worker.SymonLabWorker

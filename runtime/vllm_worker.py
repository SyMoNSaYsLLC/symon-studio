"""Explicit vLLM 0.34.0 lab worker with private, in-process PyTorch allocator evidence."""
from importlib.metadata import version
from pathlib import Path

import torch
from vllm.v1.worker.gpu_worker import Worker

from runtime.gpu import GPU
from runtime.vllm_wsl_probe import ADAPTER_CONFIG_SHA, ADAPTER_SHA, BASE_SHA, WHEEL_VERSION, publish_worker
from scripts.training.base import DEFAULT_BASE, ROOT, verify_base
from scripts.training.export import verified_adapter


class SymonLabWorker(Worker):
    def load_model(self, *, load_dummy_weights=False):
        if (version("vllm") != WHEEL_VERSION or load_dummy_weights
                or Path(self.model_config.model) != DEFAULT_BASE or self.device.type != "cuda"):
            raise ValueError("Expected the pinned CUDA vLLM lab and real Qwen checkpoint.")
        verify_base(DEFAULT_BASE)
        identity = verified_adapter(ROOT / "models/adapters/lora/symon-routing-20261203")
        if (identity["adapter_sha256"] != ADAPTER_SHA or identity["adapter_config_sha256"] != ADAPTER_CONFIG_SHA):
            raise ValueError("Unexpected routing adapter version.")
        super().load_model()
        device = self.device
        if torch.cuda.get_device_name(device) != GPU or torch.cuda.memory_allocated(device) <= 0:
            raise ValueError("No attributable RTX allocation in the loaded model worker.")

        def memory():
            return {"device": torch.cuda.get_device_name(device), "allocated_bytes": torch.cuda.memory_allocated(device),
                    "runtime_version": WHEEL_VERSION, "model_sha256": BASE_SHA, "adapter_sha256": ADAPTER_SHA}

        publish_worker(memory)

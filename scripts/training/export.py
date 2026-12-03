"""Convert a qualified PEFT run and its exact Qwen base with the pinned llama.cpp tools."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.training.base import BASE_ID, CONVERTER, DEFAULT_BASE, REVISION, ROOT, sha256, verify_base


def verified_adapter(directory):
    report = json.loads((directory / "qualification.json").read_text(encoding="utf-8"))
    if (report["base"], report["revision"], report["qualified"]) != (BASE_ID, REVISION, True):
        raise ValueError("This adapter has not qualified on the pinned base.")
    for key, filename in [("adapter_sha256", "adapter_model.safetensors"), ("adapter_config_sha256", "adapter_config.json")]:
        if sha256(directory / filename) != report[key]:
            raise ValueError(f"Changed PEFT artifact: {filename}")
    return report


def export(base, adapter, source):
    verify_base(base)
    report = verified_adapter(adapter)
    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
    scripts = ["convert_hf_to_gguf.py", "convert_lora_to_gguf.py", "conversion", "gguf-py"]
    if git("rev-parse", "HEAD") != CONVERTER or git("status", "--porcelain", "--", *scripts):
        raise ValueError(f"Use the clean llama.cpp conversion sources at {CONVERTER}.")
    dest = adapter / "gguf"
    dest.mkdir(exist_ok=False)
    env = dict(os.environ, HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    env.pop("NO_LOCAL_GGUF", None)
    for script, args, output in [(scripts[0], [str(base)], "base-f16.gguf"),
                                 (scripts[1], ["--base", str(base), str(adapter)], "adapter-f16.gguf")]:
        subprocess.run([sys.executable, "-B", str(source / script), *args, "--outtype", "f16",
                        "--outfile", str(dest / output)], check=True, env=env)
    receipt = {"base": BASE_ID, "revision": REVISION, "source": CONVERTER, "format": "f16",
               "peft_sha256": report["adapter_sha256"],
               "base_gguf_sha256": sha256(dest / "base-f16.gguf"),
               "adapter_gguf_sha256": sha256(dest / "adapter-f16.gguf")}
    (dest / "conversion.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", type=Path, default=DEFAULT_BASE)
    cli.add_argument("--adapter", type=Path, required=True)
    cli.add_argument("--llama", type=Path, default=ROOT / "src/llama-cuda-qualification-04586184")
    args = cli.parse_args()
    try:
        export(args.base.resolve(), args.adapter.resolve(), args.llama.resolve())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        cli.exit(1, str(error) + "\n")

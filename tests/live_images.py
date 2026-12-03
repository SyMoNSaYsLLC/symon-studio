"""Render two disposable fixtures through the real loopback Studio image API."""
import argparse
import base64
from io import BytesIO
import hashlib
import json
from pathlib import Path
import subprocess
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image, ImageChops, ImageDraw


ORIGIN = "http://127.0.0.1:8765"
OPENER = build_opener(ProxyHandler({}))


def request(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    req = Request(ORIGIN + path, data=body, headers={"Content-Type": "application/json", "Origin": ORIGIN})
    with OPENER.open(req, timeout=300) as response:
        return response.read()


def gpu():
    fields = "name,driver_version,memory.total,memory.used,memory.free,utilization.gpu"
    result = subprocess.check_output(["nvidia-smi", "-i", "0", f"--query-gpu={fields}",
                                     "--format=csv,noheader,nounits"], text=True, timeout=5)
    name, driver, total, used, free, utilization = (field.strip() for field in result.strip().split(","))
    return {"name": name, "driver": driver, "total_mib": int(total), "used_mib": int(used),
            "free_mib": int(free), "utilization_percent": int(utilization)}


def render(payload, directory):
    initial = gpu()
    assert initial["free_mib"] >= 10_000, f"Too little free VRAM for acceptance: {initial!r}"
    samples = [initial]
    finished = Event()

    def observe():
        while not finished.wait(0.2):
            samples.append(gpu())

    sampler = Thread(target=observe, daemon=True)
    start = time.monotonic()
    sampler.start()
    try:
        result = json.loads(request("/api/images", payload))
    finally:
        finished.set()
        sampler.join()
    elapsed = round(time.monotonic() - start, 3)
    peak = max(samples, key=lambda sample: sample["used_mib"])
    assert "RTX 5070 Ti" in result["device"] and result["backend"].endswith("/ CUDA"), result
    assert peak["used_mib"] > initial["used_mib"] + 1000, samples
    data = request(result["url"])
    with Image.open(BytesIO(data)) as image:
        image.load()
        assert image.format == "PNG" and image.size == (512, 512)
        assert any(low < high for low, high in image.convert("RGB").getextrema()), "Blank output"
        if "image" in payload:
            with Image.open(BytesIO(base64.b64decode(payload["image"]))) as original:
                assert ImageChops.difference(image.convert("RGB"), original.convert("RGB")).getbbox(), "Unchanged output"
    path = directory / (payload["mode"] + ".png")
    path.write_bytes(data)
    return result | {"file": str(path), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                     "elapsed_seconds": elapsed, "gpu_before": initial, "gpu_peak": peak,
                     "max_gpu_utilization_percent": max(s["utilization_percent"] for s in samples),
                     "source_strength": payload.get("strength")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True, help="Local ignored output directory")
    parser.add_argument("--chain", action="store_true",
                        help="Use the first generated PNG as the source of the second at strength 0.5.")
    args = parser.parse_args()
    directory = args.evidence.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    status = json.loads(request("/api/images/status"))
    assert status["ready"], status
    try:
        request("/api/images", {"mode": "image-to-image", "prompt": "Invalid fixture", "image": "YmFk"})
    except HTTPError as error:
        assert error.code == 422, (error.code, error.read())
        error.close()
    else:
        raise AssertionError("A corrupt source image was accepted")

    source = directory / "input-fixture.png"
    if not args.chain:
        fixture = Image.new("RGB", (512, 512), (20, 100, 107))
        draw = ImageDraw.Draw(fixture)
        draw.ellipse((94, 94, 417, 417), fill=(228, 176, 48))
        fixture.save(source)
    mode_args = [
        {"mode": "text-to-image", "prompt": "A white ceramic cup on a warm terracotta plinth, soft studio shadow", "seed": 16384},
        {"mode": "image-to-image", "prompt": "A gold sun rising above a calm teal sea, simple geometric poster", "seed": 16385,
         "strength": 0.5 if args.chain else 0.65},
    ]
    if args.chain:
        source = directory / "text-to-image.png"
    report = {"invalid_image_status": 422, "fixture": str(source), "runs": []}
    for payload in mode_args:
        if payload["mode"] == "image-to-image":
            payload["image"] = base64.b64encode(source.read_bytes()).decode("ascii")
        result = render(payload | {"size": 512}, directory)
        report["runs"].append(result)
        (directory / "receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()

"""Exercise the active local vision profile using generated color controls."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import time

import httpx
from PIL import Image

from runtime.config import ROOT
from tests.live_targets import TARGETS, hybrid_evidence


def color_fixture(color):
    buffer = BytesIO()
    Image.new("RGB", (216, 216), color).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


VISION_PROMPT = "What is the main color of this image? Answer with the color name."
COLORS = ("blue", "red", "green")


def run(http, backend="native"):
    health = http.get("/health").raise_for_status().json()
    if backend == "wsl":
        hybrid_evidence(health, "symon-vision-1.0")
    assert health["model"] == "symon-vision-1.0" and health["accepts_image"]
    assert health["gpu"]["projector_device"] == "CUDA0"
    prompt = VISION_PROMPT
    cases = []
    for color in COLORS:
        image = color_fixture(color)
        start = time.perf_counter()
        first = done = None
        text = []
        with http.stream("POST", "/api/chat", json={"model": health["model"], "prompt": prompt, "image": image}) as res:
            res.raise_for_status()
            for line in res.iter_lines():
                event = json.loads(line)
                if event["kind"] == "error":
                    raise RuntimeError(event["text"])
                if event["kind"] == "text":
                    if first is None:
                        first = time.perf_counter()
                    text.append(event["text"])
                if event["kind"] == "done":
                    done = event
        elapsed = time.perf_counter() - start
        assert first is not None and done and done["model"] == health["model"]
        answer = "".join(text)
        transcript = http.get("/api/chats/" + done["chat"]).raise_for_status().json()
        assert transcript[-1]["answer"] == answer and image not in json.dumps(transcript)
        cases.append({"expected": color, "answer": answer, "correct": bool(re.search(r"\b" + color + r"\b", answer, re.I)),
                      "chunks": len(text), "first_text_ms": round((first - start) * 1000, 1),
                      "elapsed_s": round(elapsed, 3)})
    return {"model": health["model"], "gpu": health["gpu"], "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=TARGETS, default="native")
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    path = args.evidence.resolve()
    if path.exists() or not path.is_relative_to(ROOT / "reports"):
        parser.error("Choose a fresh receipt file under reports/.")
    with httpx.Client(base_url=TARGETS[args.backend][0], trust_env=False, timeout=120) as http:
        receipt = run(http, args.backend)
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, indent=2)
    print(json.dumps(receipt, indent=2))
    if not all(case["correct"] for case in receipt["cases"]):
        raise SystemExit("At least one visual control was answered incorrectly.")


if __name__ == "__main__":
    main()

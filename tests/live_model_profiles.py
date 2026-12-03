"""Check an already running Studio profile through its real loopback API and stream."""
import argparse
import json
from pathlib import Path
import re
import time

import httpx

from tests.live_targets import TARGETS, hybrid_evidence


def turn(http, profile, prompt):
    start = time.monotonic()
    pieces, events = [], []
    first_ms = None
    with http.stream("POST", "/api/chat", json={"model": profile, "prompt": prompt}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            event = json.loads(line)
            if event["kind"] == "text" and event["text"]:
                if first_ms is None:
                    first_ms = round((time.monotonic() - start) * 1000, 1)
                pieces.append(event["text"])
            else:
                events.append(event)
    if not events or events[-1].get("kind") != "done" or events[-1].get("model") != profile:
        raise RuntimeError(f"Studio did not finish this turn as {profile}: {events[-1:]}")
    if not pieces:
        raise RuntimeError("Studio returned no streamed text.")
    return {"text": "".join(pieces), "chunks": len(pieces), "first_text_ms": first_ms,
            "elapsed_s": round(time.monotonic() - start, 3), "events": events}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=TARGETS, default="native")
    parser.add_argument("--expect", required=True, help="Expected loaded chat alias.")
    parser.add_argument("--evidence", type=Path, required=True, help="New receipt file under reports/.")
    parser.add_argument("--check-cuda-tool", action="store_true",
                        help="Requires the real, already discovered and enabled CUDA qualification tool.")
    parser.add_argument("--check-source-tool", action="store_true",
                        help="Requires Symon runtime sources with read_approved_file enabled.")
    args = parser.parse_args()
    output = args.evidence.resolve()
    reports = Path(__file__).resolve().parents[1] / "reports"
    if not output.is_relative_to(reports) or output.exists():
        parser.error("Choose a new receipt file under the ignored reports directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=TARGETS[args.backend][0], trust_env=False, timeout=120) as http:
        health = http.get("/health").raise_for_status().json()
        if args.backend == "wsl":
            hybrid_evidence(health, args.expect)
        models = http.get("/v1/models").raise_for_status().json()["data"]
        catalog = http.get("/api/profiles").raise_for_status().json()
        if health["model"] != args.expect or catalog["active"] != args.expect or [m["id"] for m in models] != [args.expect]:
            raise RuntimeError("The active profile, model listing and expected alias must agree.")
        receipt = {"model": args.expect, "gpu": health["gpu"], "arithmetic": turn(http, args.expect,
                   "What is 7 times 8? Answer in one short sentence.")}
        output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        arithmetic = receipt["arithmetic"]
        if not re.search(r"\b(?:56|fifty[- ]six)\b", arithmetic["text"], re.I) or arithmetic["chunks"] < 2:
            raise RuntimeError("Expected the correct numeric result in a multi-chunk reply.")
        if args.check_cuda_tool:
            name = "get_cuda_qualification_report"
            tool = turn(http, args.expect, "Call the enabled CUDA qualification report tool once to inspect "
                        "the recorded checks on this machine. After the tool returns, state the recorded GPU "
                        "model in one short sentence.")
            receipt["cuda_tool"] = tool
            output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
            calls = [(e["name"], e["status"]) for e in tool["events"] if e["kind"] == "tool"]
            if calls != [(name, "Calling"), (name, "Completed")] or "5070" not in tool["text"]:
                raise RuntimeError("The turn did not complete the read-only tool and report the recorded GPU.")
        if args.check_source_tool:
            name = "read_approved_file"
            source = turn(http, args.expect, "Use the enabled read_approved_file tool to read SOURCE-REVIEW.md "
                          "from line 14 for 11 lines. From the Runtime row, give the historic Linux archive's "
                          "release identifier beginning with llm-engine-.")
            receipt["source_tool"] = source
            output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
            events = [e for e in source["events"] if e["kind"] == "tool"]
            if (not any(e["name"] == name and e["status"] == "Completed" for e in events)
                    or any(e["status"] == "Failed" for e in events)
                    or "llm-engine-619b918f" not in source["text"]):
                raise RuntimeError("Expected a completed source read and the release identifier from the file.")
        print(f"PASS {args.expect}: {arithmetic['chunks']} text chunks; receipt {output}")


if __name__ == "__main__":
    main()

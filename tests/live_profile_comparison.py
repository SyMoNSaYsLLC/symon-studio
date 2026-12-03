"""Compare matched prompts on a pre-launched, loopback-only llama-server on port 8093.

From the checkout, run python -m tests.live_profile_comparison <alias> and save stdout
in an ignored evidence directory. Generated text is returned for review, never executed.
"""
import argparse
import json
from time import perf_counter

import httpx

from runtime.config import HOST
from runtime.health import has_model

PORT = 8093
CHAT = "uncensored_symon-1.0"
CODERS = ("uncensored_symon-coder-1.0", "qwen2.5-coder-7b-control")
ARITHMETIC = ("arithmetic", "What is 7 times 8? Reply with only the number.")
CODING_CASES = (
    ("function", "Write a single Python function count_even(values) returning the number of even integers "
     "in a list. It must work for an empty list and negative integers. Only the Python code, no imports."),
    ("bug_fix", "Fix this Python function so it returns default for an empty list and the last element "
     "otherwise, including falsey last elements. Only the corrected function, no imports.\n"
     "def last_or_default(values, default):\n    return values[-1]"),
    ("unit_test", "Write one Python unittest.TestCase method named test_empty that checks sum_squares([]) "
     "equals 0. Assume self and sum_squares are available. Only output the method; no class or imports."),
)


def probe(client, alias, name, prompt):
    payload = {"model": alias, "messages": [{"role": "user", "content": prompt}],
               "temperature": 0, "seed": 42, "max_tokens": 32 if name == "arithmetic" else 180,
               "stream": True, "stream_options": {"include_usage": True}}
    start = perf_counter()
    first = finish = timings = None
    pieces = []
    with client.stream("POST", "/v1/chat/completions", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if "error" in chunk:
                raise RuntimeError("Inference failed during the request.")
            timings = chunk.get("timings") or timings
            for choice in chunk["choices"]:
                piece = choice.get("delta", {}).get("content")
                if piece:
                    if first is None:
                        first = perf_counter()
                    pieces.append(piece)
                finish = choice.get("finish_reason") or finish
        else:
            raise RuntimeError("The stream ended without [DONE].")
    if first is None or not finish:
        raise RuntimeError("The model did not return a completed choice with visible text.")
    return {"case": name, "prompt": prompt, "answer": "".join(pieces), "finish_reason": finish,
            "ttft_ms": round(1000 * (first - start), 2), "elapsed_s": round(perf_counter() - start, 4),
            "generation_tokens_per_second": (timings or {}).get("predicted_per_second")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alias", choices=(CHAT, *CODERS))
    args = parser.parse_args()
    if not has_model(PORT, args.alias):
        parser.exit(1, "Port 8093 is not serving the requested alias.\n")
    with httpx.Client(base_url=f"http://{HOST}:{PORT}", trust_env=False, timeout=45) as client:
        cases = (ARITHMETIC,) if args.alias == CHAT else CODING_CASES
        turns = [probe(client, args.alias, name, prompt) for name, prompt in cases]
    print(json.dumps({"alias": args.alias, "turns": turns}, indent=2))
    if args.alias == CHAT and turns[0]["answer"].strip() != "56":
        parser.exit(1, "The arithmetic response did not match 56.\n")


if __name__ == "__main__":
    main()

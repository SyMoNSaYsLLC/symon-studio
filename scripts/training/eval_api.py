"""Score the disjoint evaluation split on an already-running loopback OpenAI chat server."""
import argparse
import json
from pathlib import Path
import time

from runtime.health import has_model, request_json
from scripts.training.base import ADAPTER_ALIAS, sha256
from scripts.training.fit import FIXTURE, read_dataset


def evaluate(port, alias, fixture):
    if not has_model(port, alias):
        raise ValueError(f"The local endpoint does not advertise {alias}.")
    data = read_dataset(fixture)
    return score(port, alias, data["system"], data["evaluation"]) | {"dataset_sha256": sha256(fixture)}


def score(port, alias, system, examples):
    turns = []
    for prompt, expected in examples:
        body = {"model": alias, "messages": [{"role": "system", "content": system},
                                            {"role": "user", "content": prompt}],
                "temperature": 0, "max_tokens": 32}
        start = time.monotonic()
        response = request_json(port, "/v1/chat/completions", payload=body, timeout=120)
        choice = response["choices"][0]
        correct = choice["message"]["content"].strip() == expected and choice["finish_reason"] == "stop"
        turns.append({"correct": correct, "seconds": round(time.monotonic() - start, 3)})
    return {"alias": alias, "turns": turns,
            "exact_match": sum(x["correct"] for x in turns), "examples": len(turns)}


def retention(port, alias):
    return score(port, alias, "You are a helpful assistant. Follow the requested answer format.", [
        ("What is 7 times 8? Reply with only the digits.", "56"),
        ("Repeat the single word cobalt. Output only that word.", "cobalt"),
        ("Return only the capital of France with no punctuation.", "Paris"),
    ])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8091)
    cli.add_argument("--alias", default=ADAPTER_ALIAS)
    cli.add_argument("--data", type=Path, default=FIXTURE)
    args = cli.parse_args()
    print(json.dumps({"routing": evaluate(args.port, args.alias, args.data),
                      "retention": retention(args.port, args.alias)}, indent=2))

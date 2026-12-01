"""Exercise the two real Windows outputs and restore before exiting. No Compose substitution."""
import json
import time

from runtime import display, host
from runtime.health import request_json
from runtime.config import MODEL_PORT, ALIAS


def main():
    with host.lock():
        if display.SAVE.exists() or host.state().get("phase") in {"starting","server","stopping"}:
            raise RuntimeError("Finish the existing Studio mode transition first.")
        initial_state = host.state()
        original = display.query()
        before = display.screens(original)
        display.expected_pair(before)
        print("Original:", json.dumps(before), flush=True)
        for i in range(2):
            single = display.subset(original, "AMD")
            display.configure(single)
            display.save(original)
            data = {"amd_path":display.screens(single)[0]["path"]}
            try:
                host.arm_guard(data)
                display.apply_and_verify(single)
                print("AMD primary:", json.dumps(display.screens(display.query())), flush=True)
                print("Usage:", json.dumps(host.memory()), flush=True)
                result = request_json(MODEL_PORT, "/v1/chat/completions", timeout=60, payload={
                    "model":ALIAS,"messages":[{"role":"user","content":"Reply with only 42."}],
                    "temperature":0,"max_tokens":192})
                assert "42" in result["choices"][0]["message"]["content"]
                print("Physical display cycle",i + 1,"RTX completion passed", flush=True)
            finally:
                display.atomic_json(host.MODE, data | {"phase":"restoring"})
                display.restore()
            assert display.matches(display.screens(display.query()), before)
            print("Original primary, positions, refresh, rotation and scaling restored.", flush=True)
        if initial_state:
            display.atomic_json(host.MODE, initial_state)
        else:
            host.MODE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

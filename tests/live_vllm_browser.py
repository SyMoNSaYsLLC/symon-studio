"""Send a real base-model turn through Windows Studio to the attested WSL2 vLLM lab."""
import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from runtime.config import HOME, HOST, ROOT
from runtime.hybrid_studio import run_path
from runtime.vllm_studio import UI_PORT, WslVllm
from tests.live_hybrid_browser import exercise


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run-dir", type=Path, required=True)
    cli.add_argument("--distro", required=True)
    cli.add_argument("--evidence", type=Path, required=True)
    args = cli.parse_args()
    directory = run_path(args.run_dir, HOME / "vllm-runs")
    database = directory / "studio.sqlite3"
    evidence = args.evidence.resolve()
    if (not database.is_file() or database != database.resolve() or evidence.exists()
            or evidence.suffix != ".json" or not evidence.is_relative_to(ROOT / "reports")):
        cli.error("Choose the running disposable Studio store and a fresh JSON receipt under reports.")
    origin = f"http://{HOST}:{UI_PORT}"
    alias = "symon-qwen-lab"
    process = WslVllm(args.distro)
    proof = process.check()
    with httpx.Client(base_url=origin, timeout=30, trust_env=False) as client:
        health = client.get("/health").raise_for_status().json()
        shown = health["gpu"]
        if (health["model"] != alias or health["tool_policy"] != "off"
                or any(shown[key] != value for key, value in proof.items() if key != "allocated_mib")
                or shown["allocated_mib"] <= 0):
            raise ValueError("The Windows UI does not match the pinned Linux worker and base-model profile.")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver, TemporaryDirectory() as temp:
        browser = driver.chromium.launch(channel="msedge", headless=True)
        try:
            context = browser.new_context(service_workers="block")
            context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
            page = context.new_page()
            page.set_default_timeout(90000)
            cases = exercise(page, alias, Path(temp), database, origin=origin)
        finally:
            browser.close()
    final = process.check()
    receipt = {"completed_utc": datetime.now(UTC).isoformat(), "browser": "Microsoft Edge",
               "origin": origin, "alias": alias, "cases": cases, "linux_worker": final}
    with evidence.open("x", encoding="utf-8") as out:
        json.dump(receipt, out, indent=2)
    print(f"PASS: Windows Edge streamed, saved and reloaded a WSL2 vLLM GPU reply. {evidence}")


if __name__ == "__main__":
    main()

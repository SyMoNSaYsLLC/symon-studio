"""Explicit live acceptance. Runs Edge on Windows and creates real chats and connector settings."""
import argparse
import json
from pathlib import Path
import re

from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:8765"
KALSHI = "https://symoneural.com/mcp/kalshi"
LEARN = "https://learn.microsoft.com/api/mcp"


def submit(page, prompt, origin=URL):
    # Observe the response used by the page itself, including individual deltas.
    with page.expect_response(lambda r: r.url == origin + "/api/chat" and r.request.method == "POST") as pending:
        page.get_by_label("Message Symon").fill(prompt)
        page.get_by_role("button", name="Send message").click()
    response = pending.value
    assert response.ok, response.status
    events = [json.loads(line) for line in response.text().splitlines()]
    assert events[-1]["kind"] == "done", events[-1]
    pieces = [e["text"] for e in events if e["kind"] == "text"]
    assert len(pieces) > 1, "Expected multiple streamed text deltas"
    expect(page.locator("#chat-status")).to_have_text("Saved on this PC")
    print(f"{len(pieces)} text deltas received", flush=True)
    return events


def add(page, url):
    page.locator("#url").fill(url)
    page.get_by_role("button", name="Add connector").click()
    card = page.locator("article.surface").filter(has=page.get_by_role("heading", name=url, exact=True))
    expect(card).to_be_visible()
    status = card.locator(".catalog-status")
    expect(status).not_to_have_text("Discovering", timeout=70000)
    print(f"{url} — {status.inner_text()}", flush=True)
    if status.inner_text() == "Sign-in required":
        print("Complete the connector sign-in in this browser.", flush=True)
        expect(status).to_have_text("Connected", timeout=245000)
    return card, status.inner_text() == "Connected"


def run(args):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=not args.visible)
        if args.layout:
            if __package__:
                from .live_layout import run_layout
            else:
                from live_layout import run_layout
            try:
                run_layout(browser, f"http://127.0.0.1:{args.port}", args.layout_evidence, submit)
            finally:
                browser.close()
            return
        page = browser.new_page(viewport={"width":1280,"height":820})
        page.set_default_timeout(120000)
        page.goto(URL)
        expect(page.locator("#gpu")).to_contain_text("RTX 5070 Ti")
        if args.screenshot:
            page.screenshot(path=args.screenshot)
        print("GPU proof:", page.request.get(URL + "/health").json(), flush=True)
        first = "Write one sentence about why GPU memory matters for local inference."
        submit(page, first)
        page.reload()
        page.get_by_role("button", name=first, exact=True).first.click()
        expect(page.locator(".cu-turn").last.locator(".cu-msg")).not_to_be_empty()
        page.get_by_role("link", name="Connectors", exact=True).click()
        endpoint = LEARN if args.microsoft_learn else KALSHI
        card, online = add(page, endpoint)
        if not online:
            raise RuntimeError(f"Connector discovery failed for {endpoint}.")
        tool = "microsoft_docs_search" if args.microsoft_learn else args.kalshi_tool
        checkbox = card.get_by_role("checkbox", name=re.compile(r"^" + re.escape(tool) + r"\b"))
        checkbox.check()
        expect(checkbox).to_be_enabled()
        page.get_by_role("link", name="Chat", exact=True).click()
        page.get_by_role("button", name="New conversation").click()
        prompt = args.prompt or ("Use microsoft_docs_search to look up the PowerShell Get-Location cmdlet. "
                                 "In one sentence tell me what it returns.")
        events = submit(page, prompt)
        assert any(e["kind"] == "tool" and e["name"] == tool and e["status"] == "Completed" for e in events)
        expect(page.locator(".tool-event").last).to_contain_text("Completed")
        print("PASS: live tool round trip:", tool, flush=True)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visible", action="store_true")
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("--kalshi-tool", choices=["search_markets", "get_market", "get_balance", "get_positions", "get_fills"])
    targets.add_argument("--microsoft-learn", action="store_true", help="Run an independent Microsoft Learn check.")
    targets.add_argument("--layout", action="store_true", help="Verify a real chat and the responsive workspace in Edge.")
    parser.add_argument("--port", type=int, default=8765, help="Studio loopback port for --layout (default 8765).")
    parser.add_argument("--layout-evidence", type=Path, help="New directory for layout screenshots and a JSON receipt.")
    parser.add_argument("--prompt")
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or (not args.layout and (args.port != 8765 or args.layout_evidence)):
        parser.error("Choose a valid local port and use --port and --layout-evidence only with --layout.")
    if args.layout and (args.prompt or args.screenshot):
        parser.error("--layout supplies its own prompt and uses --layout-evidence for screenshots.")
    if args.kalshi_tool and not args.prompt:
        parser.error("--kalshi-tool requires --prompt")
    run(args)

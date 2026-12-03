"""Exercise a private hybrid Studio session in real Edge and verify saved model answers."""
import argparse
import base64
from contextlib import closing
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

import httpx

from runtime import hybrid_engine as engine
from runtime.config import ALIAS, HOME, ROOT
from runtime.hybrid_studio import ORIGIN, WslEngine, run_path
from tests.live_targets import hybrid_evidence
from tests.live_vision import COLORS, VISION_PROMPT, color_fixture
from tests.long_context_retrieval import CONTEXT, MARKER, ledger

ARITHMETIC = "What is 7 times 8? Answer in a short sentence with the numeric result."


def check_answer(answer, color):
    if color:
        seen = {c for c in COLORS if re.search(rf"\b{c}\b", answer, re.I)}
        if seen != {color}:
            raise ValueError("Vision did not identify the color of this control correctly.")
    elif re.findall(r"\b\d+\b", answer)[-1:] != ["56"]:
        raise ValueError("20B did not produce the expected arithmetic result.")


def long_context_receipt(prompt, answer, pieces, saved, rendered_prompt):
    if len(pieces) < 2 or answer.strip() != MARKER:
        raise ValueError("The long-context browser turn must stream the exact checkpoint in at least two chunks.")
    if len(saved) != 1 or saved[0]["prompt"] != prompt or saved[0]["answer"] != answer or rendered_prompt != prompt:
        raise ValueError("The full checkpoint prompt or streamed answer differed after browser reload.")
    encoded = prompt.encode("utf-8")
    return {"expected": MARKER, "prompt_bytes": len(encoded), "prompt_sha256": hashlib.sha256(encoded).hexdigest()}


def exercise(page, alias, directory, database, long_context=False, *, origin=ORIGIN, question=ARITHMETIC):
    from playwright.sync_api import expect
    from tests.live_browser import submit

    page.goto(origin)
    expect(page.locator("#active-model")).to_have_text(alias)
    expect(page.locator("#gpu")).to_contain_text("RTX 5070 Ti")
    vision = alias == engine.VISION
    cases = []
    for color in COLORS if vision else (None,):
        prompt = ledger() if long_context else VISION_PROMPT if vision else question
        page.locator("#new").click()
        if vision:
            # Same file name and same prompt for all controls. Only the pixels differ.
            image = color_fixture(color)
            source = directory / "control.png"
            source.write_bytes(base64.b64decode(image, validate=True))
            page.locator("#vision-file").set_input_files(source)
        events = submit(page, prompt, origin=origin, min_pieces=1 if vision else 2)
        done = events[-1]
        chat = done.get("chat", "")
        if (done.get("model") != alias or not re.fullmatch("[a-f0-9]{32}", chat)
                or any(e["kind"] in {"error", "tool"} for e in events)):
            raise ValueError("The browser turn did not complete as a local inference-only turn for this profile.")
        pieces = [e["text"] for e in events if e["kind"] == "text" and e.get("text")]
        answer = "".join(pieces)
        if not long_context:
            check_answer(answer, color)
        page.reload()
        title = " ".join(prompt[:72].split())
        button = page.locator("#history").get_by_role("button", name=title, exact=True).first
        with page.expect_response(lambda r: r.url == f"{origin}/api/chats/{chat}") as reloaded:
            button.click()
        saved = reloaded.value.json()
        if saved[-1]["answer"] != answer or (vision and image in json.dumps(saved)):
            raise ValueError("Reloaded transcript differed or included the uploaded image.")
        expect(page.locator("#chat-status")).to_have_text("Saved conversation")
        expect(page.locator(".cu-turn.bot .cu-msg").last).to_have_text(answer)
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
            if not conn.execute("SELECT 1 FROM chats WHERE id=?", (chat,)).fetchone():
                raise ValueError("The new chat is missing from the selected disposable session's database.")
        case = {"expected": color or "56"}
        if long_context:
            case = long_context_receipt(prompt, answer, pieces, saved, page.locator(".cu-turn.you .cu-msg").last.text_content())
        cases.append({**case, "correct": True, "text_chunks": len(pieces), "saved_and_reloaded": True})
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True, help="Absolute prepared private hybrid session directory.")
    parser.add_argument("--distro", required=True, help="Running WSL2 distro hosting this hybrid session.")
    parser.add_argument("--expect", choices=(ALIAS, engine.VISION), required=True)
    parser.add_argument("--upstream", action="store_true", help="Use only with a session launched for the upstream 20B GGUF.")
    parser.add_argument("--evidence", type=Path, required=True, help="New JSON file under the ignored reports directory.")
    parser.add_argument("--screenshot", type=Path, help="Save the verified reloaded Edge viewport as a new PNG under reports/.")
    parser.add_argument("--visible", action="store_true")
    parser.add_argument("--long-context", action="store_true", help="Submit the 120k-token ledger through Edge on the 131072-token 20B profile.")
    parser.add_argument("--layout", action="store_true", help="Check the responsive chat workspace and save desktop and mobile screenshots beside the receipt.")
    args = parser.parse_args()
    receipt = args.evidence.resolve()
    if receipt.exists() or receipt.suffix.lower() != ".json" or not receipt.is_relative_to(ROOT / "reports"):
        parser.error("Choose a new JSON receipt under reports/.")
    screenshot = args.screenshot.resolve() if args.screenshot else None
    if args.layout and (args.expect != ALIAS or args.long_context or screenshot):
        parser.error("--layout uses the short 20B chat and produces its own screenshots.")
    if screenshot and (screenshot.exists() or screenshot.suffix.lower() != ".png" or not screenshot.is_relative_to(ROOT / "reports")):
        parser.error("Choose a new PNG file under reports/.")
    if sys.platform != "win32":
        parser.error("This acceptance check runs on the Windows host.")
    path = run_path(args.run_dir)
    descriptor, database = path / "session.json", path / "studio.sqlite3"
    if any(p.resolve() != p or not p.is_file() for p in (descriptor, database)):
        parser.error("Start the private hybrid session first.")
    ordinary = HOME / "data/studio.sqlite3"
    if ordinary.exists() and database.samefile(ordinary):
        parser.error("The hybrid database refers to the ordinary Studio store.")
    session = engine.session_file(descriptor)
    if session["alias"] != args.expect or (args.upstream and args.expect != ALIAS):
        parser.error("Session descriptor and requested model differ.")
    attested = WslEngine(session, args.upstream).check(args.distro)
    if args.long_context and (args.expect != ALIAS or attested["context"] != CONTEXT or attested.get("slots") != 1):
        parser.error("--long-context requires the attested 131072-token 20B profile with one slot.")
    with httpx.Client(base_url=ORIGIN, timeout=10, trust_env=False) as http:
        shown = hybrid_evidence(http.get("/health").raise_for_status().json(), args.expect)
        if shown != attested or shown["run_id"] != session["run_id"]:
            raise ValueError("The browser origin and the independently authenticated Linux session differ.")
        if any(row["enabled"] for row in http.get("/api/connectors").raise_for_status().json()):
            raise ValueError("Use a disposable hybrid session with connector tools disabled for this test.")
        question = ARITHMETIC
        if args.layout:
            from tests.live_layout import check_workspace, layout_question
            titles = [row["title"] for row in http.get("/api/chats").raise_for_status().json()]
            question = layout_question(titles)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver, TemporaryDirectory() as temp:
        browser = driver.chromium.launch(channel="msedge", headless=not args.visible)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 820}, service_workers="block")
            context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(ORIGIN + "/") else r.abort())
            page = context.new_page()
            page.set_default_timeout(120000)
            cases = exercise(page, args.expect, Path(temp), database, args.long_context, question=question)
            if args.layout:
                layout = check_workspace(page, question, receipt.parent)
            if screenshot:
                rendered = page.screenshot(type="png")
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                with screenshot.open("xb") as image:
                    image.write(rendered)
        finally:
            browser.close()
    report = {"completed_utc": datetime.now(UTC).isoformat(), "browser": "Microsoft Edge", "origin": ORIGIN,
              "run_id": shown["run_id"],
              "model": args.expect, "backend": shown["backend"], "os": shown["os"], "layers": shown["layers"],
              "runtime_sha256": shown["runtime_sha256"], "model_sha256": shown["model_sha256"],
              "projector_sha256": shown.get("projector_sha256"), "context": shown["context"], "cases": cases}
    if screenshot:
        report["screenshot"] = {"path": str(screenshot.relative_to(ROOT)), "sha256": hashlib.sha256(rendered).hexdigest(),
                                "viewport": {"width": 1280, "height": 820}, "visible_browser": args.visible}
    if args.layout:
        report["layout"] = layout
    receipt.parent.mkdir(exist_ok=True, parents=True)
    with receipt.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(f"PASS {args.expect}: {len(cases)} saved and reloaded Edge turns. {receipt}")


if __name__ == "__main__":
    main()

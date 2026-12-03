"""Check Studio's responsive workspace in an explicitly started local Edge session."""
from datetime import UTC, datetime
import hashlib
import json
import re

from playwright.sync_api import expect


def layout_question(existing_titles):
    archived = 12
    while any(f"i wrote {archived + 56} notes" in title.lower() for title in existing_titles):
        archived += 1
    return (f"I wrote {archived + 56} notes and archived {archived} of them. How many remain? "
            "Answer in one short plain-text sentence using digits.")


def check_workspace(page, question, directory):
    """Exercise the installed UI after the real streamed chat has been reopened."""
    sidebar = page.locator("#studio-sidebar")
    toggle = page.locator("#sidebar-toggle")
    search = page.locator("#history-filter")
    title = " ".join(question[:72].split())
    selected = page.locator("#history").get_by_role("button", name=title, exact=True)
    screenshots = {}

    def snapshot(name):
        if directory is None:
            return
        target = directory / (name + ".png")
        data = page.screenshot(animations="disabled")
        with target.open("xb") as output:
            output.write(data)
        screenshots[target.name] = {"sha256": hashlib.sha256(data).hexdigest(), "viewport": page.viewport_size}

    def fits(check_composer=False):
        page.wait_for_function("document.documentElement.scrollWidth <= innerWidth + 1")
        if check_composer:
            expect(page.locator("#send")).to_be_in_viewport(ratio=1)
            expect(page.locator("#prompt")).to_be_in_viewport(ratio=1)

    expect(toggle).to_have_attribute("aria-expanded", "true")
    query = question.split(" and ")[0]
    search.fill(query)
    expect(page.locator("#history button")).to_have_count(1)
    expect(selected).to_have_attribute("aria-current", re.compile(r"^(true|page)$"))
    expect(page.locator("#page-title")).to_have_text(title)
    fits(check_composer=True)
    snapshot("desktop-chat")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(sidebar).to_have_js_property("inert", True)
    fits(check_composer=True)
    toggle.click()
    expect(sidebar).to_have_js_property("inert", False)

    for tab, pane in (("links", "links"), ("plugins", "plugins"), ("agents", "agents")):
        page.locator(f"#{tab}-tab").click()
        expect(page.locator(f"#{pane}-pane")).to_be_visible()
        expect(page.locator(f"#{tab}-tab")).to_have_attribute("aria-current", "page")
        fits()
    page.locator("#new").click()
    expect(page.locator("#welcome")).to_be_visible()
    search.fill(query)
    expect(page.locator("#history button")).to_have_count(1)
    page.locator("#prompt").focus()
    fits(check_composer=True)
    snapshot("desktop-home")

    for width, height in ((390, 844), (320, 568)):
        page.set_viewport_size({"width": width, "height": height})
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(sidebar).to_have_js_property("inert", True)
        fits(check_composer=True)
        if width == 390:
            snapshot("mobile-home")
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(page.locator("#studio-stage")).to_have_js_property("inert", True)
        expect(page.locator("#sidebar-backdrop")).to_be_visible()
        search.fill(query)
        expect(page.locator("#history button")).to_have_count(1)
        expect(page.locator("#links-tab")).to_be_in_viewport(ratio=1)
        expect(page.locator("#agents-tab")).to_be_in_viewport(ratio=1)
        if width == 390:
            snapshot("mobile-navigation")
        stops = sidebar.locator("a[href]:visible, button:enabled:visible, input:enabled:visible")
        stops.first.focus()
        page.keyboard.press("Shift+Tab")
        expect(stops.last).to_be_focused()
        page.keyboard.press("Tab")
        expect(stops.first).to_be_focused()
        page.keyboard.press("Escape")
        expect(toggle).to_be_focused()
        expect(sidebar).to_have_js_property("inert", True)
        toggle.click()
        page.locator("#links-tab").click()
        expect(page.locator("#links-pane")).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        fits()
        toggle.click()
        selected.click()
        expect(page.locator("#chat-status")).to_have_text("Saved conversation")
        expect(page.locator("#transcript .cu-turn.you .cu-msg").last).to_have_text(question)
        expect(toggle).to_have_attribute("aria-expanded", "false")
        fits(check_composer=True)
        if width == 390:
            snapshot("mobile-chat")
    return {"desktop_navigation": True, "mobile_drawer_keyboard": True, "mobile_history_reopened": True,
            "viewport_checks": ["1280x820", "390x844", "320x568"], "screenshots": screenshots}


def run_layout(browser, origin, evidence, submit):
    if evidence is not None:
        evidence.mkdir(parents=True, exist_ok=False)
    context = browser.new_context(viewport={"width": 1280, "height": 820}, service_workers="block")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
    page = context.new_page()
    page.set_default_timeout(120000)
    page.goto(origin)
    expect(page.locator("#gpu")).to_contain_text("RTX 5070 Ti")
    alias = "symon-1.0-20b"
    expect(page.locator("#active-model")).to_have_text(alias)
    connectors = page.request.get(origin + "/api/connectors")
    assert connectors.ok and not any(row["enabled"] for row in connectors.json()), "Use a Studio session with all connector tools disabled."
    chats = page.request.get(origin + "/api/chats")
    assert chats.ok
    question = layout_question([row["title"] for row in chats.json()])
    page.locator("#new").click()
    events = submit(page, question, origin)
    chat = events[-1].get("chat", "")
    assert re.fullmatch(r"[a-f0-9]{32}", chat) and events[-1].get("model") == alias
    assert all(event["kind"] not in {"tool", "error"} for event in events)
    pieces = [event["text"] for event in events if event["kind"] == "text" and event["text"]]
    answer = "".join(pieces)
    assert len(pieces) >= 2 and re.findall(r"\b\d+\b", answer)[-1:] == ["56"], "Expected the streamed arithmetic result 56."

    page.reload()
    title = question[:72].strip()
    with page.expect_response(lambda response: response.url == f"{origin}/api/chats/{chat}") as loaded:
        page.locator("#history").get_by_role("button", name=title, exact=True).click()
    assert loaded.value.ok
    turns = loaded.value.json()
    assert len(turns) == 1 and turns[0]["prompt"] == question and turns[0]["answer"] == answer
    expect(page.locator("#chat-status")).to_have_text("Saved conversation")
    expect(page.locator(".cu-turn.bot .cu-msg").last).to_have_text(answer)
    layout = check_workspace(page, question, evidence)
    if evidence is not None:
        receipt = {"completed_utc": datetime.now(UTC).isoformat(), "browser": "Microsoft Edge", "origin": origin,
                   "model": alias, "expected": "56", "text_chunks": len(pieces), "saved_and_reloaded": True,
                   "layout": layout}
        (evidence / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(f"PASS {alias}: streamed and reopened a real answer; responsive workspace passed at all three sizes.")

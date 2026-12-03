"""Responsive workspace acceptance used by tests.live_hybrid_browser --layout."""
import hashlib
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
    directory.mkdir(parents=True, exist_ok=True)
    sidebar = page.locator("#studio-sidebar")
    toggle = page.locator("#sidebar-toggle")
    search = page.locator("#history-filter")
    title = " ".join(question[:72].split())
    selected = page.locator("#history").get_by_role("button", name=title, exact=True)
    screenshots = {}

    def snapshot(name):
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

    for tab, pane in (("models", "models"), ("links", "links"), ("plugins", "plugins"), ("agents", "agents")):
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

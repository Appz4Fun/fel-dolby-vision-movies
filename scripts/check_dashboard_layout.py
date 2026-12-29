"""After build_pages, run with uv run --with playwright python scripts/check_dashboard_layout.py."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def check_layout(page):
    # Exercise the real generated catalog without depending on the remote theme.
    page.route("https://**", lambda route: route.abort())
    page.goto(Path("dist/index.html").resolve().as_uri())
    table = page.locator("#list")
    table.locator("tbody tr").first.wait_for()

    def check_table(width, height):
        page.set_viewport_size({"width": width, "height": height})
        bounds = table.bounding_box()
        assert bounds and bounds["y"] + bounds["height"] <= height, (
            width,
            height,
            bounds,
        )
        assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert table.evaluate(
            "t => t.scrollHeight > t.clientHeight && t.clientHeight > 100"
        )
        table.evaluate("t => t.scrollTo(t.scrollWidth, t.scrollHeight)")
        last = table.locator("tbody tr:last-child td:last-child").bounding_box()
        assert last and last["x"] + last["width"] <= width
        assert last["y"] + last["height"] <= height
        header = table.locator("th").last.bounding_box()
        assert header and abs(header["y"] - bounds["y"]) < 2
        assert page.evaluate("scrollY") == 0

    check_table(1680, 1120)
    check_table(1280, 720)
    leads = page.locator("#unverified summary")
    if leads.count():
        leads.click()
        check_table(1280, 720)
        page.locator(".submit-disc").last.click(trial=True)
        leads.click()
    check_table(1024, 768)
    page.locator(".guide summary").click()
    check_table(1024, 768)
    page.locator(".guide summary").click()
    page.locator("#view-cards").click()
    assert page.evaluate("document.documentElement.scrollHeight > innerHeight")
    page.locator("#view-list").click()
    check_table(1440, 900)
    page.set_viewport_size({"width": 390, "height": 844})
    assert table.evaluate("t => t.scrollHeight == t.clientHeight")
    assert page.evaluate("document.documentElement.scrollHeight > innerHeight")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        check_layout(browser.new_page())
        browser.close()

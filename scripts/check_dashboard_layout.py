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


def check_retail(page):
    """Exercise the same index, exact URL links and drill-down used in production."""
    dialog = page.locator("#retail")
    content = page.locator("#retail-content")
    page.locator("#filter").fill("SQEX-20087-8")
    page.locator('#list [data-package="SQEX-20087-8"]').click()
    assert "4988601469234" in content.inner_text()
    assert "JAN" in content.inner_text()
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    page.locator("#view-cards").click()
    page.locator("#filter").fill("CC3685UHDBD")
    page.locator('#cards [data-package="384156"]').click()
    assert "First printing" in content.inner_text()
    assert "Second printing" in content.inner_text()
    page.keyboard.press("Escape")
    page.locator("#filter").fill("0 43396-651623")
    page.locator("#retail-open").click()
    content.locator('[data-package="422837"]').click()
    assert "043396651623" in content.inner_text()
    assert "Retail reference only" in content.inner_text()
    page.locator("#retail-back").click()
    page.locator("#retail-search").fill("Deathstalker")
    page.locator("#retail-kind").select_option("Box sets")
    page.locator("#retail-market").select_option("US")
    content.locator('[data-package="389267"]').click()
    assert "1000856540" in content.inner_text()
    content.locator('[data-package="389268"]').click()
    assert "Available in these boxes" in content.inner_text()
    page.locator("#retail-back").click()
    assert "Reviewed components" in content.inner_text()
    page.locator("#retail-back").click()
    assert page.locator("#retail-search").input_value() == "Deathstalker"
    page.keyboard.press("Escape")
    page.goto(page.url.split("#")[0] + "#retail/231565")
    content.get_by_text("Barcode unresolved").wait_for()
    assert "KimchiDVD Type D" in content.inner_text()
    page.keyboard.press("Escape")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        page = browser.new_page()
        check_layout(page)
        check_retail(page)
        browser.close()

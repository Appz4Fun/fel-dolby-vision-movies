"""Run with Playwright after building dist/ to check the Cinema title picker."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def check_order(picker):
    titles = picker.evaluate(
        r"""select => Array.from(select.options, o => o.text.replace(/ \(\d+\)$/, ""))"""
    )
    assert len(titles) > 1
    assert picker.page.evaluate(
        "titles => titles.every((t, i) => !i || titles[i-1].localeCompare(t) <= 0)",
        titles,
    ), titles[:5]
    return len(titles)


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        page = browser.new_page()
        page.route("https://**", lambda route: route.abort())
        page.goto(Path("dist/index.html").resolve().as_uri() + "#compare")
        picker = page.get_by_role("combobox", name="Compare title")
        assert picker.input_value() == "movie/411"
        total = check_order(picker)
        picker.select_option(index=0)
        title = page.locator(".comparehead h2").inner_text()
        assert picker.locator("option:checked").inner_text().startswith(title + " (")
        page.locator("#search").fill("star")
        filtered = check_order(picker)
        assert filtered < total
        print(f"Checked {total} titles and {filtered} search matches")
        browser.close()

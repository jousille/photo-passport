"""Optional end-to-end test, run separately with Playwright Chromium."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from passport import scan, server


def check(page, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    expect(page.locator("figure")).to_have_count(48)
    page.click("#next")
    expect(page.locator("figure")).to_have_count(2)
    page.click('[data-view="events"]')
    page.get_by_role('button', name='2024', exact=True).click()
    expect(page.locator(".group")).to_have_count(1)
    page.click(".group")
    expect(page.locator("h1")).to_have_text("Летний парк")
    page.locator(".tile").first.click()
    expect(page.locator("dialog img")).to_be_visible()
    page.keyboard.press("ArrowRight")
    page.click("#pick")
    expect(page.locator("#pick")).to_have_text("♥ В избранном")
    page.keyboard.press("Escape")
    page.click("#back")
    expect(page.locator("#years .active")).to_have_text("2024")
    page.click('[data-view="time"]')
    expect(page.locator(".group")).to_have_count(2)
    page.fill("input", "летний парк")
    expect(page.locator(".group b")).to_have_text("Июнь 2024")
    page.click('[data-view="fav"]')
    expect(page.locator("figure")).to_have_count(1)
    page.click("#theme")
    expect(page.locator("body")).to_have_class("dark")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors


with TemporaryDirectory() as tmp, sync_playwright() as playwright:
    root = Path(tmp).resolve()/'archive'
    for i in range(50):
        folder = root/('2024_06_Летний_парк' if i < 49 else '2022_Зима')
        folder.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (160, 90), (90+i, 130, 140)).save(folder/f'{i}.jpg')
    catalog = Path(tmp)/'catalog.sqlite3'
    db = sqlite3.connect(catalog)
    items = scan(root, db)
    db.close()
    with server(root, catalog, items) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        try:
            browser = playwright.chromium.launch()
            check(browser.new_page(), http.url)
            browser.close()
        finally:
            http.shutdown()

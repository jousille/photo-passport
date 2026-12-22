"""Optional end-to-end test, run separately with Playwright Chromium."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from passport import scan, server, MEDIA
from transfer import Transfer
from editor import Editor
from smart import Smart
from test_smart import FixtureEngine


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
    page.click('[data-view="memories"]')
    expect(page.locator('#grid .group')).to_have_count(2)
    page.locator('#grid .group').first.click()
    expect(page.locator('#grid figure')).to_have_count(12)
    page.click('#albumInfo button')
    expect(page.locator('#status')).to_contain_text('49')
    expect(page.locator('#grid figure')).to_have_count(48)
    page.click('#next')
    expect(page.locator('#grid figure')).to_have_count(1)
    page.click('[data-view="travel"]')
    expect(page.locator('#earth')).to_be_visible()
    assert page.locator('#earth').evaluate('(el)=>el.complete && el.naturalWidth>0')
    page.click('#zoomIn')
    page.click('#resetMap')
    page.click('#pins button')
    expect(page.locator('#grid figure')).to_have_count(1)
    expect(page.locator('h1')).to_have_text('Almaty')
    page.click("#openClean")
    page.click("#runClean")
    expect(page.locator("#cleanResults")).to_be_visible(timeout=20000)
    page.click('[data-category="quality"]')
    expect(page.locator("#cleanHelp")).to_contain_text("Проверьте кадры")
    page.click('[data-category="events"]')
    expect(page.locator('#comparisons h3')).to_have_count(2)
    page.click('#sendEvents')
    expect(page.locator("#copy")).to_be_visible(timeout=15000)
    expect(page.locator("#summary")).to_contain_text("Копировать · 50")
    expect(page.locator("#tree summary")).to_have_count(2)
    page.locator("#tree summary").filter(has_text="Летний_парк").click()
    page.locator("#tree input").fill("2024_06_Прогулка в парке")
    expect(page.locator("#copy")).to_be_hidden()
    page.click("#applyNames")
    expect(page.locator("#tree")).to_contain_text("2024/2024_06_Прогулка_в_парке",timeout=15000)
    page.click("#copy")
    expect(page.locator("#notice")).to_contain_text("Проверка завершена",timeout=30000)
    page.click("#choose")
    expect(page.locator("#notice")).to_contain_text("Все файлы уже есть",timeout=15000)
    page.click("#hideTransfer")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors


with TemporaryDirectory() as tmp, sync_playwright() as playwright:
    root = Path(tmp).resolve()/'archive'
    for i in range(50):
        folder = root/('2024_06_Летний_парк' if i < 49 else '2022_Зима')
        folder.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (160+i, 90), (90+i, 130, 140)).save(folder/f'{i}.jpg')
    catalog = Path(tmp)/'catalog.sqlite3'
    db = sqlite3.connect(catalog)
    items = scan(root, db)
    db.close()
    items[next(iter(items))]['place']=dict(key='1',title='Almaty',country='KZ',center=[43.25,76.95])
    dest = Path(tmp).resolve()/'backup'
    dest.mkdir()
    with server(root, catalog, items, Transfer(root, MEDIA, lambda: dest)) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        try:
            browser = playwright.chromium.launch()
            check(browser.new_page(), http.url)
            assert len(list(dest.rglob('*.jpg'))) == 50
            assert len(list((dest/'2024'/'2024_06_Прогулка_в_парке').glob('*.jpg'))) == 49
            browser.close()

        finally:
            http.shutdown()

    check_root = root.parent/'review'
    check_root.mkdir()
    photo = check_root/'а.png'
    Image.new('RGB',(100,100),'black').save(photo)
    (check_root/'б.png').write_bytes(photo.read_bytes())
    db = sqlite3.connect(catalog)
    review = scan(check_root, db)
    db.close()
    ai=Smart(check_root, catalog, review, FixtureEngine)
    output = check_root.parent/'exports'
    output.mkdir()
    editor=Editor(check_root,catalog,review,lambda:output)
    from unittest.mock import patch
    thematic = root.parent/'topics'
    thematic.mkdir()
    with server(check_root, catalog, review, smart=ai,editor=editor,
                transfer=Transfer(check_root, MEDIA, lambda:thematic)) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        try:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(http.url)
            expect(page.locator('#grid figure')).to_have_count(2)
            page.click('#openClean')
            with patch('scene_model.MODEL',photo), patch('scene_model.classify',return_value={i:'Кафе и рестораны' for i in review}):
                page.click('#runClean')
                expect(page.locator('#comparisons h3')).to_contain_text('Кафе и рестораны')
            page.click('#sendEvents')
            expect(page.locator('#tree summary')).to_contain_text('Кафе_и_рестораны')
            page.click('#hideTransfer')
            page.click('#openClean')
            page.click('[data-category="exact"]')
            expect(page.locator('#comparisons figure')).to_have_count(2)
            expect(page.locator('#clean .metric')).to_contain_text(str(photo.stat().st_size))
            page.locator('#comparisons .tile').first.click()
            expect(page.locator('#cleanZoom img')).to_be_visible()
            page.keyboard.press('Escape')
            page.click('[data-category="quality"]')
            expect(page.locator('#comparisons')).to_contain_text('Очень тёмный кадр')
            page.click('#closeClean')
            page.click('#openSmart')
            page.click('#analyse')
            expect(page.locator('#aiState')).to_contain_text('Готово 2 из 2')
            page.click('#people')
            page.locator('#smartGrid input').first.fill('Юля')
            page.locator('#smartGrid figure').first.get_by_text('Сохранить').click()
            page.locator('#prompts').get_by_text('Юля').click()
            expect(page.locator('#smartGrid figcaption')).to_have_count(2)
            page.fill('#smart form input','Юля на море')
            page.click('#smart form button')
            expect(page.locator('#smartGrid figcaption')).to_have_count(2)
            page.click('#smartClose')
            page.click('[data-view="places"]')
            expect(page.locator('#grid .group b')).to_have_text('Без геометки')
            page.click('[data-view="portraits"]')
            expect(page.locator('#grid .group b')).to_have_text('Юля')
            page.click('#grid .group')
            expect(page.locator('#grid figure')).to_have_count(2)
            page.locator('.editFace').last.click()
            page.click('#separateFace')
            expect(page.locator('#grid figure')).to_have_count(1)
            page.click('#back')
            expect(page.locator('#grid .group')).to_have_count(2)
            page.click('[data-view="photo"]')
            page.locator('#grid .tile').first.click()
            page.click('#editOne')
            expect(page.locator('#exportEdit')).to_be_enabled()
            expect(page.locator('#looks option').nth(1)).to_have_text('Luxury Vintage 03 · Warm Rose')
            page.select_option('#looks',label='Luxury Vintage 03 · Warm Rose')
            expect(page.locator('#ed-warmRose')).to_have_value('55')
            page.select_option('#looks',label='Luxury Vintage 02 · Soft Rose')
            expect(page.locator('#ed-warmRose')).to_have_value('0')
            expect(page.locator('#ed-temperature')).to_have_value('4')
            page.select_option('#looks','0')
            expect(page.locator('#ed-contrast')).to_have_value('12')
            page.click('#savePanel summary')
            page.fill('#lookName','Моя версия')
            page.click('#newVersion')
            expect(page.locator('#studioStatus')).to_contain_text('Сохранено')
            page.click('#newPreset')
            expect(page.locator('#looks option')).to_have_count(6)
            page.click('#exitStudio')
            page.keyboard.press('Escape')
            page.click('#studioMode')
            page.click('#pickPage')
            page.click('#editSelection')
            expect(page.locator('#exportEdit')).to_be_enabled()
            page.select_option('#looks',label='Моя версия')
            expect(page.locator('#ed-warmRose')).to_have_value('55')
            page.click('#adjustments details:first-of-type summary')
            page.select_option('#ratio','4:5')
            page.click('#exportEdit')
            expect(page.locator('#studioStatus')).to_contain_text('Сохранено 2 из 2', timeout=20000)
            assert len(list(output.glob('*.jpg')))==2
            for copy in output.glob('*.jpg'):
                with Image.open(copy) as jpeg:
                    assert jpeg.size==(80,100)
            assert len(list(check_root.iterdir())) == 2
            page.reload()
            page.on("dialog",lambda dialog:dialog.accept())
            page.click('#openClean')
            page.click('[data-category="exact"]')
            page.check('#comparisons input[type=checkbox]')
            page.click('#removeCopies')
            expect(page.locator('#grid figure')).to_have_count(1,timeout=10000)
            page.click('#openClean')
            page.click('#openBin')
            page.check('#removedFiles input')
            page.click('#restore')
            expect(page.locator('#grid figure')).to_have_count(2,timeout=10000)
            browser.close()
        finally:
            http.shutdown()


    # A one-second solid-colour WebM fixture, generated with ffmpeg.
    from base64 import b64decode
    video_folder=root.parent/'clips'
    video_folder.mkdir()
    (video_folder/'clip.webm').write_bytes(b64decode('GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAJ7EU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEjTbuMU6uEHFO7a1OsggJl7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjEuNy4xMDNXQYxMYXZmNjEuNy4xMDNEiYhAj0AAAAAAABZUrmvIrgEAAAAAAAA/14EBc8WIk3AfPhMnKYacgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QL68IA4JCwgVq6gaCagQJVsIRVuYEBElTDZ/tzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYxLjcuMTAzc3PWY8CLY8WIk3AfPhMnKYZnyKFFo4dFTkNPREVSRIeUTGF2YzYxLjE5LjEwMSBsaWJ2cHhnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAxLjAwMDAwMDAwMAAfQ7Z1QLzngQCjz4EAAIBwBQCdASpaAKAAAEcIhYWIhYSIAgICdPJA6CxqqTXcQ6qk13EOqpNdxDqqTXcQ6qk13EOmAP7+1iRyzOFey//uDj/+4OP/7g4/dMCjmIEAyAARAgAFEKwAGAAYWC/0AAiFa2AAAKOYgQGQABECAAUQrAAYABhYL/QACIVrYAAAo5iBAlgAEQIABRCsABgAGFgv9AAIhWtgAACjmIEDIAARAgAFEKwAGAAYWC/0AAiFa2AAABxTu2uRu4+zgQC3iveBAfGCAaPwgQM='))
    db=sqlite3.connect(catalog)
    videos=scan(video_folder,db)
    db.close()
    with server(video_folder,catalog,videos) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        try:
            browser=playwright.chromium.launch()
            page=browser.new_page()
            page.goto(http.url)
            expect(page.locator('#grid figure')).to_have_count(1)
            page.click('[data-view="content"]')
            page.click('#inspectClips')
            expect(page.locator('#shapeInfo')).to_contain_text('1 из 1')
            page.select_option('#filterShape',label='Вертикальное')
            page.click('#grid .tile')
            page.locator('#picture video').evaluate('(v)=>v.play()')
            page.click('#timeClip')
            page.fill('#clip-project','INAMORA')
            page.select_option('#clip-stage',label='Для монтажа')
            page.click('#clipForm button[type=submit]')
            expect(page.locator('#savedClip')).to_have_text('Сохранено')
            with page.expect_download() as frame:
                page.get_by_text('Сохранить кадр JPEG').click()
            with Image.open(frame.value.path()) as im:
                assert im.size==(90,160)
            page.reload()
            expect(page.locator('#grid figure')).to_have_count(1)
            page.click('[data-view="content"]')
            page.select_option('#filterProject',label='INAMORA')
            expect(page.locator('#grid figcaption')).to_contain_text('Для монтажа')
            browser.close()
        finally:
            http.shutdown()

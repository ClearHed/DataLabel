"""Optional real browser check and screenshot, using locally installed Chromium."""
import json, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
BASE=Path(__file__).resolve().parents[1]
def demo(base,out):
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1100,'height':1150},accept_downloads=True)
        page.goto(base);page.locator('#file').set_input_files(BASE/'example/demo.csv');page.locator('#upload').click();page.wait_for_function("document.querySelector('#schema').textContent.includes('versionId')")
        page.locator('#start').click();page.wait_for_function("document.querySelectorAll('#rows tr').length===12",timeout=20000)
        r3=page.locator('#rows tr').nth(2);r3.locator('button').click();page.wait_for_function("document.querySelectorAll('#rows tr')[2].children[3].textContent==='CONFIRMED'")
        r4=page.locator('#rows tr').nth(3);r4.locator('select').select_option('B');r4.locator('button').click();page.wait_for_function("document.querySelectorAll('#rows tr')[3].children[3].textContent==='CORRECTED'")
        page.screenshot(path=out/'browser.png',full_page=True)
        with page.expect_download() as d: page.locator('#export').click()
        d.value.save_as(out/'browser_result.csv');assert 'CORRECTED' in (out/'browser_result.csv').read_text()
        browser.close()
    (out/'browser_test.json').write_text(json.dumps({'passed':True,'steps':['CSV upload','task READY','12 rows displayed','confirmation','correction','CSV download']},indent=2))
    print('PASS browser UI: upload, READY, review, edit, export')

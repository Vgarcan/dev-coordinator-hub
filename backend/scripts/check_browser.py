"""Check both renderers on loopback, including the GitHub Pages project prefix.

Requires the Django environment, Playwright for Python and Google Chrome.
Run from a disposable checkout after running verify.py --full.
"""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def servers():
    """Serve only the public files from a temporary Pages document root."""
    with TemporaryDirectory() as temp:
        prefix = Path(temp) / 'dev-coordinator-hub'
        static = prefix / 'backend/dashboard/static'
        static.mkdir(parents=True)
        (prefix / 'index.html').symlink_to(ROOT / 'index.html')
        (static / 'dashboard').symlink_to(ROOT / 'backend/dashboard/static/dashboard')
        handler = partial(QuietHandler, directory=temp)
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            env = dict(os.environ, DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
                       DJANGO_DEBUG='1', DJANGO_ALLOWED_HOSTS='127.0.0.1', DCH_AGENT_GRANTS='')
            process = subprocess.Popen(
                [sys.executable, 'manage.py', 'runserver', '127.0.0.1:8765', '--noreload'],
                cwd=ROOT / 'backend', env=env,
            )
            django = 'http://127.0.0.1:8765/'
            try:
                for _ in range(50):
                    if process.poll() is not None:
                        raise RuntimeError('Django server exited')
                    try:
                        with urlopen(django, timeout=2) as response:
                            if response.status == 200:
                                break
                    except URLError:
                        time.sleep(.1)
                else:
                    raise RuntimeError('Django server unavailable')
                yield f'http://127.0.0.1:{server.server_port}/{prefix.name}/', django
            finally:
                process.terminate()
                process.wait(timeout=10)
                server.shutdown()


def check(page, url, django):
    # The shared local CSS must work with external stylesheets unavailable.
    errors, requests = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: requests.append(r))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(
        'http://127.0.0.1:') else route.abort())
    page.set_default_timeout(5000)
    page.goto(url)
    tiles = page.locator('.dc-tile')
    expect(tiles).to_have_count(9)
    expect(page.locator('.dc-tile-icon svg:visible')).to_have_count(9)
    page.evaluate('window.sameDocument = true')
    for width in (1440, 1280, 1024, 768, 390, 360, 320):
        page.set_viewport_size({'width': width, 'height': 844})
        page.wait_for_timeout(70)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        if width <= 390:
            expect(tiles.last).to_be_in_viewport(ratio=1)
    # Visit every public module on a narrow viewport before the linked journey.
    for name in ('Projects', 'User stories', 'Sprints', 'Work items', 'Board',
                 'Threads', 'Agents', 'Agent API'):
        tiles.filter(has_text=name).click()
        expect(page.locator('main h1')).to_have_text('Work items' if name == 'Board' else name)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name
        page.locator('.dc-bottom-nav a').first.click()
        expect(tiles).to_have_count(9)
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('[data-dc-theme-toggle]').click()
    expect(page.locator('html')).to_have_attribute('data-dc-theme', 'dark')
    page.locator('[data-dc-theme-toggle]').click()
    page.locator('.dc-mobile-menu summary').click()
    expect(page.locator('.dc-mobile-nav')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('.dc-mobile-nav')).to_be_hidden()
    tiles.filter(has_text='Projects').click()
    dialog = page.locator('dialog')
    page.locator('summary').filter(has_text='Design System').click()
    dialog.get_by_text('Open project cockpit').click()
    expect(page.locator('.dc-banner #project-scope')).to_have_value('ui')
    tiles.filter(has_text='User stories').click()
    summaries = page.locator('.dc-record > summary')
    expect(summaries).to_have_count(4)
    summaries.filter(has_text='US-124').click()
    expect(dialog).to_contain_text('Acceptance criteria')
    page.keyboard.press('Escape')
    expect(summaries.first).to_be_focused()
    summaries.first.click()
    dialog.get_by_text('View sprint').click()
    expect(summaries).to_have_count(1)
    expect(summaries.first).to_contain_text('1/2 stories complete')
    summaries.first.click()
    dialog.get_by_text('US-124').click()
    expect(summaries).to_have_count(2)
    page.locator('main a.dc-button').filter(has_text='Board').click()
    expect(page.locator('.dc-board-column')).to_have_count(4)
    expect(summaries).to_have_count(2)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    summaries.filter(has_text='DEMO-003').click()
    dialog.get_by_text('Related conversations').click()
    expect(summaries).to_have_count(1)
    expect(summaries.first).to_contain_text('Review test evidence')
    page.go_back()
    expect(page.locator('.dc-board-column')).to_have_count(4)
    page.keyboard.press('Control+k')
    dialog.locator('input').fill('DEMO-011')
    page.keyboard.press('Enter')
    expect(summaries).to_have_count(1)
    expect(summaries.first).to_contain_text('DEMO-011')
    page.locator('.dc-bottom-nav a').first.click()
    expect(page.locator('.dc-banner #project-scope')).to_have_value('ui')
    page.locator('#project-scope').select_option('docs')
    expect(tiles.filter(has_text='User stories')).to_contain_text('2 in scope')
    assert page.evaluate('window.sameDocument === true'), 'Unexpected page reload'
    assert not errors, errors
    assert all('/api/v1/' not in r.url and r.method == 'GET' for r in requests)
    page.set_viewport_size({'width': 1440, 'height': 900})
    tiles.filter(has_text='Repositories').click()
    if django:
        page.wait_for_url('**/admin/login/**')
        expect(page.locator('input[type=password]')).to_be_visible()
        assert any(r.headers.get('x-requested-with') == 'XMLHttpRequest' for r in requests)
    else:
        expect(page.locator('h1')).to_have_text('Repositories')
        page.reload()
        expect(summaries).to_have_count(1)
        expect(summaries.first).to_contain_text('Developer Portal')
    assert not errors, errors
    print('Browser checks passed for', 'Django' if django else 'Pages')


if __name__ == '__main__':
    with servers() as urls, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome')
        for index, address in enumerate(urls):
            tab = browser.new_page()
            check(tab, address, django=bool(index))
            tab.close()
        # The Django fallback keeps planning navigable with JS turned off.
        tab = browser.new_page(java_script_enabled=False, viewport={'width': 320, 'height': 720})
        tab.route('https://**/*', lambda route: route.abort())
        tab.goto(urls[1])
        tab.locator('#project-scope').select_option('ui')
        tab.locator('.dc-scope-form button').click()
        tab.locator('.dc-tile').filter(has_text='User stories').click()
        tab.locator('summary').filter(has_text='US-124').click()
        expect(tab.get_by_text('Acceptance criteria').first).to_be_visible()
        print('Browser checks passed for Django without JavaScript')
        browser.close()

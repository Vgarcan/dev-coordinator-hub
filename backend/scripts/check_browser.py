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
EVIDENCE = ROOT / 'backend/browser-evidence'
EVIDENCE.mkdir(exist_ok=True)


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
        (prefix / 'index.html').symlink_to(ROOT / 'docs/demo.html')
        (static / 'dashboard').symlink_to(ROOT / 'backend/dashboard/static/dashboard')
        handler = partial(QuietHandler, directory=temp)
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            env = dict(os.environ, DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
                       DJANGO_DEBUG='1', DJANGO_ALLOWED_HOSTS='127.0.0.1', DCH_AGENT_GRANTS='')
            # Only the disposable loopback renderer exercises views in isolation.
            # Use a separate settings module and database outside the checkout.
            Path(temp, 'browser_settings.py').write_text(
                "from config.settings import *\n"
                "DEMO_WORKSPACE = True\n"
                "from pathlib import Path\n"
                "DATABASES['default']['NAME'] = Path(__file__).with_name('browser.sqlite3')\n"
                "MIDDLEWARE = [m for m in MIDDLEWARE if m != 'config.access.AdminGate']\n"
                "SECURE_SSL_REDIRECT = False\n"
                "TURNSTILE_SITE_KEY = TURNSTILE_SECRET_KEY = MFA_ENCRYPTION_KEY = ''\n"
            )
            env['PYTHONPATH'] = temp
            env['DJANGO_SETTINGS_MODULE'] = 'browser_settings'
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


def load_images(images):
    """Settle lazy thumbnail requests before measuring a local draft action."""
    for image in images.all():
        image.scroll_into_view_if_needed()
        image.evaluate('(image)=>image.decode()')
        assert image.evaluate('(image)=>image.naturalWidth>0')


def check_feed(page):
    """Start and finish the tour without losing a draft, scroll or filter."""
    page.set_viewport_size({'width': 390, 'height': 844})
    page.locator('.dc-tile').filter(has_text='Work items').click()
    main = page.locator('#main-content')
    posts = main.locator('.dc-post')
    expect(posts).to_have_count(11)
    expect(main.locator('#task-status')).to_be_hidden()
    expect(posts.first).to_contain_text('DEMO-004')
    for width in (1280, 390):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        page.screenshot(path=str(EVIDENCE / f'work-{width}.jpg'), type='jpeg', quality=85, scale='css')
        if width == 1280:
            page.locator('.dc-topbar [data-start-guide]').click()
            expect(page.locator('.dc-instructions h2')).to_have_text('Elige un proyecto')
            page.locator('.dc-exit').click()
            expect(page.locator('.dc-tour')).to_be_hidden()
    main.locator('.dc-chips').get_by_text('Attention').click()
    expect(posts).to_have_count(4)
    main.locator('.dc-refine summary').click()
    main.locator('#task-project').select_option('ui')
    main.get_by_text('Apply filters').click()
    expect(posts).to_have_count(1)
    expect(posts.first).to_contain_text('DEMO-003')
    posts.locator('.dc-discussion summary').click()
    expect(posts.locator('.dc-discussion-body > .dc-message')).to_have_count(3)
    load_images(posts.locator('.dc-discussion-body > .dc-message img'))
    field = posts.locator('textarea')
    before = len(page.requests())
    field.fill('<b>Local example</b>')
    posts.get_by_role('button', name='Preview').click()
    preview = posts.locator('[data-practice] section')
    expect(preview).to_contain_text('<b>Local example</b>')
    expect(preview.locator('b')).to_have_count(0)
    assert len(page.requests()) == before
    saved = page.url
    offset = page.evaluate('window.scrollY')
    tour = page.locator('.dc-tour')
    start = page.locator('.dc-bottom-nav [data-start-guide]')
    start.click()
    expect(tour.get_by_text('Elige un proyecto')).to_be_visible()
    tour.locator('.dc-spot').click()
    expect(tour.get_by_text('De la historia al sprint')).to_be_visible()
    tour.locator('.dc-prev').click()
    page.keyboard.press('Escape')
    expect(tour).to_be_hidden()
    expect(start).to_be_focused()
    start.click()
    for step in range(1, 11):
        expect(tour.locator('.dc-instructions header span')).to_have_text(f'{step} de 10')
        expect(tour.locator('.dc-spot')).to_be_in_viewport(ratio=.95)
        if step == 9:
            tour.get_by_text('Ver ejemplo').click()
            expect(tour.locator('[data-practice] section').first).to_be_visible()
        tour.locator('.dc-next').click()
    expect(tour).to_be_hidden()
    expect(field).to_have_value('<b>Local example</b>')
    assert saved == page.url
    assert abs(page.evaluate('window.scrollY') - offset) < 2
    main.locator('.dc-chips').get_by_text('All', exact=True).click()
    expect(posts).to_have_count(5)
    main.locator('#task-query').fill('DEMO-011')
    main.locator('#task-query').press('Enter')
    expect(posts).to_have_count(1)
    expect(posts.first).to_contain_text('DEMO-011')
    main.locator('.dc-refine summary').click()
    main.get_by_text('Reset all').click()
    expect(posts).to_have_count(11)
    page.locator('.dc-bottom-nav a').first.click()
    expect(page.locator('.dc-tile')).to_have_count(9)
    print('Feed and guide passed')


def check_trace_and_images(page, django):
    """Follow the warning to a reply and test local-only image drafts."""
    row = page.locator('.dc-schedule-row').first
    row.locator('.dc-trace > summary').click()
    expect(row.locator('.dc-trace-item')).to_contain_text('DEMO-003')
    expect(row.locator('.dc-trace-item')).to_contain_text('Confirm viewport')
    page.screenshot(path=str(EVIDENCE / ('django-timeline.png' if django else 'pages-timeline.png')), full_page=True)
    row.locator('.dc-trace-item a').click()
    post = page.locator('.dc-post')
    expect(post).to_have_count(1)
    post.locator('.dc-discussion summary').click()
    expect(post.locator('.dc-message .dc-evidence-grid img')).to_have_count(2)
    load_images(post.locator('.dc-discussion-body > .dc-message img'))
    picker = post.locator('[data-evidence-picker]')
    picker.locator('input').set_input_files(ROOT / 'backend/dashboard/static/dashboard/evidence/work-390.jpg')
    expect(picker.locator('img')).to_have_count(1)
    post.locator('textarea').fill('Screenshot checked in the local preview.')
    before = len(page.requests())
    post.get_by_role('button', name='Preview', exact=True).click()
    expect(post.locator('[data-preview-images] img')).to_have_count(1)
    assert len(page.requests()) == before, 'Local preview issued a request'
    picker.get_by_role('button', name='Remove image 1').click()
    expect(picker.locator('img')).to_have_count(0)
    oversized_header = bytes([137,80,78,71,13,10,26,10]) + b'\x00\x00\x00\x0dIHDR' + (5000).to_bytes(4,'big')*2
    picker.locator('input').set_input_files({'name':'huge.png','mimeType':'image/png','buffer':oversized_header})
    expect(picker.locator('[role=status]')).to_contain_text('12 megapixels')
    picker.locator('input').set_input_files({'name': 'fake.png', 'mimeType': 'image/png', 'buffer': b'not an image'})
    expect(picker.locator('[role=status]')).to_contain_text('Choose PNG or JPEG')
    post.locator('.dc-story-link').click()
    page.locator('.dc-record > summary').click()
    dialog = page.locator('#dc-detail-dialog')
    expect(dialog.locator('.dc-evidence-grid img')).to_have_count(2)
    draft = dialog.locator('[data-evidence-draft]')
    draft.locator('input').set_input_files(ROOT / 'backend/dashboard/static/dashboard/evidence/work-1280.jpg')
    expect(draft.locator('img')).to_have_count(1)
    for width in (320, 390, 768, 1024, 1440):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        assert dialog.evaluate('(el)=>el.scrollWidth<=el.clientWidth'), width
    page.set_viewport_size({'width': 390, 'height': 844})
    page.screenshot(path=str(EVIDENCE / ('django-story.png' if django else 'pages-story.png')))
    page.keyboard.press('Escape')
    page.locator('.dc-bottom-nav a').first.click()
    print('Traceability and image previews passed for', 'Django' if django else 'Pages')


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
    if not django:
        clean = page.evaluate("""() => {
            const target=document.createElement('div');
            window.DCHContent.replace(target, '<script>window.untrusted=true</script><img src="javascript:alert(1)" onerror="alert(1)"><a href="javascript:alert(1)">Unsafe</a>');
            return !target.querySelector('script') && !target.querySelector('[onerror]') && !target.querySelector('[href]') && !target.querySelector('[src]');
        }""")
        assert clean, 'Unsafe markup survived the DOM allowlist'

    for width in (1440, 1280, 1024, 768, 390, 360, 320):
        page.set_viewport_size({'width': width, 'height': 844})
        page.wait_for_timeout(70)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        if width == 390:
            expect(tiles.last).to_be_in_viewport(ratio=1)
        if width in (390,1440):
            page.screenshot(path=str(EVIDENCE / f"{'django' if django else 'pages'}-cockpit-{width}.png"), full_page=True)
    # Visit every public module on a narrow viewport before the linked journey.
    for name in ('Timeline', 'User stories', 'Sprints', 'Work items', 'Board',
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
    check_feed(page)
    page.locator('.dc-mobile-menu summary').click()
    expect(page.locator('.dc-mobile-nav')).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('.dc-mobile-nav')).to_be_hidden()
    page.locator('.dc-banner #project-scope').select_option('ui')
    expect(tiles.filter(has_text='User stories')).to_contain_text('4 in scope')
    dialog = page.locator('#dc-detail-dialog')
    tiles.filter(has_text='Timeline').click()
    expect(page.locator('.dc-period')).to_have_count(2)
    expect(page.locator('.dc-period').first).to_contain_text('Needs attention')
    check_trace_and_images(page, django)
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
    summaries.first.click()
    dialog.locator('textarea').fill('Example from Threads')
    dialog.get_by_role('button', name='Preview').click()
    expect(dialog.locator('[data-practice] section')).to_contain_text('Example from Threads')
    page.keyboard.press('Escape')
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
        page.wait_for_url('**/accounts/login/**')
        expect(page.locator('input[type=password]')).to_have_count(0)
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
            tab = browser.new_page(has_touch=True, is_mobile=True, device_scale_factor=2)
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

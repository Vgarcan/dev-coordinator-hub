"""Check the private site and the public demo in a real browser, on loopback.

Requires the Django environment, Playwright for Python and Google Chrome.
CHROME_PATH selects another Chromium. DCH_ONLY=pages, widths, office, team, desk, threads, alerts, spending, layout, undo, send, files, keys, work, level, trail or plain runs one part, so they can run side by side.
"""
from contextlib import contextmanager
from base64 import b64encode
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import sys

from playwright.sync_api import expect, sync_playwright

from office_sample import TOKEN, office

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'runner'))
EVIDENCE = ROOT / 'backend/browser-evidence'
EVIDENCE.mkdir(exist_ok=True)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def pages():
    """Serve only the public files, where GitHub Pages serves them from the main branch."""
    with TemporaryDirectory() as temp:
        prefix = Path(temp) / 'dev-coordinator-hub'
        static = prefix / 'backend/dashboard/static'
        static.mkdir(parents=True)
        (prefix / 'docs').mkdir()
        (prefix / 'docs/demo.html').symlink_to(ROOT / 'docs/demo.html')
        (static / 'dashboard').symlink_to(ROOT / 'backend/dashboard/static/dashboard')
        handler = partial(QuietHandler, directory=temp)
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                yield f'http://127.0.0.1:{server.server_port}/{prefix.name}/docs/demo.html'
            finally:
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
            expect(page.locator('.dc-instructions h2')).to_have_text('Choose a project')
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
    expect(tour.get_by_text('Choose a project')).to_be_visible()
    tour.locator('.dc-spot').click()
    expect(tour.get_by_text('From story to sprint')).to_be_visible()
    tour.locator('.dc-prev').click()
    page.keyboard.press('Escape')
    expect(tour).to_be_hidden()
    expect(start).to_be_focused()
    start.click()
    for step in range(1, 11):
        expect(tour.locator('.dc-instructions header span')).to_have_text(f'{step} of 10')
        expect(tour.locator('.dc-spot')).to_be_in_viewport(ratio=.95)
        if step == 9:
            tour.get_by_text('See example').click()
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


def check_trace_and_images(page):
    """Follow the warning to a reply and test local-only image drafts."""
    row = page.locator('.dc-schedule-row').first
    row.locator('.dc-trace > summary').click()
    expect(row.locator('.dc-trace-item')).to_contain_text('DEMO-003')
    expect(row.locator('.dc-trace-item')).to_contain_text('Confirm viewport')
    page.screenshot(path=str(EVIDENCE / 'pages-timeline.png'), full_page=True)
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
    page.screenshot(path=str(EVIDENCE / 'pages-story.png'))
    page.keyboard.press('Escape')
    page.locator('.dc-bottom-nav a').first.click()
    print('Traceability and image previews passed for Pages')


def check(page, url):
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
            page.screenshot(path=str(EVIDENCE / f'pages-cockpit-{width}.png'), full_page=True)
    # Visit every public module on a narrow viewport before the linked journey.
    for name in ('Timeline', 'User stories', 'Sprints', 'Work items', 'Board',
                 'Threads', 'Agents', 'Decisions'):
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
    check_trace_and_images(page)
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
    expect(page.locator('h1')).to_have_text('Repositories')
    page.reload()
    expect(summaries).to_have_count(1)
    expect(summaries.first).to_contain_text('Developer Portal')
    assert not errors, errors
    print('Browser checks passed for Pages')


SCREENS = ('/', '/tasks/', '/tasks/?mode=board', '/conversations/', '/activity/', '/runners/goals/', '/runners/goals/1/', '/runners/questions/',
           '/runners/decisions/', '/runners/timeline/', '/runners/spending/', '/governance/',
           '/runners/', '/runners/projects/3/', '/runners/agents/', '/runners/agents/1/', '/runners/projects/2/', '/runners/projects/2/files/', '/runners/projects/2/history/', '/runners/projects/2/history/' + 'a8' * 20 + '/', '/runners/undo/1/', '/runners/projects/new/', '/runners/settings/', '/repositories/',
           '/runners/questions/?tab=answered', '/runners/projects/2/?tab=team', '/runners/projects/2/?tab=knowledge', '/runners/spending/?tab=models',
           '/runners/spending/?tab=subscriptions', *(f'/runners/settings/?tab={part}' for part in ('projects', 'accounts', 'alerts', 'copies', 'changes')))


def tab(page, name):
    """Open one part of a long page."""
    row = page.locator('#main-content .rn-tabs')
    row.get_by_role('link', name=name).click()
    expect(row.locator('[aria-current]')).to_contain_text(name)


def visitor(browser, address, session, errors, **options):
    context = browser.new_context(reduced_motion='reduce', **options)
    context.add_cookies([{'name': 'sessionid', 'value': session, 'url': address}])
    context.set_default_timeout(5000)
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda said: errors.append(said.text) if 'Content Security Policy' in said.text else None)
    # The shared local CSS must work with external stylesheets unavailable.
    page.route('https://**/*', lambda route: route.abort())
    return page


def check_widths(browser, address, session):
    """No screen scrolls sideways, from a small phone to a desktop."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    for path in SCREENS:
        page.goto(address + path)
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (path, width)
            if path == '/' and width == 390:  # The relay page has its own address each time.
                relay = page.locator('#attention').get_by_role('link', name='Read and decide').get_attribute('href')
            if path == '/':
                page.screenshot(path=str(EVIDENCE / f'office-{width}.png'), full_page=True)
    page.goto(address + relay)
    for width in (320, 390, 768, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), ('relay', width)
        page.screenshot(path=str(EVIDENCE / f'relay-{width}.png'), full_page=True)
    assert not errors, errors
    print('Office fits every width')


def check_office(browser, address, session):
    """Walk through the private site as its owner would, on a phone and without a single reload."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    page.goto(address)
    page.evaluate('window.sameDocument = true')
    main, bottom, dialog = page.locator('#main-content'), page.locator('.dc-bottom-nav'), page.locator('#dc-detail-dialog')
    tiles, posts = page.locator('.dc-tile'), main.locator('.dc-post')
    expect(tiles).to_have_count(10)
    expect(page.locator('.dc-tile-icon svg:visible')).to_have_count(10)

    # Every module is one tap away and the way back is always in the same place.
    for name, title in (('Work items', 'Work items'), ('Board', 'Work items'), ('Projects', 'Projects'), ('Threads', 'Threads'),
                        ('Agents', 'Agents'), ('Questions', 'Questions'), ('Goals', 'Goals'),
                        ('Decisions', 'Decisions'), ('Timeline', 'Timeline'), ('Spending', 'Spending')):
        tiles.filter(has=page.get_by_text(name, exact=True)).click()
        expect(main.locator('h1')).to_have_text(title)
        bottom.locator('a').first.click()
        expect(tiles).to_have_count(10)

    # The project chosen in the dashboard filters its buttons and what they open, until another one is chosen anywhere.
    page.locator('#project-scope').select_option(label='shop')
    expect(main.locator('h1')).to_have_text('shop')
    expect(main.locator('#totals')).to_contain_text('3 to look at')
    tiles.filter(has=page.get_by_text('Work items', exact=True)).click()
    expect(posts).to_have_count(3)  # Two agents in turns are one entry.
    bottom.get_by_text('Agents').click()
    expect(main.locator('#team h2')).to_have_text(['shop', 'Every project'])
    bottom.get_by_text('Projects').click()
    expect(main.locator('h1')).to_have_text('shop')
    bottom.get_by_text('Work').click()
    main.locator('#project-scope').select_option(label='tools')
    expect(main.locator('.dc-post', has_text='shop')).to_have_count(0)
    page.go_back()
    bottom.locator('a').first.click()
    expect(main.locator('#project-scope option:checked')).to_have_text('tools')
    bottom.get_by_text('Work').click()
    main.get_by_role('button', name='See all').click()
    expect(main.locator('#project-scope option:checked')).to_have_text('All projects')
    bottom.locator('a').first.click()
    expect(main.locator('h1')).to_have_text('Dashboard')
    expect(main.locator('#totals')).to_contain_text('11 to look at')  # A newer Claude is listed, but it can wait.

    # Filters, search and the answer in place.
    bottom.get_by_text('Work').click()
    expect(posts).to_have_count(12)
    main.locator('.dc-chips').get_by_text('To review').click()
    expect(posts).to_have_count(5)
    posts.filter(has_text='Summary of cooking-blog').locator('summary').click()
    expect(posts.get_by_role('button', name='Save summary')).to_be_visible()
    # Saving happens in the list itself, says so, and leaves the list ready for the next one.
    posts.get_by_role('button', name='Save summary').click()
    expect(main.get_by_role('status')).to_contain_text('Summary saved.')
    expect(posts).to_have_count(4)
    expect(posts).to_contain_text(['Waiting for you'] * 4)
    assert page.url.endswith('status=review'), page.url

    # Stopping asks first, and Cancel leaves everything as it was.
    main.locator('.dc-chips').get_by_text('All').click()
    stop = posts.get_by_role('button', name='Stop')
    stop.click()
    expect(dialog).to_contain_text('Stop this request?')
    dialog.get_by_role('button', name='Cancel').click()
    expect(stop).to_be_enabled()
    stop.click()
    dialog.get_by_role('button', name='Stop').click()
    expect(posts.get_by_role('button', name='Stopping…')).to_be_disabled()

    # An explanation opens with a tap and closes with Escape.
    bottom.get_by_text('Projects').click()
    expect(main.locator('h1')).to_have_text('Projects')
    main.locator('a.dc-act').filter(has_text='tools').click()
    expect(main.locator('h1')).to_have_text('tools')
    tab(page, 'Knowledge')
    main.get_by_role('button', name='Explain: Project summary').click()
    help_box = page.get_by_role('dialog', name='Project summary')
    expect(help_box).to_contain_text('Can it be undone?')
    page.keyboard.press('Escape')
    expect(help_box).to_be_hidden()

    # What is typed survives an idea and leaving the page. Sending clears it.
    tab(page, 'Overview')
    text = main.get_by_role('textbox', name='Request')
    text.fill('Look only at the payments folder.')
    main.get_by_role('button', name='Find bugs').click()
    assert text.input_value().startswith('Look only at the payments folder.\n\nFind likely bugs')
    bottom.get_by_text('Agents').click()
    expect(main.locator('h1')).to_have_text('Agents')
    page.go_back()
    expect(text).to_have_value(re.compile('^Look only'))
    main.get_by_role('button', name='Send request').dblclick()
    expect(main.locator('h1')).to_have_text('Look only at the payments folder.')
    expect(main.get_by_role('button', name='Stop')).to_be_visible()
    page.go_back()
    expect(main.get_by_text('See current work')).to_be_visible()

    # What changes on the server appears by itself.
    page.goto(address + '/tasks/')
    page.evaluate('window.sameDocument = true')
    other = visitor(browser, address, session, errors)
    other.goto(address + '/tasks/')
    waiting = posts.filter(has_text='Look only')
    expect(waiting).to_contain_text('Queued')
    other.locator('.dc-post').filter(has_text='Look only').get_by_role('button', name='Stop').click()
    other.locator('#dc-detail-dialog').get_by_role('button', name='Stop').click()
    expect(waiting).to_contain_text('Stopped', timeout=9000)

    # Search, theme and menu.
    page.get_by_role('button', name='Search').first.click()
    dialog.locator('input').fill('likely bugs')
    page.keyboard.press('Enter')
    expect(posts.first).to_contain_text('tools')
    page.locator('[data-dc-theme-toggle]').click()
    expect(page.locator('html')).to_have_attribute('data-dc-theme', 'dark')
    page.locator('.dc-mobile-menu summary').click()
    expect(page.locator('.dc-mobile-nav').get_by_role('button', name='Sign out')).to_be_visible()
    page.keyboard.press('Escape')
    assert page.evaluate('window.sameDocument === true'), 'Unexpected page reload'

    # Without a connection nothing is lost and the page says so.
    bottom.get_by_text('Settings').click()
    expect(main.locator('h1')).to_have_text('Settings')
    page.context.set_offline(True)
    bottom.get_by_text('Agents').click()
    expect(main.get_by_role('alert')).to_contain_text('could not be loaded')
    expect(main.locator('h1')).to_have_text('Settings')
    page.context.set_offline(False)

    # When the session ends the next tap goes to the sign-in page.
    page.context.clear_cookies()
    bottom.get_by_text('Agents').click()
    page.wait_for_url('**/login/**')
    assert not errors, errors
    print('Office journey passed')


def check_team(browser, address, session):
    """Give a project its own agents, let a suggestion pick one, and hold the work at the owner's maximum."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    main = page.locator('#main-content')
    page.goto(address + '/runners/projects/3/')
    page.evaluate('window.sameDocument = true')
    team, chosen = main.locator('#team'), main.locator('#agent option:checked')
    expect(chosen).to_contain_text('Bruno')
    tab(page, 'Team')
    team.get_by_text('Add from a template').click()
    for name in ('Explorer', 'Planner', 'Reviewer', 'Security'):
        team.locator('.rn-choices label').filter(has=page.get_by_text(name, exact=True)).locator('input').check()
    team.get_by_label('Account').select_option(label='personal · Claude')
    team.get_by_role('button', name='Add to the team').click()
    expect(main.get_by_role('status')).to_contain_text('Explorer, Planner, Reviewer, Security')
    expect(team.locator('.dc-act')).to_have_count(7)
    expect(team.locator('.dc-act').filter(has_text='Security')).to_contain_text('opus · high effort')

    # A suggestion brings its own agent, but never changes one the person picked.
    tab(page, 'Overview')
    main.get_by_role('button', name='Security', exact=True).click()
    expect(chosen).to_contain_text('Security')
    main.get_by_role('button', name='Explain it').click()
    expect(chosen).to_contain_text('Explorer')
    main.locator('#agent').select_option(label='Ana · Claude sonnet')
    main.get_by_role('button', name='Find bugs').click()
    expect(chosen).to_contain_text('Ana')

    # Above the maximum the request is kept and says when it starts. Raising the maximum releases it.
    def maximum(value):
        page.locator('.dc-bottom-nav').get_by_text('Settings').click()
        tab(page, 'Accounts')
        block = main.locator('#accounts .rn-block').filter(has=page.get_by_text('personal', exact=True))
        block.get_by_label('Max 5 h %').fill(value)
        block.get_by_role('button', name='Save').click()
        expect(main.get_by_role('status')).to_contain_text(f'5 hours {value}%')
    main.get_by_role('button', name='Send request').click()
    expect(main.locator('#thread')).to_contain_text('Starting in a few seconds')
    request = page.url
    maximum('30')
    page.goto(request)
    page.evaluate('window.sameDocument = true')
    expect(main.locator('#thread')).to_contain_text('has used 32% of the 5 hours and your maximum is 30%')
    page.locator('.dc-bottom-nav').get_by_text('Dashboard').click()
    expect(main.locator('#attention')).to_contain_text('Requests for personal are waiting')
    expect(main.locator('#usage')).to_contain_text('Your maximum: 30%')
    maximum('90')
    page.goto(request)
    expect(main.locator('#thread')).to_contain_text('Starting in a few seconds')
    # Who uses each account, and giving its agents to another one.
    page.locator('.dc-bottom-nav').get_by_text('Settings').click()
    tab(page, 'Accounts')
    block = main.locator('#accounts .rn-block').filter(has=page.get_by_text('chat', exact=True))
    expect(block.locator('.rn-used')).to_contain_text('Bruno')
    block.get_by_text('Move agents to another account').click()
    block.get_by_label('New account').select_option(label='personal · Claude')
    for width in (320, 390, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        main.locator('#accounts').screenshot(path=EVIDENCE / f'accounts-{width}.png')
    page.set_viewport_size({'width': 390, 'height': 844})
    block.get_by_role('button', name='Move', exact=True).click()
    expect(main.get_by_role('status')).to_contain_text('Now on the personal account: ')
    expect(block.locator('.rn-used')).to_contain_text('None yet')
    check_turns(page, main, address)
    assert not errors, errors
    print('Team, limits and turns passed')


def check_turns(page, main, address):
    """Read a note, let the next agent go on, and send a request to several agents in a usual order."""
    page.goto(address)
    page.evaluate('window.sameDocument = true')
    main.locator('#attention').get_by_role('link', name='Read and decide').click()
    thread, details = main.locator('#thread'), main.locator('#details')
    expect(thread).to_contain_text('compresses every file again')
    expect(details).to_contain_text('NextAna')
    page.screenshot(path=EVIDENCE / 'relay-waiting.png', full_page=True)
    main.get_by_role('button', name='End here').click()
    page.locator('#dc-detail-dialog').get_by_role('button', name='End here').click()
    expect(thread).to_contain_text('You ended it here')

    page.goto(address + '/runners/projects/3/')
    page.evaluate('window.sameDocument = true')
    main.get_by_role('textbox', name='Request').fill('Which parts are risky?')
    main.get_by_text('Use several agents in turns').click()
    picked = main.locator('#turns select[name^=step] option:checked')
    main.get_by_role('button', name='Find bugs and plan fixes').click()
    expect(picked).to_contain_text(['Reviewer', 'Planner', 'Nobody', 'Nobody'])
    main.get_by_role('button', name='Understand and plan').click()
    expect(picked).to_contain_text(['Explorer', 'Planner', 'Nobody', 'Nobody'])
    main.get_by_label('Most tokens in total').select_option(label='50k')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=EVIDENCE / 'relay-form.png', full_page=True)
    main.get_by_role('button', name='Send to these agents').click()
    expect(details).to_contain_text('0 of 50k tokens used')
    expect(details).to_contain_text('Working nowExplorer')
    page.screenshot(path=EVIDENCE / 'relay-running.png', full_page=True)
    main.get_by_role('button', name='Stop').click()
    page.locator('#dc-detail-dialog').get_by_role('button', name='Stop').click()
    main.get_by_role('button', name='Try again with Explorer').click()
    expect(details).to_contain_text('Working nowExplorer')
    page.locator('.dc-bottom-nav').get_by_text('Work').click()
    expect(main.locator('.dc-post').filter(has_text='Which parts are risky?')).to_have_count(1)
    assert page.evaluate('window.sameDocument'), 'The page was loaded again'


def check_desk(browser, address, session):
    """Talk to the project manager, answer a question, change a plan, approve it and set up another project."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    main, dialog = page.locator('#main-content'), page.locator('#dc-detail-dialog')
    page.goto(address)
    page.evaluate('window.sameDocument = true')

    def photo(name):
        for width in (320, 390, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (name, width)
            page.screenshot(path=EVIDENCE / f'{name}-{width}.png', full_page=True)
        page.set_viewport_size({'width': 390, 'height': 844})
    # A question is answered with one tap, and its answer stays in the notebook.
    main.locator('#attention').get_by_role('link', name='Development asks you').click()
    expect(main.locator('#decide')).to_contain_text('What it would do: Keep them on the device')
    photo('question')
    main.get_by_role('button', name='No, keep them on the device').click()
    thread, details, box = main.locator('#thread'), main.locator('#details'), main.get_by_label('Your message')
    expect(thread.locator('.rn-mine').last).to_contain_text('No, keep them on the device')
    expect(details).to_contain_text('Working nowDevelopment')
    box.fill('Up to fifty recipes')
    main.locator('#reply').get_by_role('button', name='Send').click()
    expect(thread.locator('.rn-mine').last).to_contain_text('Not read yet')
    expect(box).to_have_value('')
    photo('comments')
    project = main.get_by_role('navigation').get_by_role('link', name='cooking-blog').or_(page.get_by_role('link', name='cooking-blog')).first
    project.click()
    tab(page, 'Knowledge')
    expect(main.locator('#notebook')).to_contain_text('No, keep them on the device')
    tab(page, 'Overview')
    expect(main.locator('#talk')).to_contain_text('See current work')
    photo('manager')

    # Another plan: the department thinks again with what the owner said.
    main.get_by_text('Ask for something different').click()
    main.get_by_label('What should change').fill('Without the reviewer')
    main.locator('[id^=plan-]').get_by_role('button', name='Send').click()
    expect(thread.locator('.rn-mine').last).to_contain_text('Without the reviewer')
    expect(details).to_contain_text('Working nowDevelopment')
    page.go_back()
    expect(main.locator('[id^=plan-]')).to_have_count(0)

    # The board: what is going on, the goals and their criteria, marked with one tap.
    page.goto(address + '/runners/goals/')
    page.evaluate('window.sameDocument = true')
    expect(main.locator('#board')).to_contain_text('is about to start')
    photo('goals')
    main.get_by_role('link', name='Readers come back every week').click()
    criterion = main.get_by_role('button', name='They can stop it with one tap', exact=True)
    expect(criterion).to_have_attribute('aria-pressed', 'false')
    criterion.click()
    expect(criterion).to_have_attribute('aria-pressed', 'true')
    expect(main.locator('#criteria')).to_contain_text('2 of 3')
    photo('goal')
    page.locator('.dc-bottom-nav').get_by_text('Dashboard').click()
    page.locator('.dc-tile').filter(has=page.get_by_text('Questions', exact=True)).click()
    photo('questions')
    main.get_by_role('button', name='Only in English').click()
    expect(main.get_by_role('button', name='Only in English')).to_have_count(0)  # Saved before looking for it.
    tab(page, 'Answered')
    expect(main.get_by_text('You: Only in English')).to_be_visible()
    page.goto(address + '/runners/projects/2/')
    page.evaluate('window.sameDocument = true')

    # An answer with a table and code never widens the page, and its table scrolls inside.
    main.locator('#work').get_by_text('Which pages of the blog').click()
    expect(thread.locator('td').first).to_have_text('Home')
    expect(thread.locator('pre code')).to_contain_text('select_related("author")')
    photo('answer')

    # The branches of the project, with their lines, and the way back to it.
    page.go_back()
    tab(page, 'History')
    expect(main.locator('h1')).to_have_text('cooking-blog')
    expect(main.locator('.rn-commits li')).to_have_count(9)
    main.get_by_text('Included in another branch (1)').click()
    expect(main.locator('#inside')).to_contain_text('all of it is in weekly-email')
    photo('history')

    # One button gives a project its manager and its department.
    page.goto(address + '/runners/projects/3/')
    page.evaluate('window.sameDocument = true')
    main.locator('#set-up').get_by_label('Account').select_option(label='personal · Claude')
    main.get_by_role('button', name='Set it up').click()
    expect(main.get_by_role('status')).to_contain_text('tools now has: Project manager, Development.')
    tab(page, 'Team')
    expect(main.locator('#departments .dc-act')).to_have_count(2)
    main.get_by_label('Most tokens per request').select_option(label='50k')
    main.get_by_label('Ask me before hiring').uncheck()
    main.locator('#limits').get_by_role('button', name='Save').click()
    expect(main.get_by_role('status')).to_contain_text('up to 50,000 tokens per request, hires without asking')
    tab(page, 'Overview')
    main.get_by_label('What do you need?').fill('Why is the backup slow?')
    main.locator('#talk').get_by_role('button', name='Send', exact=True).click()
    expect(details).to_contain_text('0 of 50k tokens used')
    expect(details).to_contain_text('Working nowProject manager')
    main.get_by_role('button', name='Stop').click()
    dialog.get_by_role('button', name='Stop').click()
    expect(thread).to_contain_text('You stopped it here')
    expect(main.get_by_role('button', name='Try again with Project manager')).to_be_visible()
    assert page.evaluate('window.sameDocument'), 'The page was loaded again'
    assert not errors, errors
    print('Project manager journey passed')


def check_threads(browser, address, session):
    """Go on with a thread: a picture, who answers, a note that wakes nobody and the same box beside the list."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    main, dialog = page.locator('#main-content'), page.locator('#dc-detail-dialog')
    thread, box, mine = main.locator('#thread'), main.get_by_label('Your message'), main.locator('#thread .rn-mine')
    page.goto(address + '/conversations/')
    page.evaluate('window.sameDocument = true')
    main.locator('.rn-item').filter(has_text='Adding a recipe').click()
    expect(thread.locator('.rn-shown img')).to_have_count(1)
    assert page.evaluate("document.querySelector('.rn-shown img').decode().then(() => true)")
    expect(mine).to_have_count(3)
    # It opens where the new part begins, with the earlier messages above.
    assert page.evaluate("Math.abs(document.getElementById('last').getBoundingClientRect().top) < 400 && scrollY > 300")
    main.get_by_role('link', name='Details').click()
    expect(main.locator('#details')).to_contain_text('Last to workDevelopment')

    # Two pictures: one is taken out before sending. A large one leaves this browser already small.
    large = page.evaluate("""async () => { const made = Object.assign(document.createElement('canvas'), {width: 3200, height: 1600});
        made.getContext('2d').fillRect(0, 0, 3200, 1600); return (await new Promise(done => made.toBlob(done, 'image/png'))).arrayBuffer().then(data => [...new Uint8Array(data)]); }""")
    attach = main.locator('#reply input[type=file]')
    attach.set_input_files([{'name': name, 'mimeType': 'image/png', 'buffer': bytes(large)} for name in ('one.png', 'two.png')])
    previews = main.locator('#reply [data-previews] button')
    expect(previews).to_have_count(2)
    previews.first.click()
    expect(previews).to_have_count(1)
    box.fill('@Reviewer and like this?')
    for width in (320, 390, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), ('thread', width)
        page.screenshot(path=EVIDENCE / f'thread-{width}.png', full_page=True)
    page.set_viewport_size({'width': 390, 'height': 844})
    with page.expect_request('**/reply/') as sent:
        main.locator('#reply').get_by_role('button', name='Send').click()
    assert len(sent.value.post_data_buffer or b'') < 400_000
    expect(mine).to_have_count(4)
    expect(mine.last.locator('img')).to_have_count(1)
    assert page.evaluate("[...document.querySelectorAll('.rn-shown img')].at(-1).decode().then(() => [...document.querySelectorAll('.rn-shown img')].at(-1).naturalWidth)") == 1568
    expect(main.locator('#details')).to_contain_text('Working nowReviewer')
    expect(previews).to_have_count(0)
    expect(box).to_have_value('')
    expect(box).to_be_in_viewport()
    main.get_by_role('button', name='Stop').click()
    dialog.get_by_role('button', name='Stop').click()
    expect(thread).to_contain_text('You stopped it here')
    # A note wakes nobody.
    box.fill('The printer also uses that form.')
    main.get_by_label('Who answers').select_option(label='Nobody, just a note')
    main.locator('#reply').get_by_role('button', name='Send').click()
    expect(mine).to_have_count(5)
    expect(main.locator('#details')).to_contain_text('Last to workReviewer')

    # The same box beside the list, on a computer. A pasted picture goes with the message, and a draft survives other threads.
    page.set_viewport_size({'width': 1280, 'height': 844})
    page.goto(address + '/conversations/')
    page.evaluate('window.sameDocument = true')
    main.locator('.rn-item').filter(has_text='Which pages of the blog').click()
    expect(mine).to_have_count(1)
    box.fill('And on a phone?')
    main.locator('.rn-item').filter(has_text='Adding a recipe').click()
    expect(mine).to_have_count(5)
    expect(box).to_have_value('')
    main.locator('.rn-item').filter(has_text='Which pages of the blog').click()
    expect(box).to_have_value('And on a phone?')
    page.evaluate("""data => { const files = new DataTransfer(); files.items.add(new File([new Uint8Array(data)], 'image.png', {type: 'image/png'}));
        document.querySelector('#reply textarea').dispatchEvent(new ClipboardEvent('paste', {clipboardData: files, bubbles: true, cancelable: true})); }""", large)
    expect(previews).to_have_count(1)
    main.locator('#reply').get_by_role('button', name='Send').click()
    expect(mine).to_have_count(2)
    expect(mine.last.locator('img')).to_have_count(1)
    expect(thread).to_contain_text('Starting in a few seconds')
    expect(main.locator('.rn-item').first).to_contain_text('Which pages of the blog')
    assert '/conversations/?open=' in page.url, page.url
    expect(box).to_be_in_viewport()
    assert page.evaluate('window.sameDocument'), 'The page was loaded again'
    assert not errors, errors
    print('Threads passed')


def check_alerts(browser, address, session):
    """A notice reaches the browser: it is shown, the open page plays its sound and tapping leads to the request."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True, permissions=['notifications'])
    page.goto(address + '/runners/settings/?tab=alerts')
    main = page.locator('#main-content')
    expect(main.locator('[data-alerts-state]')).to_have_text('Off in this browser.')
    expect(main.get_by_role('button', name='Turn on in this browser')).to_be_visible()
    # Sounds: each one makes its notes, and the choice is kept.
    page.evaluate("""() => { window.notes = []; const start = OscillatorNode.prototype.start;
        OscillatorNode.prototype.start = function(at) { window.notes.push(Math.round(this.frequency.value)); return start.call(this, at); }; }""")
    main.get_by_label('Sound of shop', exact=True).select_option('Bell')
    main.get_by_role('button', name='Listen to the sound of shop').click()
    assert page.evaluate('window.notes') == [1047, 2093], page.evaluate('window.notes')
    main.locator('.rn-tones').get_by_role('button', name='Save').click()
    expect(main.get_by_role('status')).to_have_text('Notifications saved.')
    expect(main.get_by_label('Sound of shop', exact=True)).to_have_value('bell')
    # The browser's service cannot be used from here, so the notice is delivered by the browser's own tools.
    page.evaluate("navigator.serviceWorker.register('/sw.js').then(() => navigator.serviceWorker.ready).then(() => 1)")
    tools, found = page.context.new_cdp_session(page), []
    tools.on('ServiceWorker.workerRegistrationUpdated', lambda event: found.extend(event['registrations']))
    tools.send('ServiceWorker.enable')
    page.wait_for_function('() => navigator.serviceWorker.controller')
    for _ in range(50):  # The tools name it a moment later than the page.
        if found:
            break
        page.wait_for_timeout(100)
    page.evaluate('window.notes = []')
    notice = {'title': 'shop', 'body': 'It needs your answer to go on.', 'url': '/runners/projects/2/', 'tag': 'project-1', 'tone': 'two',
              'icon': '/static/runners/icon-512.png'}
    tools.send('ServiceWorker.deliverPushMessage', {'origin': address, 'registrationId': found[0]['registrationId'], 'data': json.dumps(notice)})
    page.wait_for_function('() => window.notes.length === 2')
    # The sound comes a moment before the notice.
    shown = page.evaluate("""async () => { const own = await navigator.serviceWorker.ready;
        for (let tries = 0; tries < 50 && !(await own.getNotifications()).length; tries++) await new Promise(next => setTimeout(next, 100));
        return (await own.getNotifications()).map(item => [item.title, item.body, item.silent, item.data.url, new URL(item.icon).pathname]); }""")
    assert shown == [['shop', 'It needs your answer to go on.', True, '/runners/projects/2/', notice['icon']]], shown
    page.evaluate("navigator.serviceWorker.dispatchEvent(new MessageEvent('message', {data: {office: 'open', url: location.origin + '/runners/projects/2/'}}))")
    expect(page.locator('h1')).to_have_text('cooking-blog')
    assert not errors, errors
    print('Notifications passed')


def check_spending(browser, address, session):
    """See where a month of work went, on a phone and on a computer, and say that an answer was useful."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    main = page.locator('#main-content')
    page.goto(address)
    tile = page.locator('.dc-tile').filter(has=page.get_by_text('Spending', exact=True))
    expect(tile).to_contain_text('in 7 days')
    tile.click()
    expect(main.locator('h1')).to_have_text('Spending')
    columns, reading = main.locator('.rn-columns li'), main.locator('.rn-read')
    expect(columns).to_have_count(30)

    def shown():
        return [number for number in range(columns.count()) if reading.nth(number).evaluate('e => getComputedStyle(e).opacity') == '1']
    # The last day is read until another one is touched.
    assert shown() == [29], shown()
    columns.nth(20).tap()
    assert shown() == [20], shown()
    # What a column says is what its table says.
    total, day = reading.nth(20).locator('strong').inner_text(), reading.nth(20).locator('em').inner_text()
    main.get_by_text('See it as a table').click()
    expect(main.locator('#days tbody tr').filter(has_text=day)).to_contain_text(total)
    main.get_by_role('link', name='3 months').click()
    expect(main.locator('#days h2')).to_have_text('Week by week')
    # The period stays when the project changes, and the other way round.
    main.locator('#project-scope').select_option(label='tools')
    expect(main.locator('#projects')).to_have_count(0)
    expect(main.locator('.rn-periods [aria-current]')).to_have_text('3 months')
    main.get_by_role('link', name='7 days').click()
    expect(main.locator('#project-scope option:checked')).to_have_text('tools')
    expect(columns).to_have_count(7)
    # Each tab keeps the period and the project.
    tab(page, 'Compare')
    expect(main.locator('.rn-periods [aria-current]')).to_have_text('7 days')
    expect(main.locator('#project-scope option:checked')).to_have_text('tools')
    tab(page, 'Subscriptions')
    expect(main.locator('#side')).to_contain_text('personal')
    expect(main.locator('#side')).to_contain_text('$100')
    expect(main.get_by_text('1% of 5 hours buys D$').first).to_be_visible()
    expect(main.get_by_text(re.compile(r'It gives \d+% less')).first).to_be_visible()  # The sample had better weeks two months ago.
    for part in ('models', 'subscriptions'):
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            page.goto(f'{address}/runners/spending/?tab={part}')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (part, width)
            page.screenshot(path=EVIDENCE / f'spending-{part}-{width}.png', full_page=True)
    page.goto(address + '/runners/spending/')
    main.locator('#project-scope').select_option(index=0)
    for name in ('personal', 'chat', 'studio'):  # Two of them are ChatGPT, and each one has its own figures.
        expect(main.locator('#accounts strong').get_by_text(name, exact=True)).to_have_count(1)
    # The subscriptions fit at every width: a table on a computer, cards on a phone. Nothing hides on the right.
    page.goto(address + '/runners/spending/?tab=subscriptions')
    for width in (320, 390, 768, 861, 1024, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert main.locator('#side').evaluate('''panel => { const edge = panel.getBoundingClientRect().right;
            return [...panel.querySelectorAll('td, th')].filter(cell => cell.closest('tbody')).every(cell => cell.getBoundingClientRect().right <= edge + 1 && cell.scrollWidth <= cell.clientWidth + 1) }'''), width
    page.set_viewport_size({'width': 390, 'height': 844})
    # A project gets a weekly budget, uses it up, and gets a bit more for this week only.
    page.goto(address + '/runners/spending/')
    main.locator('#weeks a').filter(has_text='shop').click()
    budget = main.locator('#budget')
    expect(budget.locator('progress')).to_be_visible()
    budget.get_by_text('Change the weekly budget').click()
    budget.get_by_label('Each week, D$').fill('10')
    budget.get_by_role('button', name='Save').click()
    expect(budget).to_contain_text('Used up')
    budget.get_by_label('Extra this week').fill('5M')
    budget.get_by_role('button', name='Add', exact=True).click()
    expect(budget).to_contain_text('of it only for this week')
    expect(budget).not_to_contain_text('Used up')
    budget.get_by_role('button', name='Take back D$5.0M').click()
    expect(budget).to_contain_text('Used up')
    page.goto(address + '/runners/spending/')
    for theme in ('light', 'dark'):
        page.evaluate(f"document.documentElement.dataset.dcTheme = '{theme}'")
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (theme, width)
            page.screenshot(path=EVIDENCE / f'spending-{theme}-{width}.png', full_page=True)
    # Dates stay inside the chart and never touch each other.
    for period in (7, 30, 90):
        page.goto(f'{address}/runners/spending/?period={period}')
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('''() => {
                const labels = [...document.querySelectorAll('.rn-when')].filter(day => day.textContent.trim()).map(day => {
                    const text = document.createRange(); text.selectNodeContents(day); return text.getBoundingClientRect() });
                const edge = document.querySelector('.rn-columns').getBoundingClientRect().right;
                return labels.length > 2 && labels.every((label, number) => label.right <= (labels[number + 1]?.left - 4 || edge + 1)) }'''), (period, width)
    # One tap says whether an answer was worth it, and the same tap takes it back.
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(address + '/tasks/?q=who+can+sign+in')
    main.locator('.dc-post-main').click()
    yes = main.get_by_role('button', name='Yes', exact=True)
    yes.click()
    expect(yes).to_have_attribute('aria-pressed', 'true')
    yes.click()
    expect(yes).to_have_attribute('aria-pressed', 'false')
    assert not errors, errors
    print('Spending passed')


def check_layout(browser, address, session):
    """A computer uses its width: menus and details beside the work. A phone shows one thing at a time."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    main = page.locator('#main-content')

    def beside(left, right):
        one, two = main.locator(left).first.bounding_box(), main.locator(right).first.bounding_box()
        return one['x'] + one['width'] <= two['x'] and two['y'] < one['y'] + one['height']
    pairs = (('/runners/settings/', '.rn-tabs', '#servers'), ('/runners/projects/2/', '.rn-split > :first-child', 'aside'),
             ('/runners/agents/1/', '.rn-face-big', 'form'), ('/runners/questions/', '.rn-two > :first-child', '.rn-two > :nth-child(2)'),
             ('/conversations/', '#threads', '#reading'), ('/runners/decisions/', '#taken', '#write'))
    for path, left, right in pairs:
        page.goto(address + path)
        assert beside(left, right), (path, left, right)
    # Every part of the settings is one click away, and only that part is there.
    page.goto(address + '/runners/settings/')
    page.evaluate('window.sameDocument = true')
    for name, part in (('Projects', 'projects'), ('Accounts', 'accounts'), ('Notifications', 'alerts'), ('Copies', 'copies'), ('Changes', 'changes'), ('Servers', 'servers')):
        tab(page, name)
        expect(main.locator(f'#{part}')).to_be_visible()
        expect(main.locator('#servers, #projects, #accounts, #alerts, #copies, #changes')).to_have_count(1)
    # Reading one thread after another: the list keeps its place, its search and what is open.
    page.goto(address + '/conversations/')
    page.evaluate('window.sameDocument = true')
    expect(main.locator('.rn-item')).to_have_count(20)
    page.evaluate('window.scrollTo(0, 500)')
    row = main.locator('.rn-item').nth(12)
    words = row.locator('strong').inner_text()
    row.click()
    page.wait_for_url('**open=**')
    expect(main.locator('.rn-item[aria-current]')).to_have_count(1)
    expect(main.locator('#reading .rn-say').first).to_contain_text(words)
    assert page.evaluate('scrollY') == 500, page.evaluate('scrollY')
    main.locator('.dc-pages').get_by_role('link', name='Older').click()
    expect(main.locator('.dc-pages')).to_contain_text('21–40 of')
    main.get_by_role('searchbox', name='Search threads').fill('test of the cart')
    page.keyboard.press('Enter')
    page.wait_for_url('**q=test**')
    expect(main.locator('#reading')).to_contain_text('Why does the test of the cart fail?')
    main.get_by_role('link', name='Clear').click()
    expect(main.get_by_role('searchbox', name='Search threads')).to_have_value('')
    assert page.evaluate('window.sameDocument'), 'The page was loaded again'

    page.set_viewport_size({'width': 390, 'height': 844})
    for path, left, right in pairs:
        page.goto(address + path)
        if main.locator(right).first.is_visible():
            assert not beside(left, right), ('phone', path)
    page.goto(address + '/conversations/')
    expect(main.locator('#reading')).to_be_hidden()
    main.locator('.rn-item').nth(3).click()
    expect(main.locator('#reading')).to_be_visible()
    expect(main.locator('#threads')).to_be_hidden()
    assert page.evaluate('scrollY') == 0
    main.get_by_role('link', name='← All').click()
    expect(main.locator('#threads')).to_be_visible()
    # What waits for the owner is reviewed one after another.
    page.goto(address + '/tasks/?status=review')
    main.locator('.dc-post').filter(has_text='Let readers save').locator('.dc-post-main').click()
    following = main.get_by_role('link', name='Next to review')
    expect(following).to_be_visible()
    before = page.url
    following.click()
    page.wait_for_url(lambda url: url != before)
    assert not errors, errors
    print('Layout passed')


def check_undo(browser, address, session):
    """Going back: the files first, then the decision, and never without the phone code."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    main = page.locator('#main-content')
    for width in (1280, 390):
        page.set_viewport_size({'width': width, 'height': 844})
        page.goto(address + '/runners/projects/2/history/')
        edge = max(main.locator('.rn-graph').nth(number).evaluate('e => e.getBoundingClientRect().right') for number in range(3))
        for day in main.locator('.rn-commits .rn-day').all():
            box = day.bounding_box()
            assert box['x'] >= edge and box['width'] > 60, (width, 'A day is drawn over the branches', box, edge)
    main.locator('#going').get_by_role('link').click()
    expect(page.locator('h1')).to_have_text('Undo: Write the email template')
    first = main.locator('#file-1')
    expect(first.locator('pre')).to_be_hidden()
    first.locator('summary').click()
    expect(first.locator('.rn-cut').first).to_contain_text('Recipes of the week')
    expect(main.locator('#decide')).to_contain_text('yours stays only in that branch')
    expect(main.get_by_role('button', name='Undo it')).to_be_disabled()
    main.get_by_role('button', name='Leave it as it is').click()
    page.wait_for_url('**/history/')
    expect(main.locator('#going')).to_have_count(0)
    main.get_by_role('link', name='Collect the recipes of the week').click()
    expect(main.locator('#one')).to_contain_text('keeps the 2 changes that came after')
    main.locator('#point').get_by_role('button', name='See what would change').click()
    expect(page.locator('h1')).to_have_text('Return to: Collect the recipes of the week')
    expect(main.locator('#undo')).to_contain_text('Waiting for the server')
    assert not errors, errors
    print('Going back passed')


def check_send(browser, address, session):
    """Sending to GitHub: what would go out, what looks like a password, and never without the phone code."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    main = page.locator('#main-content')

    def server(path, **body):
        answer = page.request.post(f'{address}/runner/v1/{path}/', data=body, headers={'Authorization': f'Bearer {TOKEN}'})
        assert answer.ok, (path, answer.status, answer.text())
        return answer.json()

    def shot(name):
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (name, width)
            page.screenshot(path=EVIDENCE / f'{name}-{width}.png', full_page=True)
    page.goto(address + '/runners/projects/2/history/')
    expect(main.locator('#github')).to_contain_text('1 change of weekly-email is only on your server')
    shot('send-history')
    main.locator('#github').get_by_role('button', name='See what would go out').click()
    expect(page.locator('h1')).to_have_text('Send to GitHub')
    expect(main.locator('#send')).to_contain_text('Waiting for the server')
    order = server('claim')['send']
    assert (order['project'], order['do'], order['repo']) == ('code/cooking-blog', False, ''), order
    found = {'path': 'blog/settings.py', 'line': 31, 'what': 'a password or a key in the text', 'sure': False, 'now': True}
    seen = {'mark': 'e' * 64, 'repo': 'sample/cooking-blog', 'private': False, 'branch': 'weekly-email', 'fresh': True, 'count': 2, 'runs': True, 'sure': False, 'hidden': 0, 'more': 0, 'passed': [{'path': 'notes/readers.csv'}], 'passed_more': 0,
            'found': [found, {**found, 'path': 'deploy/old.env', 'line': 0, 'now': False}],
            'commits': [{'id': 'a9' * 20, 'author': 'Sam', 'subject': 'Send the email on Fridays'}, {'id': 'a8' * 20, 'author': 'Sam', 'subject': 'Write the email template'}],
            'files': [{'path': 'blog/emails/weekly.html', 'state': 'changed', 'added': 2, 'removed': 1, 'binary': False, 'patch': '@@ -1,2 +1,3 @@\n <h1>\n-Recipes\n+Recipes of the week\n+</h1>\n'},
                      {'path': 'blog/settings.py', 'state': 'changed', 'added': 1, 'removed': 0, 'binary': False, 'patch': '@@ -30 +31 @@\n+EMAIL_PASSWORD = "••••••••"\n'}]}
    server('sends', id=order['id'], do=False, seen=seen)
    expect(main.locator('#found')).to_contain_text('blog/settings.py, line 31', timeout=15000)  # The page finds out by itself.
    expect(main.locator('#decide')).to_contain_text('That repository is public')
    send = main.get_by_role('button', name='Send 2 changes')
    expect(send).to_be_disabled()
    expect(main).to_contain_text('To send it, type the code')
    expect(main.locator('#passed')).to_contain_text('notes/readers.csv')
    main.locator('#file-2 summary').click()
    expect(main.locator('#file-2 .rn-add')).to_contain_text('••••')
    shot('send')
    main.get_by_role('button', name='Do not send').click()
    page.wait_for_url('**/history/')
    main.locator('#github').get_by_role('button', name='See what would go out').click()
    expect(main.locator('#send')).to_contain_text('Waiting for the server')
    server('sends', id=server('claim')['send']['id'], do=False, seen={**seen, 'sure': True, 'found': [{**found, 'what': 'a key of Amazon', 'sure': True}]})
    expect(main.locator('#found')).to_contain_text('There is a key in it', timeout=15000)
    expect(main.get_by_role('button', name='Send 2')).to_have_count(0)
    shot('send-key')
    for path, name, words in (('/runners/projects/new/', 'send-new', 'sample/newsletter'), ('/runners/settings/', 'send-settings', '2 repositories')):
        page.goto(address + path)
        expect(main).to_contain_text(words)
        shot(name)
    assert not errors, errors
    print('Sending to GitHub passed')


def check_files(browser, address, session):
    """The files of a project: folders, a search, a document, code and a picture. Each thing arrives by itself."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=address)
    main = page.locator('#main-content')

    def server(path, **body):
        answer = page.request.post(f'{address}/runner/v1/{path}/', data=body, headers={'Authorization': f'Bearer {TOKEN}'})
        assert answer.ok, (path, answer.status, answer.text())
        return answer.json()

    def read(path, **body):
        if path:
            expect(main.locator('#files')).to_contain_text('Reading it on home')
        order = server('claim')['read']
        assert (order['project'], order['path']) == ('code/cooking-blog', path), order
        server('files', id=order['id'], commit='a9' * 20, **body)

    def shot(name):
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (name, width)
            for link in main.locator('.rn-tabs a > span').all():
                assert link.evaluate('e => { const range = document.createRange(); range.selectNodeContents(e.firstChild); const word = range.getBoundingClientRect(), box = e.parentNode.getBoundingClientRect(); return word.left >= box.left && word.right <= box.right; }'), (name, width, link.inner_text(), 'does not fit in its tab')
            page.screenshot(path=EVIDENCE / f'{name}-{width}.png', full_page=True)
    text = {'kind': 'text', 'cut': False, 'hidden': False}
    page.goto(address + '/runners/projects/2/')
    page.evaluate('window.sameDocument = true')
    tab(page, 'Files')
    expect(main.locator('#files')).to_contain_text('Asking home for the files')
    shot('files-asking')
    read('', left=0, files=[[path, size, kind] for path, size, kind in (
        ('.env.production', 412, 'kept'), ('.gitignore', 61, ''), ('README.md', 1480, ''), ('blog/__init__.py', 0, ''), ('blog/emails/weekly.html', 2210, ''), ('blog/models.py', 5320, ''),
        ('blog/settings.py', 3104, ''), ('blog/static/logo.png', 20480, ''), ('blog/urls.py', 640, ''), ('blog/views.py', 7420, ''), ('docs/architecture.md', 3900, ''), ('docs/how-to-publish.md', 2200, ''),
        ('manage.py', 667, ''), ('requirements.txt', 88, ''), ('tests/test_views.py', 4100, ''))])
    expect(main.locator('#list .rn-entry')).to_have_count(8, timeout=8000)  # The page finds out by itself.
    expect(main.locator('#list .rn-entry').first).to_contain_text('7 files')
    shot('files')
    main.locator('#list').get_by_role('link', name='README.md').click()
    expect(main.locator('#files')).to_contain_text('Reading it on home')
    read('README.md', size=1480, **{**text, 'text': '# Cooking blog\n\nRecipes, one each day, and an email with the best ones of the week.\n\n## Start it\n\n```\npython manage.py runserver\n```\n\n'
                                    '| Folder | What it holds |\n| --- | --- |\n| `blog` | The site and the emails |\n| `docs` | How it is made: [the parts](docs/architecture.md) |\n\n- Publish with [these steps](docs/how-to-publish.md)\n- Ask before changing the web address of a recipe\n'})
    expect(main.locator('.rn-document h3').first).to_have_text('Cooking blog', timeout=8000)
    shot('files-document')
    main.get_by_role('link', name='See the source').click()
    expect(main.locator('#source span').first).to_have_text('# Cooking blog')
    main.get_by_role('link', name='See it as a page').click()
    main.get_by_role('link', name='the parts').click()
    expect(main.locator('#files h2')).to_have_text('architecture.md')
    read('docs/architecture.md', size=20, **{**text, 'text': 'Three parts.'})
    expect(main.locator('.rn-document')).to_have_text('Three parts.', timeout=8000)
    main.locator('.rn-path').get_by_role('link', name='All files').click()
    main.locator('#list').get_by_role('link', name='blog').click()
    expect(main.locator('#list .rn-entry')).to_have_count(7)
    main.get_by_label('Find a file by its name').fill('sett')
    main.get_by_label('Find a file by its name').press('Enter')
    expect(main.locator('#files')).to_contain_text('1 file with “sett”')
    shot('files-search')
    main.locator('#list').get_by_role('link', name='settings.py').click()
    code = 'from pathlib import Path\n\nBASE = Path(__file__).parent\nEMAIL_PASSWORD = "••••••••"\n\n\ndef recipes_of(week, order="newest", most=7, include_drafts=False, authors=None):\n\treturn week.recipes.order_by(order)[:most]\n'
    read('blog/settings.py', size=3104, **{**text, 'text': code + 'LAST = 1\n' * 60, 'hidden': True})
    expect(main.locator('#source span')).to_have_count(68, timeout=8000)
    expect(main.locator('#files')).to_contain_text('covered what looks like a password')
    shot('files-code')
    page.emulate_media(color_scheme='dark')
    page.evaluate("document.documentElement.dataset.dcTheme = 'dark'")
    shot('files-dark')
    page.evaluate("delete document.documentElement.dataset.dcTheme")
    main.get_by_role('button', name='Copy').click()
    expect(main.get_by_role('button', name='Copied')).to_be_visible()
    assert page.evaluate('navigator.clipboard.readText()') == (code + 'LAST = 1\n' * 60).strip(), 'The copy is not the file'
    for path, words in (('.env.production', 'usually hold passwords'), ('gone.py', 'not in the last change')):
        page.goto(f'{address}/runners/projects/2/files/?at={path}')
        expect(main).to_contain_text(words)
    page.goto(f'{address}/runners/projects/2/files/?at=blog/static/logo.png')
    with open(ROOT / 'backend/runners/static/runners/icon-192.png', 'rb') as picture:
        read('blog/static/logo.png', size=20480, kind='picture', text='', cut=False, hidden=False, data=b64encode(picture.read()).decode())
    expect(main.locator('.rn-picture img')).to_be_visible(timeout=8000)
    assert main.locator('.rn-picture img').evaluate('async e => { await e.decode(); return e.naturalWidth; }') == 192
    shot('files-picture')
    main.get_by_role('link', name='Ask about it').click()
    expect(main.get_by_label('What do you need?')).to_have_value('About blog/static/logo.png: ')
    assert not errors, errors
    print('The files of a project passed')


def half():
    """What closes a key for the server of this journey. The other half stays here, as it does in a real one."""
    from dch_runner import keys
    SERVER.path.parent.mkdir(exist_ok=True)
    SERVER.word = keys.password(SERVER)
    return keys.seal(SERVER)


def check_keys(browser, address, session):
    """A real key is closed in the browser, and only the server can open it. Then a change is checked with it."""
    from dch_runner import keys
    errors, sent = [], []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    page.on('request', lambda request: sent.append(request.post_data or '') if request.method == 'POST' else None)
    main = page.locator('#main-content')
    real = '-----BEGIN SAMPLE-----\n' + 'ñ4"/+ Zk83hQpLw92m' * 40 + '\n-----END SAMPLE-----'

    def server(path, **body):
        answer = page.request.post(f'{address}/runner/v1/{path}/', data=body, headers={'Authorization': f'Bearer {TOKEN}'})
        assert answer.ok, (path, answer.status, answer.text())
        return answer.json()

    def shot(name):
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (name, width)
            page.screenshot(path=EVIDENCE / f'{name}-{width}.png', full_page=True)

    def write(name, test, value='', hosts='', word=''):
        for label, words in (('Name', name), ('Test value, for agents and tests', test), ('Real key, if it has one', value), ('The real key may only go to', hosts), ('Keys password', word)):
            main.locator('#write').get_by_label(label, exact=True).fill(words)
        main.locator('#write').get_by_role('button', name='Save').click()
    page.goto(address + '/runners/projects/2/?tab=team')
    page.evaluate('window.sameDocument = true')
    shot('keys-team')
    main.get_by_role('link', name='Keys and variables').click()
    expect(main.locator('#keys')).to_contain_text('Agents get an invented value')
    shot('keys-empty')
    write('SHOP_MODE', 'test')
    expect(main.locator('#keys')).to_contain_text('Agents use test')
    write('PAYMENTS_KEY', 'pay-test-1234', real)
    expect(main.locator('#write [data-wrong]')).to_contain_text('Type the keys password')
    write('PAYMENTS_KEY', 'pay-test-1234', real, 'api.example.com', 'abcd-efgh-jkmn-pqrs')
    expect(main.locator('#write [data-wrong]')).to_contain_text('not the keys password')
    write('PAYMENTS_KEY', 'pay-test-1234', 'short', word=SERVER.word)
    expect(main.locator('#write [data-wrong]')).to_contain_text('between 8 and 4000')
    write('PAYMENTS_KEY', 'pay-test-1234', real, 'not an address', SERVER.word)
    expect(main.locator('#write [data-wrong]')).to_contain_text('up to 5 addresses')
    write('PAYMENTS_KEY', 'pay-test-1234', real, 'https://api.example.com/v1/, pay.example.com:8443', SERVER.word.upper())
    expect(main.locator('#keys')).to_contain_text('on its way to home')
    shot('keys-sent')
    order = server('claim')['key']
    answer = keys.attend(SERVER, order)
    assert keys.values(SERVER, 'code/cooking-blog')['PAYMENTS_KEY'] == (real, ['api.example.com', 'pay.example.com:8443']), answer
    for piece in ('Zk83hQpLw92m', 'BEGIN SAMPLE', SERVER.word[:9], SERVER.word[:9].upper()):
        assert not [data for data in sent if piece in data], 'The key left the browser open'
    assert page.evaluate("[...document.querySelectorAll('input, textarea')].every(field => !field.value.includes('Zk83h'))")
    server('keys', id=order['id'], mark=order['mark'], **answer)
    expect(main.locator('#keys')).to_contain_text('Real key on home, for api.example.com, pay.example.com:8443', timeout=8000)  # The page finds out by itself.
    main.get_by_label('Command of the check').fill('python manage.py check_payments')
    main.locator('#check').get_by_role('button', name='Save').click()
    expect(main.locator('#check')).to_contain_text('It can only connect to api.example.com')
    main.get_by_label('What to check').select_option(label='Change: Show how long each recipe takes')
    shot('keys')
    page.emulate_media(color_scheme='dark')
    page.evaluate("document.documentElement.dataset.dcTheme = 'dark'")
    shot('keys-dark')
    page.evaluate("delete document.documentElement.dataset.dcTheme")
    main.get_by_role('button', name='Check it').click()
    expect(main.locator('#check [data-wrong]')).to_contain_text('Type the keys password')
    main.locator('#check').get_by_label('Keys password').fill(SERVER.word)
    main.get_by_role('button', name='Check it').click()
    asked = page.locator('#dc-detail-dialog')
    for words in ('Runs: python manage.py check_payments', 'On: Change: Show how long each recipe takes (bbbbbbbbbbbb)', 'PAYMENTS_KEY = pay-test-1234', 'SHOP_MODE = test', 'an agent wrote it'):
        expect(asked).to_contain_text(words)  # All that was signed.
    page.screenshot(path=EVIDENCE / 'keys-question.png')
    asked.get_by_role('button', name='Cancel').click()
    main.get_by_role('button', name='Check it').click()
    expect(main.locator('#check [data-wrong]')).to_contain_text('Type the keys password')
    main.locator('#check').get_by_label('Keys password').fill(SERVER.word)
    main.get_by_role('button', name='Check it').click()
    page.locator('#dc-detail-dialog').get_by_role('button', name='Check it').click()
    expect(main.locator('#check')).to_contain_text('Waiting for the server')
    order = server('claim')['check']
    keys.approve(SERVER, 'code/cooking-blog', *(order[name] for name in ('branch', 'commit', 'command', 'given', 'proof')))  # The server agrees with the browser.
    assert (order['branch'][:7], order['given']) == ('agents/', {'SHOP_MODE': 'test', 'PAYMENTS_KEY': 'pay-test-1234'}), order
    server('checks', id=order['id'], ok=False, seconds=4, tail='Connecting with ••••••••\nPayment refused: the currency is missing', hosts=['api.example.com'], refused=['stats.example.net:443'])
    expect(main.locator('#check')).to_contain_text('It does not work', timeout=8000)
    main.get_by_text('What it said').click()
    expect(main.locator('#check pre')).to_contain_text('the currency is missing')
    shot('keys-checked')
    main.locator('#check').get_by_role('link', name='Read “Show how long each recipe takes” first').click()
    expect(main.locator('#decide')).to_contain_text('It does not work with your real keys')
    shot('keys-change')
    main.get_by_role('link', name='See the check').click()
    main.locator('#keys').get_by_role('link', name='Edit').first.click()
    expect(main.get_by_label('Name')).to_have_value('PAYMENTS_KEY')
    expect(main.get_by_label('The real key may only go to')).to_have_value('api.example.com, pay.example.com:8443')
    shot('keys-edit')
    main.locator('#write').get_by_role('button', name='Remove').click()
    page.locator('#dc-detail-dialog').get_by_role('button', name='Remove').click()
    expect(main.locator('#keys')).to_contain_text('home has to forget it')
    assert page.evaluate('window.sameDocument === true'), 'Unexpected page reload'
    assert not errors, errors
    print('The keys of a project passed')


def check_work(browser, address, session):
    """What an agent changed, on a phone: read it with its tests and accept it."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    main, dialog = page.locator('#main-content'), page.locator('#dc-detail-dialog')
    page.goto(address + '/')
    main.get_by_role('link').filter(has_text='Development changed').first.click()
    change = main.locator('#change')
    expect(change).to_contain_text('3 files, 8 lines in, 1 out')
    expect(change).to_be_in_viewport()
    expect(change.locator('#tests pre')).to_be_hidden()
    taken = main.get_by_role('img', name='as Development sees it')
    expect(taken).to_have_count(2)
    taken.first.scroll_into_view_if_needed()
    page.wait_for_function("() => [...document.querySelectorAll('.rn-shown img')].slice(-2, -1).every(one => one.complete && one.naturalWidth === 390)")
    change.locator('#tests summary').click()
    expect(change.locator('#tests pre')).to_contain_text('Ran 23 tests')
    change.locator('#file-2 summary').click()
    expect(change.locator('#file-2 .rn-add').first).to_contain_text('recipe.minutes')
    for width in (320, 390, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), ('change', width)
        page.screenshot(path=EVIDENCE / f'change-{width}.png', full_page=True)
    page.set_viewport_size({'width': 390, 'height': 844})
    change.get_by_role('button', name='Accept').click()
    expect(change).to_contain_text('Waiting for the server')
    expect(change.get_by_role('button')).to_have_count(0)
    assert not errors, errors
    print('Accepting a change passed')


def check_level(browser, address, session):
    """The same change beside the list, where it is discarded. Then who may work, with the phone code."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    main, dialog = page.locator('#main-content'), page.locator('#dc-detail-dialog')
    change = main.locator('#change')
    page.goto(address + '/conversations/')
    main.locator('.rn-item').filter(has_text='Show how long').click()
    change.get_by_role('button', name='Discard').click()
    expect(dialog).to_contain_text('stays as it is')
    dialog.get_by_role('button', name='Discard').click()
    expect(main.locator('#thread')).to_contain_text('You discarded “Show how long each recipe takes”')
    expect(main.locator('#thread')).to_contain_text('is correcting it, because the tests fail')
    expect(change).to_have_count(0)
    # Taking the permission away never asks. Giving it needs the code.
    page.goto(address + '/runners/projects/2/?tab=team')
    expect(main.get_by_role('textbox', name='Test command')).to_have_value('python manage.py test')
    # Saving and going somewhere else at once: what was saved arrives late and does not take the page back.
    page.evaluate("""() => { const real = window.fetch; window.fetch = async (...given) => { const answer = await real(...given);
        if (given[1]?.method === 'POST') { await new Promise(done => setTimeout(done, 900)); window.late = true; } return answer; }; }""")
    main.get_by_role('textbox', name='Test command').fill('make test')
    main.locator('#limits').get_by_role('button', name='Save').click()
    main.locator('#departments').get_by_role('link', name='Development').click()
    level = main.locator('#level')
    page.wait_for_function('() => window.late')
    page.wait_for_timeout(300)
    expect(level).to_be_visible()
    assert '/agents/' in page.url, page.url
    level.get_by_role('button', name='Only let it read').click()
    expect(level).to_contain_text('If you let it work')
    expect(level.get_by_role('button', name='Let it work')).to_be_disabled()
    expect(main).to_contain_text('To let it work,')
    for width in (390, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), ('level', width)
        page.screenshot(path=EVIDENCE / f'level-{width}.png', full_page=True)
    assert not errors, errors
    print('Discarding a change and permissions passed')


def check_trail(browser, address, session):
    """Follow the red numbers as the owner would: the button, the tab and the thing itself. They go out when it is solved."""
    errors = []
    page = visitor(browser, address, session, errors, viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    page.add_init_script('navigator.setAppBadge = async number => { window.iconNumber = number }; navigator.clearAppBadge = async () => { window.iconNumber = 0 }')
    main, bottom, menu = page.locator('#main-content'), page.locator('.dc-bottom-nav'), page.locator('.dc-mobile-menu')

    def number(place, spot):
        return place.locator(f'[data-badge="{spot}"]')

    def says(place, spot, value):
        expect(number(place, spot)).to_have_text(re.compile(rf'^{value}\D')) if value else expect(number(place, spot)).to_be_hidden()
    page.goto(address)
    page.evaluate('window.sameDocument = true')
    expect(bottom.locator('a').first.locator('[data-badge]')).to_have_count(0)  # The dashboard would only repeat the others.
    for spot, value in (('work', 5), ('projects', 9), ('settings', 2)):
        says(bottom, spot, value)
    says(menu.locator('summary'), 'menu', 7)
    assert page.title().startswith('(11) ') and page.evaluate('window.iconNumber') == 11, page.title()
    # They are seen in both themes and at every width, and never cover the number beside them.
    for theme in ('light', 'dark'):
        page.evaluate(f"document.documentElement.dataset.dcTheme = '{theme}'")
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({'width': width, 'height': 844})
            boxes = page.evaluate("""() => [...document.querySelectorAll('.dc-badge')].filter(item => item.checkVisibility()).map(item => {
                const {left, right, top, bottom} = item.getBoundingClientRect(), style = getComputedStyle(item);
                return {left, right, top, bottom, paint: style.backgroundColor + style.color} })""")
            assert len(boxes) > 8 and {box['paint'] for box in boxes} == {'rgb(217, 45, 53)rgb(255, 255, 255)'}, (theme, width, boxes)
            for one, box in enumerate(boxes):
                assert box['left'] >= 0 and box['right'] <= width, (theme, width, box)
                assert not any(box['left'] < other['right'] and other['left'] < box['right'] and box['top'] < other['bottom'] and other['top'] < box['bottom']
                               for other in boxes[one + 1:] if (box['bottom'] > 790) == (other['bottom'] > 790)), (theme, width, box)
            page.screenshot(path=EVIDENCE / f'trail-{theme}-{width}.png')
    page.set_viewport_size({'width': 390, 'height': 844})

    # Button, project, tab and thing.
    bottom.get_by_text('Projects').click()
    card = main.locator('a.dc-lit').filter(has_text='cooking-blog')
    says(card, 'project:2', 7)
    card.click()
    says(main, 'project:2:overview', 6)
    says(main, 'project:2:history', 1)
    tab(page, 'History')
    main.locator('#going.dc-lit, #going .dc-lit').first.click()
    main.get_by_role('button', name='Leave it as it is').click()
    page.wait_for_url('**/history/')
    says(main, 'project:2:history', 0)
    says(bottom, 'projects', 8)

    # An answer is new until it is opened.
    menu.locator('summary').click()
    says(page.locator('.dc-mobile-nav'), 'threads', 6)  # Two answers and four that wait for a decision.
    page.locator('.dc-mobile-nav').get_by_text('Threads').click()
    expect(main.locator('.rn-item.dc-lit')).to_have_count(6)
    main.locator('.rn-item.dc-lit').filter(has_text='Which pages').click()
    expect(main.locator('#reading')).to_be_visible()
    says(menu.locator('summary'), 'menu', 6)
    # In the list of work it is enough to unfold it.
    bottom.get_by_text('Work').click()
    main.locator('.dc-post').filter(has_text='Where is it decided').locator('summary').click()
    says(menu.locator('summary'), 'menu', 5)

    # A question, and then the same number in another window that nobody touches.
    other = visitor(browser, address, session, errors, viewport={'width': 1280, 'height': 844})
    other.goto(address + '/runners/agents/')
    says(other.locator('.dc-desktop-nav'), 'projects', 6)
    menu.locator('summary').click()
    page.locator('.dc-mobile-nav').get_by_text('Questions').click()
    says(main, 'questions:waiting', 2)
    main.get_by_role('button', name='Only in English').click()
    says(main, 'questions:waiting', 1)
    says(menu.locator('summary'), 'menu', 4)
    other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # Coming back to it.
    says(other.locator('.dc-desktop-nav'), 'projects', 5)
    # It also notices that another project was chosen.
    main.locator('#project-scope').select_option(label='shop')
    says(bottom, 'work', 0)
    says(main, 'elsewhere', 5)
    other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(other.locator('#project-scope option:checked')).to_have_text('shop')
    assert page.evaluate('window.sameDocument === true'), 'Unexpected page reload'
    assert not errors, errors
    print('The red numbers lead to each thing')


def check_plain(browser, address, session):
    """The same buttons work with JavaScript turned off."""
    page = visitor(browser, address, session, [], java_script_enabled=False, viewport={'width': 320, 'height': 720})
    page.goto(address)
    page.locator('.dc-tile').filter(has_text='Projects').click()
    page.locator('a.dc-act').filter(has_text='cooking-blog').click()
    page.get_by_label('What do you need?').fill('Without JavaScript')
    page.get_by_role('button', name='Send', exact=True).click()
    expect(page.locator('h1')).to_have_text('Without JavaScript')
    page.get_by_role('button', name='Stop').click()
    expect(page.get_by_role('button', name='Try again with Project manager')).to_be_visible()
    print('Office works without JavaScript')


if __name__ == '__main__':
    only = os.environ.get('DCH_ONLY', '')
    with TemporaryDirectory() as private, sync_playwright() as playwright:
        SERVER = SimpleNamespace(path=Path(private, 'server/config.toml'), places=SimpleNamespace(keys=True))
        path = os.environ.get('CHROME_PATH')
        browser = playwright.chromium.launch(**({'executable_path': path} if path else {'channel': 'chrome'}))
        if only in ('', 'pages'):
            with pages() as url:
                tab = browser.new_page(has_touch=True, is_mobile=True, device_scale_factor=2)
                check(tab, url)
                tab.close()
        for name, journey in (('widths', check_widths), ('office', check_office), ('team', check_team), ('desk', check_desk), ('threads', check_threads), ('alerts', check_alerts), ('spending', check_spending), ('layout', check_layout), ('undo', check_undo), ('send', check_send), ('files', check_files), ('keys', check_keys), ('work', check_work), ('level', check_level), ('trail', check_trail), ('plain', check_plain)):
            if only in ('', name):
                with office(month=name in ('spending', 'layout'), seal=half() if name == 'keys' else '') as (address, session):
                    journey(browser, address, session)
        browser.close()

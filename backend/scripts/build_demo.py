"""Build the public demo: every page of Dev Office that a link reaches, with invented data, as plain files.

    python backend/scripts/build_demo.py OUT

It starts the sample Office of the tests, answers for its server where a page needs it, visits each page and
writes it as a file. Links lead to those files, forms only say that this is a demo and nothing real goes in:
the people, projects, accounts and keys are the sample's, made up. GitHub Pages publishes the result.
"""
import argparse
from base64 import b64encode
import contextlib
import html
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urljoin, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from office_sample import TOKEN, office  # noqa: E402

MARK = '.dc-demo'  # Says that a folder holds a demo, so building again may empty it.
SKIP = ('/accounts/', '/admin/', '/runner/v1/', '/sw.js')
LIMIT = 800
CHOICES = {'tab', 'period', 'mode', 'project', 'post', 'at', 'v'}  # v marks a file's version. Other filters and later pages stay out: their mixes have no end.
BLOG = 2  # The sample's cooking blog, the project that has everything.
BAR = ('<div class="dc-demo-bar" role="note"><strong>Demo</strong> with invented data. Nothing here is real, and nothing you do is saved. '
       '<a href="https://github.com/Vgarcan/dev-coordinator-hub">About Dev Office</a></div>')
MISSING = ('<section class="dc-panel"><header class="dc-panel-head"><h1>Not in the demo</h1></header><div class="dc-panel-inner">'
           '<p>This page exists in your own Office, but the demo only has the pages that links reach.</p><p><a href="index.html">Back to the start →</a></p></div></section>')
# What the blog's server answers when Office asks for its files. All invented.
TEXT = {
    'README.md': '# Cooking blog\n\nRecipes, one each day, and an email with the best ones of the week.\n\n## Start it\n\n```\npython manage.py runserver\n```\n\n'
                 '| Folder | What it holds |\n| --- | --- |\n| `blog` | The site and the emails |\n| `docs` | How it is made: [the parts](docs/architecture.md) |\n\n'
                 '- Publish with [these steps](docs/how-to-publish.md)\n- Ask before changing the emails\n',
    '.gitignore': '.venv/\n__pycache__/\ndb.sqlite3\n.env*\n',
    'blog/__init__.py': '',
    'blog/emails/weekly.html': '<h1>Recipes of the week</h1>\n{% for recipe in recipes %}\n  <h2>{{ recipe.title }}</h2>\n  <p>{{ recipe.minutes }} min</p>\n{% endfor %}\n',
    'blog/models.py': 'from django.db import models\n\n\nclass Recipe(models.Model):\n    title = models.CharField(max_length=120)\n    steps = models.TextField()\n'
                      '    minutes = models.PositiveIntegerField(null=True, blank=True)\n    published = models.DateField()\n\n    def __str__(self):\n        return self.title\n',
    'blog/settings.py': 'from pathlib import Path\n\nBASE = Path(__file__).parent\nDEBUG = False\nEMAIL_PASSWORD = "••••••••"\nTIME_ZONE = "Europe/Madrid"\n',
    'blog/urls.py': 'from django.urls import path\n\nfrom . import views\n\nurlpatterns = [\n    path("", views.home, name="home"),\n    path("recipes/<int:pk>/", views.recipe, name="recipe"),\n]\n',
    'blog/views.py': 'from django.shortcuts import get_object_or_404, render\n\nfrom .models import Recipe\n\n\ndef home(request):\n'
                     '    recipes = Recipe.objects.order_by("-published")[:20]\n    return render(request, "blog/list.html", {"recipes": recipes})\n\n\n'
                     'def recipe(request, pk):\n    return render(request, "blog/recipe.html", {"recipe": get_object_or_404(Recipe, pk=pk)})\n',
    'docs/architecture.md': '# The parts\n\nThe site, the weekly email and the search. Each one has its own folder in `blog`.\n',
    'docs/how-to-publish.md': '# How to publish\n\n1. Run the tests.\n2. Ask for a review.\n3. Join the change to `main`.\n',
    'manage.py': '#!/usr/bin/env python\nimport os\nimport sys\n\nif __name__ == "__main__":\n    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "blog.settings")\n'
                 '    from django.core.management import execute_from_command_line\n    execute_from_command_line(sys.argv)\n',
    'requirements.txt': 'Django>=5.2,<5.3\nMarkdown>=3.6\n',
    'tests/test_views.py': 'from django.test import TestCase\n\n\nclass ListTests(TestCase):\n    def test_the_home_page_opens(self):\n'
                           '        self.assertEqual(self.client.get("/").status_code, 200)\n',
}
PICTURES = {'blog/static/logo.png': HERE.parent / 'runners/static/runners/icon-192.png'}
KEPT = ('.env.production',)  # Office does not even ask for these.


def filename(address, kind='html'):
    """One flat name for each address, so that every link is just a name."""
    parts = urlsplit(address)
    name = re.sub(r'[^A-Za-z0-9_-]+', '.', parts.path.strip('/')) or 'index'
    if parts.query:
        name += '--' + re.sub(r'[^A-Za-z0-9_-]+', '-', parts.query).strip('-')
    return f'{name}.{kind}'


def internal(value, origin, base='/'):
    """The address of this Office that an attribute holds, seen from the page at base, without its fragment. None for any other."""
    value = html.unescape(value)
    if value.startswith(origin):
        value = value[len(origin):] or '/'
    if not value or value.startswith(('#', '//')) or re.match(r'[A-Za-z][A-Za-z0-9+.-]*:', value):
        return None
    return urljoin(base, value).split('#')[0]


def rewrite(text, names, origin, base='/'):
    """The page of the sample at base, as a file of the demo."""
    text = re.sub(r'\s*<script src="/static/runners/alerts\.js[^"]*" defer></script>', '', text)  # No alerts on a phone from a demo.
    text = re.sub(r'\s*<link rel="manifest"[^>]*>', '', text)
    text = re.sub(r'\sdata-(?:live|read)(?:="[^"]*")?(?=[\s/>])', '', text)  # Nothing to refresh, nothing to mark as read.
    text = re.sub(r'(name="csrfmiddlewaretoken" value=")[^"]*"', r'\1"', text)

    def link(match):
        attribute, value = match[1], match[2]
        address = internal(value, origin, base)
        if address is None:
            return match[0]
        fragment = html.unescape(value).partition('#')[2]
        fragment = '#' + fragment if fragment else ''
        if address.startswith('/static/'):
            target = address[1:]
        else:
            target = names.get(address, 'not-in-demo.html')
        return f'{attribute}="{html.escape(target + fragment, quote=True)}"'
    text = re.sub(r'(?<=\s)(href|src|action)="([^"]*)"', link, text)
    text = text.replace('</head>', '<link rel="stylesheet" href="demo/demo.css"><script src="demo/demo.js" defer></script></head>', 1)
    return re.sub(r'(<body\b[^>]*>)', lambda match: match[1] + BAR, text, count=1)


class Sample:
    """The sample Office, seen by its owner and by its server."""

    def __init__(self, address, session, database):
        self.address, self.session, self.database, self.start = address, session, database, None

    def keep(self):
        """From now on each page is seen as it is now. Opening a thread would mark it as read, and every page would count differently."""
        self.start = sqlite3.connect(':memory:')
        with contextlib.closing(sqlite3.connect(self.database)) as live:
            live.backup(self.start)

    def get(self, path):
        if self.start:
            with contextlib.closing(sqlite3.connect(self.database, timeout=20)) as live:
                self.start.backup(live)
        request = urllib.request.Request(self.address + path, headers={'Cookie': f'sessionid={self.session}', 'Accept': 'text/html'})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return answer.status, answer.headers.get_content_type(), answer.read()
        except urllib.error.HTTPError as error:
            return error.code, '', b''

    def server(self, path, **body):
        request = urllib.request.Request(f'{self.address}/runner/v1/{path}/', data=json.dumps(body).encode(), method='POST',
                                         headers={'Authorization': f'Bearer {TOKEN}', 'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.loads(answer.read())

    def files(self):
        """Let the blog's server answer for its files, as it would when the owner opens them."""
        listed = [[path, len(text.encode()), ''] for path, text in TEXT.items()] + [[path, picture.stat().st_size, ''] for path, picture in PICTURES.items()]
        listed += [[path, 412, 'kept'] for path in KEPT]
        for path in ['', *TEXT, *PICTURES]:
            self.get(f'/runners/projects/{BLOG}/files/' + (f'?at={path}' if path else ''))
            order = self.server('claim').get('read')
            if not order:
                continue
            assert order['project'] == 'code/cooking-blog', order
            if order['path'] == '':
                self.server('files', id=order['id'], commit='a9' * 20, left=0, files=sorted(listed))
            elif order['path'] in PICTURES:
                data = b64encode(PICTURES[order['path']].read_bytes()).decode()
                self.server('files', id=order['id'], commit='a9' * 20, size=len(data) * 3 // 4, kind='picture', text='', cut=False, hidden=False, data=data)
            else:
                text = TEXT[order['path']]
                self.server('files', id=order['id'], commit='a9' * 20, size=len(text.encode()), kind='text', text=text, cut=False, hidden='••' in text)


def wanted(address):
    """A page, a tab of it or a file of a project, but not every mix of filters."""
    keys = [key for key, _ in parse_qsl(urlsplit(address).query, keep_blank_values=True)]
    return len(keys) <= 2 and set(keys) <= CHOICES


def crawl(sample):
    """Every page that a link reaches from the start, and every file that those pages use."""
    pages, files, missing, queue = {}, {}, set(), ['/']
    while queue and len(pages) < LIMIT:
        address = queue.pop(0)
        if address in pages or address in files or address in missing:
            continue
        status, kind, body = sample.get(address)
        if status != 200:
            missing.add(address)
        elif kind == 'text/html' and not address.startswith('/static/'):
            pages[address] = text = body.decode('utf-8')
            for value in re.findall(r'(?<=\s)(?:href|src)="([^"]*)"', text):
                found = internal(value, sample.address, address)
                if found and not found.startswith(SKIP) and 'logout' not in found and wanted(found):
                    queue.append(found)
        else:
            files[address] = (kind, body)
    if queue:
        raise SystemExit(f'More than {LIMIT} pages: look at what multiplies them before raising the limit.')
    return pages, files, missing


def build(out):
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        if not (out / MARK).exists():
            raise SystemExit(f'{out} is not empty and holds no demo. Choose an empty folder.')
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    with office(month=True, seal='demo', demo=True, folder=True) as (address, session, database):
        sample = Sample(address, session, database)
        sample.files()
        sample.keep()
        pages, files, missing = crawl(sample)
        names, taken = {}, set()
        for address in [*pages, *(item for item in files if not item.startswith('/static/'))]:
            kind = 'html' if address in pages else {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'image/svg+xml': 'svg'}.get(files[address][0], 'bin')
            name = filename(address, kind)
            while name in taken:
                name = name.replace('.', '-2.', 1)
            names[address] = name
            taken.add(name)
        for address, text in pages.items():
            (out / names[address]).write_text(rewrite(text, names, sample.address, address), encoding='utf-8')
        for address, (kind, body) in files.items():
            target = out / (urlsplit(address).path[1:] if address.startswith('/static/') else names[address])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        start = pages['/']
        (out / 'not-in-demo.html').write_text(rewrite(re.sub(r'(<main\b[^>]*id="main-content"[^>]*>).*?(</main>)', lambda match: match[1] + MISSING + match[2], start, count=1, flags=re.S),
                                                      names, sample.address), encoding='utf-8')
        private = [sample.address, session, '127.0.0.1', 'localhost', '/home/', '/tmp/']
    (out / 'demo').mkdir()
    for part in ('demo.css', 'demo.js'):
        shutil.copy(HERE / 'demo' / part, out / 'demo' / part)
    (out / '.nojekyll').write_text('')
    (out / MARK).write_text('Built by backend/scripts/build_demo.py\n')
    leaks = sorted({f'{path.name}: {word}' for path in out.glob('*.html') for word in private if word in path.read_text(encoding='utf-8')})
    if leaks:
        raise SystemExit('The demo would show what belongs to the machine that built it: ' + ', '.join(leaks[:10]))
    print(f'{len(pages)} pages and {len(files)} files in {out}.' + (f' These answered with an error and lead to not-in-demo.html: {", ".join(sorted(missing)[:5])}' if missing else ''))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('out', help='an empty folder, or one with an earlier demo')
    build(parser.parse_args().out)

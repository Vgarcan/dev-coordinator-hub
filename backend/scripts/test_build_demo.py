"""The rules that turn pages of the sample Office into files of the public demo. No Django or browser is needed."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # Django's test runner finds this file from the backend folder.
import build_demo  # noqa: E402

ORIGIN = 'http://127.0.0.1:8000'


class DemoTests(unittest.TestCase):
    def test_each_address_has_one_flat_name(self):
        self.assertEqual(build_demo.filename('/'), 'index.html')
        self.assertEqual(build_demo.filename('/runners/projects/2/'), 'runners.projects.2.html')
        self.assertEqual(build_demo.filename('/runners/projects/2/?tab=team'), 'runners.projects.2--tab-team.html')
        self.assertEqual(build_demo.filename('/runners/projects/2/files/?at=blog/views.py'), 'runners.projects.2.files--at-blog-views-py.html')
        self.assertEqual(build_demo.filename('/runners/agents/9/photo/?v=head', 'jpg'), 'runners.agents.9.photo--v-head.jpg')

    def test_only_addresses_of_this_office(self):
        page = '/runners/projects/2/files/'
        self.assertEqual(build_demo.internal('?at=blog', ORIGIN, page), '/runners/projects/2/files/?at=blog')
        self.assertEqual(build_demo.internal(ORIGIN + '/runners/#list', ORIGIN, page), '/runners/')
        self.assertEqual(build_demo.internal('/tasks/?mode=board&amp;project=1', ORIGIN, page), '/tasks/?mode=board&project=1')
        for other in ('#main-content', 'https://github.com/', '//example.com/x', 'mailto:someone@example.com', ''):
            self.assertIsNone(build_demo.internal(other, ORIGIN, page), other)

    def test_tabs_and_files_but_not_every_mix_of_filters(self):
        for address in ('/runners/', '/runners/projects/2/?tab=team', '/runners/spending/?tab=models&period=90', '/static/app.css?v=1a2b'):
            self.assertTrue(build_demo.wanted(address), address)
        for address in ('/tasks/?status=done&project=1&page=2', '/conversations/?page=3', '/tasks/?q=cart'):
            self.assertFalse(build_demo.wanted(address), address)

    def test_a_page_becomes_a_file_that_saves_nothing(self):
        page = ('<html><head><link rel="manifest" href="/static/runners/site.webmanifest"><script src="/static/runners/alerts.js?v=1" defer></script></head>'
                '<body class="dc-shell" data-dc-django><a href="/runners/spending/">Spending</a> <a href="?tab=team#people">Team</a> <a href="/admin/">Admin</a>'
                '<a href="https://github.com/">GitHub</a><img src="/static/runners/icon.svg?v=2"><section id="desk" data-live data-open>'
                '<form method="post" action="/runners/ask/"><input type="hidden" name="csrfmiddlewaretoken" value="s3cr3t"></form>'
                f'<details data-read="/runners/read/1/"></details><a href="{ORIGIN}/runners/">All</a></section></body></html>')
        names = {'/runners/spending/': 'runners.spending.html', '/runners/projects/2/?tab=team': 'runners.projects.2--tab-team.html', '/runners/': 'runners.html'}
        made = build_demo.rewrite(page, names, ORIGIN, '/runners/projects/2/')
        for part in ('href="runners.spending.html"', 'href="runners.projects.2--tab-team.html#people"', 'href="not-in-demo.html">Admin', 'href="https://github.com/"',
                     'src="static/runners/icon.svg?v=2"', 'action="not-in-demo.html"', 'value=""', 'href="runners.html"', 'demo/demo.js', build_demo.BAR):
            self.assertIn(part, made)
        for part in ('s3cr3t', 'data-live', 'data-read', 'alerts.js', 'manifest', ORIGIN):
            self.assertNotIn(part, made)


if __name__ == '__main__':
    unittest.main()

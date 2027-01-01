"""The files of a project, as the owner reads them from Office."""
from base64 import b64decode
import json
import os
import unittest
from unittest.mock import patch

from dch_runner import files, places, projects, worker
from dch_runner.office import OfficeError

from .support import Installation, git

BEGIN = '-----BEGIN ' + 'PRIVATE KEY-----'  # In two parts, so that this file does not look like one that has a key.
WORD = 'Xk9' + 'vQ2mLr8TzP4w'


class FilesTests(unittest.TestCase):
    def setUp(self):
        self.setup = Installation()
        self.addCleanup(self.setup.close)
        self.folder = self.setup.code / 'app'
        self.config = self.setup.load()

    @property
    def project(self):
        return places.discover(self.config)['code/app']

    def write(self, name, data='', save=True):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        if save:
            self.save()

    def save(self):
        git(self.folder, 'add', '-A')
        git(self.folder, 'commit', '-qm', 'More')

    def read(self, name=''):
        return files.attend(self.project, {'path': name})

    def names(self):
        return {name: kind for name, _, kind in self.read()['files']}

    def test_only_what_the_last_change_holds(self):
        self.write('shop/price.py', 'PRICE = 10\n')
        self.write('shop/price.py', 'PRICE = 99\n', save=False)
        self.write('later.py', 'x', save=False)
        self.assertEqual(self.names(), {'.gitignore': '', 'README.md': '', 'shop/price.py': ''})
        self.assertEqual(self.read('shop/price.py')['text'], 'PRICE = 10\n')
        self.assertEqual(self.read()['commit'], self.project.commit)
        for name in ('.env', 'ignored.txt', 'later.py', '../app/README.md', './README.md', '/etc/passwd', 'shop', 'HEAD:README.md', '--help', 'README.md\0'):
            self.assertIn('not in the last change', self.read(name)['error'], name)
        for name in (None, 3, ['README.md']):
            self.assertIn('does not accept', self.read(name)['error'])

    def test_links_are_shown_and_never_followed(self):
        (self.setup.root / 'outside.txt').write_text('private')
        os.symlink(self.setup.root / 'outside.txt', self.folder / 'way.txt')
        os.symlink('/etc', self.folder / 'system')
        self.save()
        self.assertEqual((self.names()['way.txt'], self.names()['system']), ('link', 'link'))
        self.assertEqual((self.read('way.txt')['kind'], self.read('way.txt')['text']), ('link', str(self.setup.root / 'outside.txt')))
        self.assertIn('error', self.read('system/passwd'))

    def test_passwords_stay_on_the_server(self):
        self.write('config.py', f"HOST = 'db'\nDB_PASSWORD = '{WORD}'\n")
        self.write('notes.txt', f'{BEGIN}\n{"QUJD" * 20}\n-----END ' + 'PRIVATE KEY-----\n')
        for name in ('deploy/.env', 'id_rsa', 'data.sqlite3'):
            self.write(name, 'TOKEN=' + WORD, save=False)
        found = self.read('config.py')
        self.assertEqual((found['text'], found['hidden']), ("HOST = 'db'\nDB_PASSWORD = '••••••••'\n", True))
        self.assertNotIn('QUJDQUJD', json.dumps(self.read('notes.txt')))
        git(self.folder, 'add', '-Af')
        git(self.folder, 'commit', '-qm', 'By mistake')
        for name in ('deploy/.env', 'id_rsa', 'data.sqlite3', '.env'):
            self.assertEqual((self.names()[name], self.read(name)['kind'], self.read(name)['text']), ('kept', 'kept', ''), name)
        # One that starts where the shown part ends is covered too, and not cut in half.
        self.write('long.py', 'x = 1\n' * 24_996 + f"API_KEY = '{WORD * 3}'\n" + 'y = 2\n' * 9)
        found = self.read('long.py')
        self.assertTrue(found['cut'])
        self.assertNotIn(WORD[:5], found['text'])

    def test_each_kind_of_file(self):
        picture = b'\x89PNG\r\n' + b'\0' * 50
        for name, data, kind, text in (
                ('empty.txt', b'', 'text', ''), ('windows.txt', 'mañana\r\nsí'.encode('cp1252'), 'text', 'mañana\nsí'), ('mark.txt', '\ufeffhola'.encode(), 'text', 'hola'),
                ('wide.txt', 'hola\n'.encode('utf-16'), 'text', 'hola\n'), ('program', b'\x7fELF\0\0', 'other', ''), ('tricky.py', 'a\u202eb\x07\tc\u00a0d'.encode(), 'text', 'a\\u202eb\\u0007\tc d'),
                ('logo.png', picture, 'picture', '')):
            self.write(name, data, save=False)
            self.save()
            found = self.read(name)
            self.assertEqual((found['kind'], found['text'], found['cut'], found['hidden'], found['size']), (kind, text, False, False, len(data)), name)
        self.assertEqual(b64decode(self.read('logo.png')['data']), picture)
        self.write('big.jpg', b'x' * (files.PICTURE + 1))
        self.assertEqual(self.read('big.jpg')['kind'], 'large')

    def test_a_huge_file_is_not_read_whole(self):
        self.write('log.txt', 'línea\n' * 300_000)
        found = self.read('log.txt')
        self.assertEqual((found['kind'], found['cut'], found['text'][-7:]), ('text', True, '\nlínea\n'))
        self.assertLessEqual(len(found['text']), files.SHOWN)
        self.write('one.txt', 'ñ' * 600_000)  # Its letters have two bytes, and the last one may be cut in half.
        self.assertEqual(self.read('one.txt')['text'], 'ñ' * files.SHOWN)

    def test_a_list_says_what_is_missing(self):
        self.write('with\nline.txt', 'x')
        self.write('a' * 200 + '/' + 'b' * 200 + '/' + 'c' * 210, 'x')
        self.assertEqual((len(self.read()['files']), self.read()['left']), (2, 2))
        with patch.object(files, 'MOST', 1):
            self.assertEqual((len(self.read()['files']), self.read()['left']), (1, 3))
        with patch.object(files, 'NAMES', 40):
            self.assertEqual((len(self.read()['files']), self.read()['left']), (1, 3))

    def test_another_repository_inside_and_one_without_changes(self):
        git(self.folder, 'update-index', '--add', '--cacheinfo', '160000,' + 'a' * 40 + ',inner')
        git(self.folder, 'commit', '-qm', 'Inner')
        self.assertEqual(self.names()['inner'], 'repo')
        self.assertIn('another repository', self.read('inner')['error'])
        empty = projects.Project('code/new', self.setup.root / 'new', '', '', False)
        empty.path.mkdir()
        git(empty.path, 'init', '-q')
        self.assertIn('Nothing is saved', files.attend(empty, {'path': ''})['error'])

    def test_nothing_of_the_project_is_run(self):
        sign = self.setup.root / 'ran'
        self.write('.gitattributes', '*.txt diff=own filter=own\n')
        self.write('a.txt', 'as it is\n')
        for key in ('diff.own.textconv', 'filter.own.smudge', 'core.fsmonitor', 'core.pager'):
            git(self.folder, 'config', key, f'touch {sign}; cat')
        self.assertEqual(self.read('a.txt')['text'], 'as it is\n')
        self.assertFalse(sign.exists())

    def test_the_runner_answers_and_asks_again_soon(self):
        work = worker.Worker(self.config)
        sent = []
        with patch.object(work, 'office') as office:
            office.post.side_effect = lambda path, body: sent.append((path, body)) or {}
            work.attend({'read': {'id': 7, 'project': 'code/app', 'path': 'README.md'}, 'soon': True})
            self.assertTrue(work.soon)
            work.attend({'read': {'id': 8, 'project': 'code/other', 'path': ''}})
            self.assertFalse(work.soon)
            self.assertEqual([(path, body['id'], body.get('text'), body.get('error')) for path, body in sent],
                             [('files/', 7, 'Proyecto de prueba', None), ('files/', 8, None, 'This server does not offer that project any more.')])
            office.post.side_effect = OfficeError('no line')
            with patch.object(worker, 'say') as say:
                work.attend({'read': {'id': 9, 'project': 'code/app', 'path': ''}})
            self.assertIn('no line', say.call_args[0][0])


if __name__ == '__main__':
    unittest.main()

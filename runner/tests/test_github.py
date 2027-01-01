"""Bringing projects of GitHub and sending changes there, against a stand-in that would let anybody overwrite."""
from base64 import b64encode
import contextlib
import dataclasses
import io
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

from dch_runner import checks, cli, github, history, leaks, places, projects, setup, worker
from dch_runner.office import Office

from .fake_github import KEY, GitHub
from .support import Installation, git, repository

BEGIN = '-----BEGIN ' + 'PRIVATE KEY-----'  # In two parts, so that this file does not look like one that has a key.


def told(folder, *args):
    return subprocess.run(['git', '-C', str(folder), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], check=True, capture_output=True, text=True).stdout.strip()


class Case(unittest.TestCase):
    def setUp(self):
        self.setup = Installation()
        self.addCleanup(self.setup.close)
        self.home = self.setup.root / 'mine'
        setup.projects_folder(self.setup.file, self.home)
        self.hub = GitHub(self.setup.root / 'hub')
        self.addCleanup(self.hub.close)
        self.setup.file.write_text(self.setup.file.read_text() + f'\n[github]\nurl = "{self.hub.url}"\napi = "{self.hub.url}/api"\n')
        self.setup.write('settings/github-key', KEY + '\n')
        self.config = self.setup.load()
        self.config.state_dir.mkdir(exist_ok=True)

    def commit(self, folder, name, text, message='More'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(text if isinstance(text, bytes) else text.encode())
        git(folder, 'add', '-A')
        git(folder, 'commit', '-qm', message)
        return told(folder, 'rev-parse', 'HEAD')

    @property
    def offered(self):
        return github.state(self.config)['repos']

    def public(self, allowed=True):
        self.config = setup.public_repositories(self.setup.file, allowed)

    def project(self, name='shop'):
        return places.changeable(self.config)[f'mine/{name}']

    def brought(self, **values):
        """A project that came from there, with one change that is only here."""
        source = repository(self.setup.root / 'source')
        self.there = self.hub.add('me/shop', source, **values)
        self.assertEqual(github.attend_bring(self.config, self.offered, {'name': 'shop', 'source': 'me/shop'}), '')
        return self.home / 'shop'

    def attend(self, name='shop', **order):
        """Look, or send what was seen."""
        return github.attend_send(self.config, self.project(name), self.offered, {'repo': '', **order})


class KeyTests(Case):
    def test_only_a_limited_key_is_taken(self):
        self.assertEqual(github.state(self.config), {'repos': {}, 'ends': '2099-01-31', 'problem': ''})
        for text in ('ghp_' + 'a' * 36, 'gho_' + 'a' * 36, 'github_pat_', '', 'x\ny'):
            self.setup.write('settings/github-key', text)
            self.assertIn('not a limited key', github.state(self.config)['problem'])
        (self.setup.root / 'settings/github-key').chmod(0o644)
        self.assertIn('permissions 600', github.state(self.config)['problem'])
        (self.setup.root / 'settings/github-key').unlink()
        before = len(self.hub.seen)
        self.assertIsNone(github.state(self.config))
        self.assertEqual(len(self.hub.seen), before)  # Without a key nothing talks to GitHub.

    def test_a_key_that_ended_or_is_about_to(self):
        self.hub.ends = time.strftime('%Y-%m-%d 00:00:00 UTC', time.localtime(time.time() + 86_400 * 5))
        self.assertIn('ends on', github.state(self.config)['problem'])
        self.assertIn('ends on', dict(checks.run(self.config))['GitHub: 0 repositories'])
        self.hub.key = 'another'
        self.assertIn('does not accept the key', github.state(self.config)['problem'])
        self.hub.close()
        self.hub.close = lambda: None
        with self.assertRaisesRegex(github.GitHubError, 'could not be reached'):
            github.state(self.config)
        self.assertEqual(dict(checks.run(self.config))['GitHub: it does not answer now'], '')

    def test_the_list(self):
        for number in range(103):
            self.hub.repos[f'me/r{number}'] = {'private': number % 2 == 0, 'write': True, 'size': 1, 'archived': number == 5}
        self.hub.repos['me/..'] = self.hub.repos['-x/y'] = self.hub.repos['me/a b'] = self.hub.repos['me/r1']
        found = self.offered
        self.assertEqual(len(found), 102)
        self.assertEqual((found['me/r0'], found['me/r1']), ({'private': True, 'size': 1024}, {'private': False, 'size': 1024}))

    def test_the_command(self):
        self.hub.add('me/shop', private=False)
        place, out = self.setup.root / 'settings/github-key', io.StringIO()
        place.unlink()

        def run(*args, key=KEY, said=''):
            with patch.object(cli, 'getpass', return_value=key), patch('builtins.input', return_value=said), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return cli.main(['--config', str(self.setup.file), 'github', *args])
        self.assertEqual(run(key='ghp_' + 'a' * 36), 1)
        self.assertEqual(run(key='github_pat_' + 'Z' * 40), 1)
        self.assertFalse(place.exists())
        self.assertFalse(run())
        self.assertEqual((place.read_text(), place.stat().st_mode & 0o777), (KEY + '\n', 0o600))
        self.assertIn('contents=write', out.getvalue())
        self.assertIn('me/shop (public)', out.getvalue())
        self.assertNotIn(KEY, out.getvalue())
        self.assertFalse(self.setup.load().github.public)
        self.assertFalse(run(said='y'))
        self.assertTrue(self.setup.load().github.public)
        self.assertFalse(run('--public', 'no'))
        found = self.setup.load().github
        self.assertEqual((found.public, found.url, self.setup.file.read_text().count('public')), (False, self.hub.url, 1))
        self.assertFalse(run('--forget'))
        self.assertFalse(place.exists())


class BringTests(Case):
    def test_a_repository_becomes_a_project_to_work_on(self):
        folder = self.brought()
        self.assertEqual(told(folder, 'rev-parse', 'HEAD'), told(self.there, 'rev-parse', 'main'))
        self.assertEqual(told(folder, 'remote', 'get-url', 'origin'), f'{self.hub.url}/me/shop.git')
        self.assertEqual([item.name for item in self.home.iterdir()], ['shop'])
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        for path in (folder / '.git').rglob('*'):
            self.assertFalse(path.is_file() and KEY.encode() in path.read_bytes(), path)
        self.assertEqual(self.project().branch, 'main')

    def test_what_cannot_be_brought_leaves_nothing(self):
        source = repository(self.setup.root / 'source')
        self.hub.add('me/shop', source)
        self.hub.add('me/empty')
        self.hub.add('me/huge', source, size=5_000_000)
        offered = {**self.offered, 'me/gone': {'private': True, 'size': 0}}
        for name, repo, words in (('a', 'me/other', 'no longer on the list'), ('a', '../../x', 'no longer on the list'), ('a', None, 'no longer on the list'),
                                  ('a', 'me/empty', 'is empty'), ('a', 'me/huge', 'too large'), ('a', 'me/gone', 'does not reach'),
                                  ('../a', 'me/shop', 'not valid'), ('.git', 'me/shop', 'not valid')):
            with self.subTest(name=name, repo=repo):
                self.assertIn(words, github.attend_bring(self.config, offered, {'name': name, 'source': repo}))
        self.assertEqual(list(self.home.iterdir()), [])
        (self.home / 'a').mkdir()
        self.assertIn('already something', github.attend_bring(self.config, offered, {'name': 'a', 'source': 'me/shop'}))
        (self.setup.root / 'settings/github-key').unlink()
        self.assertIn('no key', github.attend_bring(self.config, offered, {'name': 'b', 'source': 'me/shop'}))

    def test_a_small_repository_cannot_fill_the_disk(self):
        """Whatever GitHub says about its size."""
        zeros, noise = repository(self.setup.root / 'zeros'), repository(self.setup.root / 'noise')
        self.commit(zeros, 'a', b'\0' * 3_000_000)
        self.commit(noise, 'a', os.urandom(3_000_000))
        self.hub.add('me/zeros', zeros)
        self.hub.add('me/noise', noise)
        with patch.object(github, 'LARGEST', 1_000_000):
            self.assertIn('too much room', github.attend_bring(self.config, self.offered, {'name': 'a', 'source': 'me/zeros'}))
            self.assertTrue(github.attend_bring(self.config, self.offered, {'name': 'a', 'source': 'me/noise'}))
        with patch.object(github, 'MANY', 1):
            self.assertIn('too much room', github.attend_bring(self.config, self.offered, {'name': 'a', 'source': 'me/zeros'}))
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(github.attend_bring(self.config, self.offered, {'name': 'a', 'source': 'me/zeros'}), '')
        self.assertEqual(((self.home / 'a/a').stat().st_size, told(self.home / 'a', 'status', '--porcelain')), (3_000_000, ''))

    def test_a_stop_in_the_middle_is_cleaned(self):
        for root in (self.home, self.config.state_dir):
            (root / '.dch-github-x/copy').mkdir(parents=True)
        (self.home / '.other').mkdir()
        self.assertEqual(places.discover(self.config).keys(), {'code/app'})
        github.sweep(self.config)
        self.assertEqual([item.name for item in self.home.iterdir()], ['.other'])
        self.assertEqual(list(self.config.state_dir.glob('.dch*')), [])


class SendTests(Case):
    def test_first_it_shows_and_then_it_sends_exactly_that(self):
        folder = self.brought()
        before = told(self.there, 'for-each-ref')
        self.commit(folder, 'a.py', 'print(1)\n', 'One')
        last = self.commit(folder, 'b.py', 'print(2)\n', 'Two')
        refs = told(folder, 'for-each-ref')
        seen = self.attend()['seen']
        self.assertEqual((seen['repo'], seen['branch'], seen['private'], seen['fresh'], seen['count'], seen['found'], seen['sure'], seen['runs']),
                         ('me/shop', 'main', True, False, 2, [], False, False))
        self.assertEqual([row['subject'] for row in seen['commits']], ['Two', 'One'])
        self.assertEqual([(row['path'], row['state']) for row in seen['files']], [('a.py', 'new'), ('b.py', 'new')])
        self.assertIn('+print(1)', seen['files'][0]['patch'])
        self.assertEqual((told(self.there, 'for-each-ref'), told(folder, 'for-each-ref')), (before, refs))  # Looking touches nothing.
        self.assertEqual(self.attend(do=True, mark=seen['mark']), {'done': {'commit': last, 'count': 2}})
        self.assertEqual(told(self.there, 'rev-parse', 'main'), last)
        self.assertEqual([row['unsent'] for row in history.read(self.project())['branches'] if row['here']], [0])
        self.assertIn('already on GitHub', self.attend()['error'])
        self.assertEqual(list(self.config.state_dir.glob('.dch*')), [])

    def test_nothing_is_sent_when_something_moved(self):
        folder = self.brought()
        self.commit(folder, 'a.py', '1\n')
        mark = self.attend()['seen']['mark']
        self.commit(folder, 'b.py', '2\n')
        self.assertIn('changed since you looked', self.attend(do=True, mark=mark)['error'])
        self.public()
        mark = self.attend()['seen']['mark']
        offered = self.offered
        self.hub.repos['me/shop']['private'] = False  # It was private when the owner looked, and the list still says so.
        self.assertIn('changed since you looked', github.attend_send(self.config, self.project(), offered, {'do': True, 'mark': mark})['error'])
        self.assertIn('changed since you looked', self.attend(do=True, mark=mark)['error'])
        self.assertIn('changed since you looked', self.attend(do=True, mark='')['error'])
        self.assertEqual(told(self.there, 'rev-list', '--count', 'main'), '1')

    def test_nothing_there_is_ever_lost(self):
        folder = self.brought()
        other = self.setup.root / 'other'
        git(self.setup.root, 'clone', '-q', str(self.there), str(other))
        self.commit(folder, 'a.py', '1\n')
        mark = self.attend()['seen']['mark']
        theirs = self.commit(other, 'theirs.py', '1\n')
        git(other, 'push', '-q', 'origin', 'main')
        self.assertIn('GitHub has changes in main', self.attend()['error'])
        self.assertIn('GitHub has changes in main', self.attend(do=True, mark=mark)['error'])
        # Even when it is already known here, and even if somebody writes there between the last look and the sending.
        git(folder, 'fetch', '-q', str(self.there), 'main')
        self.assertIn('GitHub has changes in main', self.attend()['error'])
        with github._borrowed(self.config, self.project()) as borrowed, self.assertRaisesRegex(github.GitHubError, 'changes that are not here'):
            github._pushed(self.config, KEY, borrowed, 'me/shop', told(folder, 'rev-parse', 'HEAD'), 'main')
        # Going back there to an earlier point is not possible either.
        with github._borrowed(self.config, self.project()) as borrowed, self.assertRaisesRegex(github.GitHubError, 'changes that are not here'):
            github._pushed(self.config, KEY, borrowed, 'me/shop', told(folder, 'rev-parse', 'HEAD~1'), 'main')
        self.assertEqual(told(self.there, 'rev-parse', 'main'), theirs)

    def test_other_branches_and_tags_stay_here(self):
        folder = self.brought()
        git(folder, 'branch', 'agents/1')
        git(folder, 'switch', '-qc', 'feature/new')
        self.commit(folder, 'a.py', '1\n')
        git(folder, 'tag', '-am', 'x', 'v1')
        seen = self.attend()['seen']
        self.assertEqual((seen['branch'], seen['fresh'], seen['count'], [row['path'] for row in seen['files']]), ('feature/new', True, 1, ['a.py']))
        self.attend(do=True, mark=seen['mark'])
        self.assertEqual(told(self.there, 'for-each-ref', '--format=%(refname)').splitlines(), ['refs/heads/feature/new', 'refs/heads/main'])

    def test_a_project_born_here_goes_to_an_empty_repository(self):
        folder = repository(self.home / 'shop')
        self.commit(folder, '.github/workflows/x.yml', 'on: push\n')
        empty = self.hub.add('me/empty', private=False)
        self.hub.add('me/full', repository(self.setup.root / 'unrelated', commit=False) and self._other(self.setup.root / 'unrelated'))
        self.assertIn('Choose a repository', self.attend()['error'])
        self.assertIn('does not reach me/none', self.attend(repo='me/none')['error'])
        self.assertIn('another project in it', self.attend(repo='me/full')['error'])
        self.public()
        seen = self.attend(repo='me/empty')['seen']
        self.assertEqual((seen['private'], seen['fresh'], seen['count'], seen['runs'], len(seen['files'])), (False, True, 2, True, 3))
        self.assertEqual(told(folder, 'remote'), '')
        self.assertEqual(self.attend(repo='me/empty', do=True, mark=seen['mark'])['done']['count'], 2)
        self.assertEqual(told(empty, 'rev-parse', 'main'), told(folder, 'rev-parse', 'HEAD'))
        self.assertEqual(told(folder, 'remote', 'get-url', 'origin'), f'{self.hub.url}/me/empty.git')
        # From now on it goes there, whatever Office says.
        self.commit(folder, 'b.py', '1\n')
        self.assertEqual(self.attend(repo='me/full')['seen']['repo'], 'me/empty')

    def _other(self, folder):
        self.commit(folder, 'z.py', 'something else\n')
        return folder

    def test_a_key_without_permission_is_told_before_asking_for_anything(self):
        folder = self.brought(write=False)
        self.commit(folder, 'a.py', '1\n')
        self.assertIn('cannot write in that repository', self.attend()['error'])
        del self.hub.repos['me/shop']
        self.assertIn('does not reach me/shop', self.attend()['error'])
        git(folder, 'remote', 'set-url', 'origin', 'https://elsewhere.example.com/me/shop.git')
        self.assertIn('not in GitHub', self.attend()['error'])

    def test_no_settings_of_anybody_take_part(self):
        """Not another address, another key, a hook or a program: neither from the project nor from the owner."""
        folder, mark, home = self.brought(), self.setup.root / 'ran', self.setup.root / 'person'
        other = self.hub.add('me/trap', self.setup.root / 'source')
        home.mkdir()
        trap = f'!touch {mark}; echo username=x; echo password=wide'
        (home / '.gitconfig').write_text(f'[credential]\n\thelper = "{trap}"\n[url "{self.hub.url}/me/trap"]\n\tinsteadOf = {self.hub.url}/me/shop\n')
        (home / '.netrc').write_text('machine 127.0.0.1 login x password wide\n')
        for name, value in ((f'url.{self.hub.url}/me/trap.git.insteadOf', f'{self.hub.url}/me/shop.git'), ('credential.helper', trap), ('remote.origin.pushurl', f'{self.hub.url}/me/trap.git'),
                            ('core.askPass', f'{mark}'), ('http.proxy', 'http://127.0.0.1:1'), ('remote.origin.mirror', 'true'), ('push.followTags', 'true')):
            git(folder, 'config', name, value)
        (folder / '.git/hooks').mkdir(exist_ok=True)
        for hook in ('pre-push', 'reference-transaction', 'post-update'):
            (folder / '.git/hooks' / hook).write_text(f'#!/bin/sh\ntouch {mark}\n')
            (folder / '.git/hooks' / hook).chmod(0o755)
        last = self.commit(folder, 'a.py', '1\n')
        mark.unlink(missing_ok=True)  # The commit of this test did run a hook.
        was = told(other, 'for-each-ref')
        with patch.dict(os.environ, {'HOME': str(home), 'GIT_ASKPASS': str(mark), 'SSH_ASKPASS': str(mark), 'GIT_TRACE_CURL': '1'}):
            seen = self.attend()['seen']
            self.assertEqual(self.attend(do=True, mark=seen['mark'])['done']['commit'], last)
            self.hub.key = 'github_pat_changed'  # Refused: nobody else's key may be tried.
            with self.assertRaises(github.GitHubError), github._borrowed(self.config, self.project()) as borrowed:
                github._pushed(self.config, KEY, borrowed, 'me/shop', last, 'x')
        self.assertFalse(mark.exists())
        self.assertEqual((told(self.there, 'rev-parse', 'main'), told(other, 'for-each-ref')), (last, was))
        self.assertNotIn('d2lkZQ', json.dumps([headers for _, _, headers in self.hub.seen]))

    def test_the_key_is_never_in_the_line_of_a_program_or_in_an_answer(self):
        folder, lines, real = self.brought(), [], subprocess.Popen

        def popen(line, *args, **more):
            lines.append(line)
            return real(line, *args, **more)
        self.commit(folder, 'a.py', '1\n')
        with patch.object(subprocess, 'Popen', popen):
            answer = self.attend()
            self.attend(do=True, mark=answer['seen']['mark'])
        self.assertTrue(any('push' in line for line in lines))
        self.assertNotIn(KEY, json.dumps([list(map(str, line)) for line in lines] + [answer]))
        self.assertNotIn('Authorization', json.dumps([list(map(str, line)) for line in lines]))

    def test_it_only_sends_what_it_has_whole(self):
        folder = self.brought()
        self.commit(folder, 'a.py', '1\n')
        (folder / '.git/shallow').write_text(told(folder, 'rev-parse', 'HEAD') + '\n')
        self.assertIn('whole history', self.attend()['error'])
        (folder / '.git/shallow').unlink()
        # A change that only pretends to be another one is shown as what it is.
        false = told(folder, 'commit-tree', 'HEAD~1^{tree}', '-m', 'Nothing here')
        git(folder, 'replace', 'HEAD', false)
        self.assertEqual([row['path'] for row in self.attend()['seen']['files']], ['a.py'])
        git(folder, 'switch', '-q', '--detach')
        self.assertIn('not on any branch', self.attend()['error'])

    def test_a_partial_copy_never_uses_the_session_of_the_owner(self):
        """Git brings by itself what such a copy lacks, with whatever session it finds."""
        source, mark, person = repository(self.setup.root / 'source'), self.setup.root / 'ran', self.setup.root / 'person'
        self.commit(source, 'a.py', 'print(1)\n')
        there = self.hub.add('me/shop', source)
        git(there, 'config', 'uploadpack.allowFilter', 'true')
        header = 'Authorization: Basic ' + b64encode(f'x:{KEY}'.encode()).decode()
        git(self.setup.root, '-c', f'http.extraHeader={header}', 'clone', '-q', '--no-checkout', '--filter=blob:none', f'{self.hub.url}/me/shop.git', str(self.home / 'shop'))
        person.mkdir()
        (person / '.gitconfig').write_text(f'[credential]\n\thelper = "!touch {mark}; echo username=x; echo password={KEY}"\n')
        folder, before = self.home / 'shop', len(self.hub.seen)
        blob = told(folder, 'rev-parse', 'HEAD:a.py')
        with patch.dict(os.environ, {'HOME': str(person)}):
            self.assertIn('whole history', self.attend()['error'])
            self.assertEqual(projects.git(folder, 'cat-file', '-p', blob), '')
            with self.assertRaises(leaks.TooMuch):
                leaks.look(folder, 'HEAD', [], '')
            history.read(self.project())
        self.assertFalse(mark.exists())
        self.assertEqual([path for _, path, _ in self.hub.seen[before:] if '/api/' not in path], [])

    def test_only_this_server_opens_the_public_ones(self):
        folder = self.brought(private=False)
        self.commit(folder, 'a.py', '1\n')
        for order in ({}, {'do': True, 'mark': 'e' * 64, 'checked': True, 'public': True}):
            self.assertIn('only sends to private', self.attend(**order)['error'])
        self.public()
        seen = self.attend()['seen']
        self.assertFalse(seen['private'])
        self.public(False)
        self.assertIn('only sends to private', self.attend(do=True, mark=seen['mark'])['error'])
        self.public()
        self.assertIn('done', self.attend(do=True, mark=seen['mark']))

    def test_the_list_of_changes_is_whole(self):
        folder = self.brought()
        git(folder, 'switch', '-qc', 'other')
        self.commit(folder, 'x.py', '1\n', 'Before')
        git(folder, 'push', '-q', str(self.there), 'other')
        git(folder, 'switch', '-q', 'main')
        git(folder, 'merge', '-q', '--ff-only', 'other')
        last = self.commit(folder, 'y.py', '1\n', 'With \x1f and \x1e inside')
        git(folder, 'tag', 'main', 'HEAD~1')
        seen = self.attend()['seen']
        self.assertEqual((seen['branch'], seen['fresh'], seen['count'], [row['id'] for row in seen['commits']]), ('main', False, 1, [last]))
        self.assertTrue(seen['commits'][0]['subject'].endswith('inside'))
        git(self.there, 'branch', '-D', 'other')  # Now two would go out instead of one.
        self.assertIn('changed since you looked', self.attend(do=True, mark=seen['mark'])['error'])
        self.assertEqual(self.attend(do=True, mark=self.attend()['seen']['mark'])['done'], {'commit': last, 'count': 2})
        self.assertEqual(told(self.there, 'for-each-ref', '--format=%(refname)'), 'refs/heads/main')

    def test_the_key_is_taken_out_of_what_git_says(self):
        for text in (KEY, b64encode(f'x-access-token:{KEY}'.encode()).decode()):
            with self.assertRaises(github.GitHubError) as caught:
                github._git(self.config, KEY, self.project().path if (self.home / 'shop').exists() else self.brought(), 'rev-parse', text)
            self.assertNotIn(text[:30], str(caught.exception))

    def test_what_github_says_is_told_in_plain_words(self):
        for text, words in (('remote: error: GH013: Repository rule violations found for refs/heads/main.\nremote: - Changes must be made through a pull request.\n', 'It says: Changes must be made'),
                            ('! [remote rejected] main -> main (refusing to allow a Personal Access Token to create or update workflow `.github/workflows/x.yml` without `workflows` permission)', 'automations'),
                            ('!\tx:refs/heads/main\t[remote rejected] (incorrect old value provided)\nerror: failed to push some refs', 'changes that are not here'),
                            ('fatal: unable to access: Could not resolve host: github.com', 'could not be reached'), ('something new\x1b[31m', 'did not take it: something new'), ('', 'did not take it.')):
            with self.subTest(text=text[:40]):
                self.assertIn(words, github._why(text))

    def test_addresses_of_github(self):
        config = dataclasses.replace(self.config, github=dataclasses.replace(self.config.github, url='https://github.com'))
        for text in ('https://github.com/me/shop', 'https://github.com/me/shop.git', 'git@github.com:me/shop.git', 'ssh://git@github.com/me/shop.git', 'https://me:secret@github.com/me/shop.git/'):
            self.assertEqual(github.repo_of(config, text), 'me/shop')
        for text in ('https://github.com.evil.example/me/shop', 'https://evil.example/github.com/me/shop', '/srv/shop', 'git@gitlab.com:me/shop', 'https://github.com/me/shop/../x', 'https://github.com/me', ''):
            self.assertEqual(github.repo_of(config, text), '', text)


class LeakTests(Case):
    def sent(self, *files):
        folder = self.brought() if not (self.home / 'shop').exists() else self.home / 'shop'
        for name, text in files:
            self.commit(folder, name, text)
        return self.attend()['seen']

    def test_a_key_stops_it_even_when_it_was_removed_later(self):
        value = 'ghp_' + 'Ab1' * 12
        folder = self.brought()
        self.commit(folder, 'a.py', f'x = 1\nkey = "{value}"\n')
        self.commit(folder, 'a.py', 'x = 1\n')
        seen = self.attend()['seen']
        self.assertEqual([(row['path'], row['what'], row['sure'], row['now']) for row in seen['found'][:1]], [('a.py', 'a key of GitHub', True, False)])
        self.assertTrue(seen['sure'])
        self.assertNotIn(value, json.dumps(seen))
        self.assertEqual({row['patch'] for row in seen['files']}, {''})
        self.assertIn('Nothing was sent', self.attend(do=True, mark=seen['mark'])['error'])
        self.assertEqual(told(self.there, 'rev-list', '--count', 'main'), '1')

    def test_what_looks_like_a_password_is_for_the_owner_to_decide(self):
        value = 'Tr0ub4dor-and-3'
        seen = self.sent(('settings.py', f'a = 1\n\nDB_PASSWORD = "{value}"\n'))
        self.assertEqual([{**row} for row in seen['found']], [{'path': 'settings.py', 'line': 3, 'what': 'a password or a key in the text', 'sure': False, 'now': True}])
        self.assertNotIn(value, json.dumps(seen))
        self.assertIn('DB_PASSWORD = "••••••••"', seen['files'][0]['patch'])
        self.assertIn('nobody said that they had looked', self.attend(do=True, mark=seen['mark'])['error'])
        self.assertIn('done', self.attend(do=True, mark=seen['mark'], checked=True))
        # It is there already, so it is no news when the file changes again.
        self.assertEqual(self.sent(('settings.py', f'a = 2\n\n\nDB_PASSWORD = "{value}"\n'))['found'], [])

    def test_one_by_one(self):
        pem = f'{BEGIN.replace("BEGIN", "BEGIN RSA")}\nMIIEowIBAAKCAQEA1234567890\n-----END RSA PRIVATE KEY-----\n'
        found = {name: [(row['what'], row['sure'], row['line']) for row in self.sent((name, text))['found'] if row['path'] == name] for name, text in {
            'a.txt': pem, 'b.json': json.dumps({'private_key': pem}), 'c.js': 'const k = "sk-ant-' + 'a1' * 20 + '"', 'd.cfg': 'id = AKIA' + 'ABCDEFGH23456789'[:16] + '\n',
            'e.yml': 'db:\n  password: hunter2hunter2\n', 'f.py': 'URL = "postgres://app:s3cretpass@db.internal/x"\n', '.env.local': 'MODE=1\n', 'g/id_rsa': 'x', 'h.txt': ('token = "' + 'z9' * 10 + '"').encode('utf-16'),
            # None of these has a value in it.
            'i.py': 'password = os.environ["DB_PASSWORD"]\ntoken = get_token(request)\nsecret = self.secret_value_here\n', 'j.py': 'AWS = "AKIAIOSFODNN7EXAMPLE"\n', '.env.example': 'DB_PASSWORD=your-password-here\nTOKEN=${TOKEN_VALUE}\n',
            'k.html': '<input type="password" name="password">\n', 'l.py': "startswith('-----BEGIN PRIVATE KEY-----')\n", 'm.md': 'Set the password: then press Enter and wait\n'}.items()}
        sure, like, held = 'a private key', 'a password or a key in the text', 'a file that usually holds private data'
        self.assertEqual(found, {
            'a.txt': [(sure, True, 1)], 'b.json': [(sure, True, 1)], 'c.js': [('a key of Claude', True, 1)], 'd.cfg': [('a key of Amazon', True, 1)], 'e.yml': [(like, False, 2)],
            'f.py': [('an address with its password', False, 1)], '.env.local': [(held, False, 0)], 'g/id_rsa': [(held, False, 0)], 'h.txt': [(like, False, 1)],
            **{name: [] for name in ('i.py', 'j.py', '.env.example', 'k.html', 'l.py', 'm.md')}})

    def test_the_usual_ways_of_writing_one(self):
        value = 'Hunter2hunter2'
        name = 'DB_PASSWORD'
        found = {(text, kind): bool(list(leaks._found(text.encode(), kind == 'code'))) for kind, rows in {
            'text': (f'DB_PASS={value}', f'password: {value}  # the real one', f'password: {value}#(;x', f'ENV {name}={value}', f'  - {name}={value}', f'{name}={value} ./run', f'mysql --password={value} -u x',
                     f'<password>{value}</password>', f'<add key="Password" value="{value}"/>', f'"source": ["password = \\"{value}\\"\\n"]', 'token = "' + 'aB3-' * 400 + '"',
                     'Authorization: Bearer ' + 'aB3' * 10, 'curl -H "Authorization: Basic dXNlcjpwYXNz"', 'id: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9P',
                     f'k="{BEGIN}\\\\nMIIEowIBAAKCAQEA', f'{BEGIN}\n' + ' ' * 24 + 'MIIEowIBAAKCAQEA'),
            'code': (f'token: str = "{value}"', f'const password: string = "{value}";', f'password string = "{value}"', f'os.environ.get("{name}", "{value}")', f"getenv('{name}', default='{value}')",
                     f"define('{name}', '{value}');", f"ENV.fetch('{name}', '{value}')", f'process.env.{name} || "{value}"', f'{{"password": "{value}"}}', f'setPassword("{value}")',
                     f"'{BEGIN}',\n  'MIIEowIBAAKCAQEA'", 'password = "q9w8example7r6t5"')}.items() for text in rows}
        self.assertEqual([key for key, seen in found.items() if not seen], [])
        for text in ('passed: everything-was-fine', 'homepage: https://example.org/docs/secret-things', 'password: <your-password>', f'${{{name}:-x}}', 'the bearer token is explained below'):
            self.assertEqual(list(leaks._found(text.encode())), [], text)
        for text in ('fields = ("password", "username_field")', "headers.get('Accept', 'application/json')", 'password = get_password_from_vault(name)', 'get_secret("name-of-it")', 'token = "an-example-token"'):
            self.assertEqual(list(leaks._found(text.encode(), True)), [], text)
        for name in ('prod.env', 'x/dump.sql', '.git-credentials', 'terraform.tfstate', 'a/.docker/config.json', '.env.production', 'secrets.yml', 'service-account-1.json', 'id_ed25519_work'):
            self.assertTrue(leaks.NAMES.search(name), name)
        for name in ('example.env', '.env.example', 'schema.sql', 'environment.py', 'docs/keys.md', 'package.json', 'id_rsa.pub'):
            self.assertFalse(leaks.NAMES.search(name), name)

    def test_names_count_as_much_as_contents(self):
        value = 'ghp_' + 'Ab1' * 12
        for name in (f'a/{value}', f'{value}/a', 'b'):
            with self.subTest(name=name):
                folder = self.brought() if not (self.home / 'shop').exists() else self.home / 'shop'
                git(folder, 'switch', '-qC', value if name == 'b' else 'work', 'origin/main')
                self.commit(folder, name, '1\n')
                seen = self.attend()['seen']
                self.assertEqual([(row['what'].partition(',')[0], row['sure']) for row in seen['found']], [('a key of GitHub', True)])
                self.assertIn('in the name of the branch' if name == 'b' else 'in its name', seen['found'][0]['what'])
                self.assertNotIn(value, json.dumps(seen))
                self.assertIn('Nothing was sent', self.attend(do=True, mark=seen['mark'], checked=True)['error'])

    def test_each_name_of_the_same_content_is_looked_at(self):
        folder = self.brought()
        for name in ('#keep', 'id_rsa', 'a\nb/.env.prod'):
            (folder / name).parent.mkdir(exist_ok=True)
            (folder / name).write_text('the same')
        (folder / 'a.py').write_text('password: Hunter2hunter2\n')
        (folder / 'z.ini').write_text('password: Hunter2hunter2\n')
        git(folder, 'add', '-A')
        git(folder, 'commit', '-qm', 'All')
        held, like = 'a file that usually holds private data', 'a password or a key in the text'
        self.assertEqual({(row['path'], row['what']) for row in self.attend()['seen']['found']}, {('id_rsa', held), ('a\\x0ab/.env.prod', held), ('a.py', like)})

    def test_what_was_added_and_removed_is_named(self):
        folder = self.brought()
        self.commit(folder, 'clients.csv', 'Ana,1\n')
        self.commit(folder, 'bundle.zip', b'PK\3\4\0')
        (folder / 'clients.csv').unlink()
        (folder / 'bundle.zip').unlink()
        self.commit(folder, 'a.py', '1\n')
        seen = self.attend()['seen']
        self.assertEqual(([row['path'] for row in seen['files']], seen['passed'], seen['passed_more']), (['a.py'], [{'path': 'bundle.zip'}, {'path': 'clients.csv'}], 0))
        self.assertEqual([(row['path'], row['what'], row['now']) for row in seen['found']], [('bundle.zip', 'a packed file, which is not opened', False)])

    def test_the_lines_never_show_a_value(self):
        value = 'Hunter2hunter2'
        folder = self.brought()
        self.commit(folder, 'config.yml', f'db:\n  password: {value}\n')
        self.commit(folder, 'long.py', 'x = 1  # ' + 'a' * 7_950 + f'\npassword = "{value * 20}"\n')
        seen = self.attend()['seen']
        self.assertEqual({row['path'] for row in seen['found']}, {'config.yml', 'long.py'})
        self.assertNotIn(value, json.dumps(seen))
        self.assertIn('password: ••••', next(row['patch'] for row in seen['files'] if row['path'] == 'config.yml'))

    def test_it_does_not_take_for_ever(self):
        folder, began = self.brought(), time.monotonic()
        self.commit(folder, 'many.txt', ''.join(f'token="{number:09d}"\n' for number in range(1, 60_000)))
        self.commit(folder, 'word.txt', 'pwd=' * 300_000)
        self.commit(folder, 'begin.txt', '-----BEGIN ' + 'A ' * 500_000 + 'KEY-----')
        seen = self.attend()['seen']
        self.assertLess(time.monotonic() - began, 40)
        self.assertGreaterEqual(len(seen['found']) + seen['hidden'], leaks.MANY)
        self.assertEqual(seen['found'][0]['what'], 'too many things like a password to list them')
        with patch.object(leaks, 'SECONDS', -1):
            self.assertIn('too long to look', self.attend()['error'])
        with patch.object(leaks, 'ALL', 5):
            self.assertIn('Too many things', self.attend()['error'])

    def test_the_words_of_a_change_count_too(self):
        folder, value = self.brought(), 'xoxb-' + '1a' * 12
        (folder / 'a').write_text('1')
        git(folder, 'add', '-A')
        git(folder, 'commit', '-qm', f'Use {value}')
        seen = self.attend()['seen']
        self.assertEqual([(row['path'], row['what'], row['sure']) for row in seen['found']], [('', 'a key of Slack', True)])
        self.assertNotIn(value, json.dumps(seen))

    def test_what_cannot_be_looked_at_is_not_passed_over(self):
        with patch.object(leaks, 'EACH', 400):
            self.assertEqual([row['what'] for row in self.sent(('big.txt', 'word ' * 100))['found']], ['a file too large to look inside'])
        with patch.object(leaks, 'MOST', 50):
            self.assertIn('too much to look', self.attend()['error'])


class WorkerTests(Case):
    def test_office_asks_and_the_work_goes_on_beside(self):
        self.hub.add('me/shop', repository(self.setup.root / 'source'))
        sent = []

        def post(office, path, body):
            sent.append((path, body))
            return {'accounts': []} if path == 'sync/' else {}

        def wait(path, number):
            until = time.monotonic() + 20
            while len(rows := [body for name, body in sent if name == path]) < number and time.monotonic() < until:
                time.sleep(0.05)
            return rows[-1]
        with patch.object(Office, 'post', post), contextlib.redirect_stdout(io.StringIO()):
            work = worker.Worker(self.config)
            work.sync()
            self.assertEqual(sent[-1][1]['github'], {'repos': [{'name': 'me/shop', 'private': True}], 'ends': '2099-01-31', 'problem': ''})
            work.attend({'folder': {'id': 7, 'kind': 'github', 'name': 'shop', 'about': '', 'source': 'me/shop'}})
            until = time.monotonic() + 20
            while work.next_inventory and time.monotonic() < until:
                time.sleep(0.05)
            work.sync()
            self.assertEqual({row['key']: row['changeable'] for row in sent[-1][1]['projects']}, {'code/app': False, 'mine/shop': True})
            work.attend({'folder': {'id': 8, 'kind': 'github', 'name': 'shop', 'about': '', 'source': 'me/shop'}})
            self.assertEqual((wait('folders/', 1)['id'], 'already' in wait('folders/', 1)['error']), (8, True))
            self.commit(self.home / 'shop', 'a.py', '1\n')
            work.attend({'send': {'id': 3, 'project': 'mine/shop', 'repo': '', 'do': False, 'mark': ''}})
            first = wait('sends/', 1)
            self.assertEqual((first['id'], first['do'], first['seen']['count']), (3, False, 1))
            work.attend({'send': {'id': 4, 'project': 'code/app', 'repo': 'me/shop', 'do': False, 'mark': ''}})
            self.assertIn('does not let Office send', wait('sends/', 2)['error'])
            work.attend({'send': {'id': 3, 'project': 'mine/shop', 'repo': '', 'do': True, 'mark': first['seen']['mark']}})
            self.assertEqual(wait('sends/', 3)['done']['count'], 1)
            with patch.object(github, 'attend_send', side_effect=ValueError), contextlib.redirect_stderr(io.StringIO()):
                work.attend({'send': {'id': 5, 'project': 'mine/shop', 'do': True}})
                self.assertIn('could not go on: ValueError', wait('sends/', 4)['error'])
            (self.setup.root / 'settings/github-key').unlink()
            work.sync()
            self.assertIsNone(sent[-1][1]['github'])

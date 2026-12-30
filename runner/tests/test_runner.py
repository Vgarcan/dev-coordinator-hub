import contextlib
import io
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from dch_runner import claude, cli, jail, projects
from dch_runner.config import ConfigError, check_folder
from dch_runner.office import Office

from .support import Installation, git, jail_works, repository

JAIL = jail_works()


class Case(unittest.TestCase):
    session = 'ok'

    def setUp(self):
        self.setup = Installation(session=self.session)
        self.addCleanup(self.setup.close)


class ConfigTests(Case):
    def rejects(self, message):
        with self.assertRaisesRegex(ConfigError, message):
            self.setup.load()

    def test_defaults_and_relative_paths(self):
        config = self.setup.load()
        self.assertEqual((config.timeout_minutes, config.folders[0].depth), (15, 2))
        self.setup.edit(f'path = "{self.setup.code}"', 'path = "../code"')
        self.assertEqual(self.setup.load().folders[0].path, self.setup.code)

    def test_typing_mistakes_are_explained(self):
        self.setup.edit('[[folders]]', '[[folders]]\ndeep = 3')
        self.rejects('opción desconocida: deep')

    def test_insecure_address(self):
        self.setup.edit('https://', 'http://')
        self.rejects('https')

    def test_exposed_token(self):
        (self.setup.file.parent / 'token').chmod(0o644)
        self.rejects('600')

    def test_unknown_provider(self):
        self.setup.edit('"claude"', '"otro"')
        self.rejects('no disponible')

    def test_folders_that_would_expose_credentials(self):
        self.setup.edit(f'path = "{self.setup.code}"', f'path = "{self.setup.root}"')
        self.rejects('privada')
        for folder in (Path.home(), Path('/'), Path.home().parent):
            with self.assertRaises(ConfigError):
                check_folder(Path(os.path.realpath(folder)), [])

    def test_link_to_the_home_folder(self):
        (self.setup.root / 'link').symlink_to(Path.home())
        self.setup.edit(f'path = "{self.setup.code}"', f'path = "{self.setup.root}/link"')
        self.rejects('demasiado amplia')


class CommandTests(Case):
    def call(self, *args, stdin=''):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                patch('sys.stdin', io.StringIO(stdin)):
            code = cli.main(['--config', str(self.setup.file), *args])
        return code, output.getvalue()

    def test_init_creates_a_valid_private_file(self):
        self.setup.file = self.setup.root / 'new/config.toml'
        code, _ = self.call('init', '--office', 'https://office.example.com/', '--name', 'casa', stdin='k' * 43 + '\n')
        self.assertFalse(code)
        self.assertEqual(self.setup.load().office_url, 'https://office.example.com')
        self.assertEqual(self.setup.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.call('init', '--office', 'https://a.example', '--name', 'b', stdin='k' * 43)[0], 1)

    def test_allow_keeps_the_file_valid(self):
        other = repository(self.setup.root / 'other "quoted"')
        code, output = self.call('allow', str(other), '--name', 'otro')
        self.assertFalse(code, output)
        self.assertEqual(self.setup.load().folders[1].path, other)
        before = self.setup.file.read_text()
        for bad in (Path.home(), self.setup.account, other):
            self.assertEqual(self.call('allow', str(bad))[0], 1)
        self.assertEqual(self.setup.file.read_text(), before)

    def test_scan_marks_permission(self):
        repository(self.setup.root / 'elsewhere')
        output = self.call('scan', str(self.setup.root))[1]
        self.assertRegex(output, r'autorizado +\S+/code/app')
        self.assertRegex(output, r'sin permiso +\S+/elsewhere')


class ProjectTests(Case):
    def test_discovery(self):
        repository(self.setup.code / 'team/empty', commit=False)
        repository(self.setup.code / 'node_modules/hidden')
        (self.setup.code / 'loop').symlink_to(self.setup.code)
        found = projects.discover(self.setup.load().folders)
        self.assertEqual(sorted(found), ['code/app', 'code/team/empty'])
        self.assertEqual(found['code/team/empty'].commit, '')
        self.assertFalse(found['code/app'].dirty)
        self.assertEqual(found['code/app'].branch, 'main')

    def test_snapshot_has_only_committed_files_and_inner_links(self):
        app = self.setup.code / 'app'
        (app / 'out').symlink_to('/etc/passwd')
        (app / 'in').symlink_to('README.md')
        git(app, 'add', '.')
        git(app, 'commit', '-qm', 'links')
        (app / 'README.md').write_text('sin commit')
        project = projects.discover(self.setup.load().folders)['code/app']
        self.assertTrue(project.dirty)
        copy = self.setup.root / 'copy'
        projects.snapshot(project, copy)
        self.assertEqual(sorted(item.name for item in copy.iterdir()), ['.gitignore', 'README.md', 'in'])
        self.assertEqual((copy / 'README.md').read_text(), 'Proyecto de prueba')

    def test_repository_cannot_start_programs(self):
        app = self.setup.code / 'app'
        mark = self.setup.root / 'ran'
        git(app, 'config', 'core.fsmonitor', f'touch {mark}')
        projects.discover(self.setup.load().folders)
        self.assertFalse(mark.exists())


class ClaudeTests(unittest.TestCase):
    def test_outcomes(self):
        ok = {'subtype': 'success', 'is_error': False, 'structured_output': {'summary': 'x'}}
        self.assertEqual(claude.outcome(ok), {'summary': 'x'})
        for change, code in (
            ({'structured_output': None}, 'output'),
            ({'is_error': True, 'result': 'Not logged in · Please run /login'}, 'login'),
            ({'is_error': True, 'result': 'You have hit your usage limit'}, 'limit'),
            ({'subtype': 'error_max_turns'}, 'agent'),
        ):
            with self.subTest(code=code), self.assertRaises(claude.AgentError) as caught:
                claude.outcome({**ok, **change})
            self.assertEqual(caught.exception.code, code)

    def test_progress_is_short_printable_text(self):
        message = {'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'uno\n\x1b[31mdos ' + 'x' * 900},
            {'type': 'tool_use', 'name': 'Read', 'input': {'file_path': '/work/a.py'}}]}}
        lines = list(claude.progress(message))
        self.assertTrue(all(line.isprintable() and len(line) <= 300 for line in lines))
        self.assertEqual(lines[1], 'Lee a.py')

    def test_agent_only_gets_reading_tools(self):
        args = claude.card_args(type('A', (), {'model': ''}))
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Glob,Grep')
        self.assertIn('--restricted', args)


@unittest.skipUnless(JAIL, 'bubblewrap is not usable here')
class JailTests(Case):
    def run_card(self, beat=lambda lines: False):
        config = self.setup.load()
        work = self.setup.root / 'work'
        projects.snapshot(projects.discover(config.folders)['code/app'], work)
        files, partial = projects.tree(work)
        with open(os.devnull, 'w') as log, patch.dict(os.environ, {'LEAK': '1'}):
            return claude.write_card(config, config.accounts[0], work, files, partial, log, beat)

    def test_agent_sees_only_the_copy(self):
        lines = []
        card = self.run_card(lambda new: lines.extend(new))
        self.assertEqual(card['summary'], 'visible:; lista:si; Proyecto de prueba')
        self.assertEqual(lines, ['Lee README.md'])

    def test_failures_have_a_reason(self):
        for session, code in (('login', 'login'), ('crash', 'agent'), ('shapeless', 'output')):
            (self.setup.account / 'session').write_text(session)
            with self.subTest(session=session), self.assertRaises(claude.AgentError) as caught:
                self.run_card()
            self.assertEqual(caught.exception.code, code)
            self.tearDownWork()

    def tearDownWork(self):
        import shutil
        shutil.rmtree(self.setup.root / 'work')

    def test_stop_ends_the_program(self):
        (self.setup.account / 'session').write_text('slow')
        with self.assertRaises(claude.Cancelled):
            self.run_card(lambda lines: True)

    def test_sign_in_state(self):
        config = self.setup.load()
        self.assertTrue(claude.signed_in(config, config.accounts[0]))
        (self.setup.account / 'session').unlink()
        self.assertFalse(claude.signed_in(config, config.accounts[0]))

    def test_missing_program(self):
        with self.assertRaises(jail.JailError):
            jail.command(self.setup.load(), 'no-such-program', [], account_home=self.setup.account)


class OfficeTests(Case):
    def test_redirects_never_receive_the_token(self):
        opener = Office(self.setup.load()).opener
        redirect = next(item for item in opener.handlers if type(item).__name__ == '_NoRedirects')
        self.assertIsNone(redirect.redirect_request(None, None, 302, 'x', {}, 'https://other.example'))


if __name__ == '__main__':
    unittest.main()

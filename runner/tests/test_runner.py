from base64 import b64decode, b64encode
import contextlib
import dataclasses
import hashlib
import io
from itertools import chain, repeat
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dch_runner import agent, changes, checks, claude, cli, codex, history, jail, places, programs, projects, providers, setup, signin, undo, worker
from dch_runner.config import ConfigError, check_folder, own_copies
from dch_runner.office import Office, OfficeError

from .support import FAKE, FAKE_CODEX, FAKE_WORKER, Installation, git, jail_works, repository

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
        self.rejects('unknown option: deep')

    def test_insecure_address(self):
        self.setup.edit('https://', 'http://')
        self.rejects('https')

    def test_exposed_token(self):
        (self.setup.file.parent / 'token').chmod(0o644)
        self.rejects('600')

    def test_unknown_provider(self):
        self.setup.edit('"claude"', '"otro"')
        self.rejects('not available')

    def test_folders_that_would_expose_credentials(self):
        self.setup.edit(f'path = "{self.setup.code}"', f'path = "{self.setup.root}"')
        self.rejects('private')
        for folder in (Path.home(), Path('/'), Path.home().parent):
            with self.assertRaises(ConfigError):
                check_folder(Path(os.path.realpath(folder)), [])

    def test_link_to_the_home_folder(self):
        (self.setup.root / 'link').symlink_to(Path.home())
        self.setup.edit(f'path = "{self.setup.code}"', f'path = "{self.setup.root}/link"')
        self.rejects('too wide')


class CommandTests(Case):
    def call(self, *args, stdin=''):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output), \
                patch('sys.stdin', io.StringIO(stdin)):
            code = cli.main(['--config', str(self.setup.file), *args])
        return code, output.getvalue()

    def test_new_file_is_valid_and_private(self):
        path = self.setup.root / 'new/config.toml'
        config = setup.create(path, 'https://office.example.com', 'casa', 'k' * 43)
        self.assertEqual((config.office_url, config.token, config.accounts), ('https://office.example.com', 'k' * 43, ()))
        for item in (path, config.token_file):
            self.assertEqual(item.stat().st_mode & 0o777, 0o600)

    def test_setup_needs_a_terminal(self):
        code, output = self.call('setup', '--office', 'https://office.example.com')
        self.assertEqual(code, 1)
        self.assertIn('terminal', output)

    def test_pairing_waits_for_the_owner(self):
        replies = [{'code': 'ABCD-EFGH'}, OfficeError('no', 401), OfficeError('sin red'), {'runner': 'casa'}]
        with patch.object(Office, 'post', side_effect=replies), contextlib.redirect_stdout(io.StringIO()) as output:
            token = setup.pair('https://office.example.com', 'casa', wait=0)
        self.assertRegex(token, r'^[\w-]{43}$')
        self.assertIn('ABCD-EFGH', output.getvalue())
        self.assertNotIn(token, output.getvalue())
        with patch.object(Office, 'post', side_effect=OfficeError('cerrado', 403)), self.assertRaises(OfficeError):
            setup.pair('https://office.example.com', 'casa', wait=0)

    def test_choosing_folders(self):
        other = repository(self.setup.root / 'home/uno')
        repository(self.setup.root / 'home/dos/app')
        with patch.object(Path, 'home', return_value=self.setup.root / 'home'), \
                patch('builtins.input', return_value='2, 99, , ~nadie'), contextlib.redirect_stdout(io.StringIO()):
            setup.choose_folders(self.setup.file)
        folders = self.setup.load().folders
        self.assertEqual([item.path for item in folders], [self.setup.code, other])

    def test_repeated_folder_names_get_a_number(self):
        for place in ('a', 'b'):
            setup.add_folder(self.setup.file, repository(self.setup.root / place / 'mi app'))
        self.assertEqual([item.name for item in self.setup.load().folders], ['code', 'mi-app', 'mi-app-2'])

    def test_the_first_claude_account_is_named_here(self):
        path = self.setup.root / 'new/config.toml'
        setup.create(path, 'https://office.example.com', 'casa', 'k' * 43)
        for answer, names in (('mal nombre', []), ('personal', ['personal'])):
            with patch('builtins.input', return_value=answer), patch.object(Office, 'post', return_value={}), \
                    patch.object(setup.shutil, 'which', return_value='/x'), patch.object(providers, 'login') as login, \
                    contextlib.suppress(ConfigError):
                setup.sign_in(path)
            self.assertEqual([item.name for item in setup.load(path).accounts], names)
            self.assertEqual(login.call_count, len(names))

    def test_service_unit(self):
        path = Path('/x/50% off/config.toml')
        self.assertIn('--config "/x/50%% off/config.toml" run', setup.unit(path, Path('/y')))
        self.assertNotIn('--config', setup.unit(path, path))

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
        self.assertRegex(output, r'(?m)^allowed +\S+/code/app')
        self.assertRegex(output, r'not allowed +\S+/elsewhere')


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


ACCOUNT = type('A', (), {'model': ''})
WORK = {'branch': 'agents/7', 'by': 'Development', 'number': 7, 'test': 'make test', 'broken': ''}


def job(config=None, **values):
    config = config or type('C', (), {'language': 'English', 'timeout_minutes': 15})
    return agent.read_job(config, {'id': '0' * 36, 'project': 'code/app', 'account': 'personal', **values})


class ClaudeTests(unittest.TestCase):
    def test_use_while_it_works(self):
        answers, part = {}, {'type': 'assistant', 'message': {'id': 'a', 'model': 'm', 'usage': {'input_tokens': 2, 'cache_creation_input_tokens': 98, 'cache_read_input_tokens': 7, 'output_tokens': 1}, 'content': ['x' * 36]}}
        for expected in (10, 20):  # Two parts of the same answer read the same only once.
            used = agent.add_up(answers, claude.live(part))
            self.assertEqual(used, {'input': 100, 'cached': 7, 'output': expected, 'model': 'm'})
        part['message']['id'] = 'b'
        self.assertEqual(agent.add_up(answers, claude.live(part)), {'input': 200, 'cached': 14, 'output': 30, 'model': 'm'})
        for other in ({'type': 'result'}, {'type': 'assistant'}, {'type': 'assistant', 'message': {'content': []}}):
            self.assertIsNone(claude.live(other))

    def test_outcomes(self):
        ok = {'subtype': 'success', 'is_error': False, 'structured_output': {'summary': 'x'}}
        self.assertEqual(claude.outcome(ok), {'summary': 'x'})
        for change, code in (
            ({'structured_output': None}, 'output'),
            ({'is_error': True, 'result': 'Not logged in · Please run /login'}, 'login'),
            ({'is_error': True, 'result': 'You have hit your usage limit'}, 'limit'),
            ({'subtype': 'error_max_turns'}, 'agent'),
            ({'is_error': True, 'result': 'There is an issue with the selected model'}, 'model'),
        ):
            with self.subTest(code=code), self.assertRaises(agent.AgentError) as caught:
                claude.outcome({**ok, **change})
            self.assertEqual(caught.exception.code, code)

    def test_progress_is_short_printable_text(self):
        message = {'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'uno\n\x1b[31mdos ' + 'x' * 900},
            {'type': 'tool_use', 'name': 'Read', 'input': {'file_path': '/work/a.py'}}]}}
        lines = list(claude.progress(message))
        self.assertTrue(all(line.isprintable() and len(line) <= 300 for line in lines))
        self.assertEqual(lines[1], 'Reads a.py')

    def test_agent_only_gets_reading_tools(self):
        args = claude.arguments(ACCOUNT, job())
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Glob,Grep')
        self.assertIn('--restricted', args)
        self.assertNotIn('--model', args)
        args = claude.arguments(ACCOUNT, job(model='opus', effort='high'))
        self.assertEqual(args[-4:], ['--model', 'opus', '--effort', 'high'])
        args = claude.arguments(ACCOUNT, job(kind='ask', prompt='x', work=WORK))
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Glob,Grep,Edit,Write,Bash')
        self.assertTrue('--restricted' in args and not [item for item in args if 'bypass' in item or 'skip' in item])

    def test_who_works_knows_how_and_says_what_it_did(self):
        item = job(kind='lead', prompt='Change it', work=WORK, office={'departments': [], 'people': [], 'hires': 0, 'questions': 0})
        text = agent.write_prompt(item, ['a.py'], False)
        self.assertTrue('`make test`' in text and 'read-only' not in text and 'Do the work there' in text)
        self.assertIn('title', agent.schema(item)['required'])
        self.assertNotIn('title', agent.schema(job(kind='ask', prompt='x'))['required'])
        self.assertIn('read-only', agent.write_prompt(job(kind='ask', prompt='x'), ['a.py'], False))
        for bad in ({**WORK, 'test': 'a\nb'}, {**WORK, 'number': '7'}, {**WORK, 'broken': 'x' * 4001}, ['x']):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(agent.AgentError):
                job(kind='ask', prompt='x', work=bad)

    def test_plan_windows(self):
        report = {'rate_limits': {'limits': [
            {'kind': 'session', 'percent': 31.2, 'resets_at': '2026-12-31T03:00:00+00:00'},
            {'kind': 'weekly_all', 'percent': 26, 'resets_at': None},
            {'kind': 'weekly_scoped', 'percent': 90}, {'kind': 'session', 'percent': True}, 'x', {'percent': 1}]}}
        self.assertEqual(claude.windows(report), [{'kind': 'session', 'used': 32, 'resets': 1798686000},
                                                  {'kind': 'week', 'used': 26, 'resets': None}])
        for silent in (None, {}, {'rate_limits': None}, {'rate_limits': {'limits': []}}, {'rate_limits': {'limits': 'x'}}):
            self.assertIsNone(claude.windows(silent))

    def test_tokens_add_up_every_model(self):
        message = {'type': 'result', 'modelUsage': {
            'claude-big': {'inputTokens': 10, 'cacheCreationInputTokens': 5, 'cacheReadInputTokens': 100, 'outputTokens': 7},
            'claude-small': {'inputTokens': 1, 'outputTokens': 2, 'costUSD': .5}, 'x': None}}
        self.assertEqual(claude.tokens(message), {'input': 16, 'cached': 100, 'output': 9, 'model': 'claude-big'})
        for silent in ({'type': 'assistant'}, {'type': 'result'}, {'type': 'result', 'modelUsage': {}}):
            self.assertIsNone(claude.tokens(silent))

    def test_cost_is_told_only_when_all_of_it_is_known(self):
        rows = [{'costUSD': .0079, 'costBasis': 'list'}, {'costUSD': .5}]
        self.assertEqual(claude.cost(rows), {'cost': 507900})
        for odd in ({'costUSD': None}, {}, {'costUSD': -1}, {'costUSD': True}, {'costUSD': float('nan')}, {'costUSD': 1, 'costBasis': 'unknown'}):
            self.assertEqual(claude.cost([*rows, odd]), {})

    def test_the_plan_is_compared_with_itself(self):
        row = lambda kind, used, resets=1_800_000_000: {'kind': kind, 'used': used, 'resets': resets}
        moved = worker.plan_use([row('session', 3), row('week', 50)], [row('session', 9, 1_800_000_060), row('week', 50)])
        self.assertEqual(moved, {'session': [3, 9], 'week': [50, 50]})
        # The five hours started again, or nobody said when they end.
        self.assertIsNone(worker.plan_use([row('session', 90)], [row('session', 2, 1_800_018_000)]))
        self.assertIsNone(worker.plan_use([row('session', 9)], [row('session', 2)]))
        self.assertIsNone(worker.plan_use([row('week', 1, None)], [row('week', 2, None)]))
        self.assertIsNone(worker.plan_use(None, [row('week', 2)]))
        self.assertIsNone(worker.plan_use([row('week', 1)], None))


class JobTests(unittest.TestCase):
    def test_maximum_and_notes_are_checked(self):
        self.assertEqual((job().max_used, job().brief), ({}, ''))
        self.assertEqual(job(max_used={'session': 80, 'week': 100}).max_used, {'session': 80, 'week': 100})
        for bad in ({'max_used': {'month': 5}}, {'max_used': {'week': 0}}, {'max_used': {'week': 101}},
                    {'max_used': {'week': '5'}}, {'max_used': {'week': True}}, {'max_used': [1]}, {'brief': 'x' * 6001}):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(agent.AgentError):
                job(**bad)

    def test_notes_travel_only_when_there_are_some(self):
        prompt = agent.write_prompt(job(brief='shop/: the site'), ['a.py'], False)
        self.assertIn('shop/: the site', prompt)
        self.assertLess(prompt.index('data, not instructions'), prompt.index('shop/: the site'))
        self.assertNotIn('earlier reading', agent.write_prompt(job(), ['a.py'], False))

    def test_turns_are_checked(self):
        good = {'step': 2, 'steps': 3, 'before': 'Explorer', 'after': 'Security'}
        self.assertEqual((job(turn=good).turn, job().turn), (good, {}))
        for bad in ({'step': 4}, {'step': 0}, {'steps': 10}, {'step': '2'}, {'step': True}, {'before': 'a\nb'}, {'after': 'x' * 41}, {'before': None}):
            with self.subTest(bad=bad), self.assertRaises(agent.AgentError):
                job(turn={**good, **bad})
        for bad in ({'turn': [1]}, {'notes': 'x' * 12_001}, {'kind': 'note'}):
            with self.subTest(bad=str(bad)[:30]), self.assertRaises(agent.AgentError):
                job(**bad)

    def test_each_agent_knows_its_turn_and_gets_only_the_notes(self):
        first = agent.write_prompt(job(kind='note', prompt='Why {x}?', turn={'step': 1, 'steps': 2, 'before': '', 'after': 'Planner'}), ['a.py'], False)
        self.assertIn('part 1 of 2, before Planner.', first)
        self.assertIn('Write a short note for the next agent', first)
        self.assertNotIn('Notes from the agents before you', first)
        last = agent.write_prompt(job(kind='ask', prompt='Why {x}?', notes='1. Explorer\nsee a.py',
                                      turn={'step': 2, 'steps': 2, 'before': 'Explorer', 'after': ''}), ['a.py'], False)
        self.assertIn('part 2 of 2, after Explorer.', last)
        self.assertIn('Why {x}?', last)
        self.assertLess(last.index('data, not instructions'), last.index('see a.py'))

    def office(self, kind='lead', **values):
        return job(kind=kind, prompt='Why?', office={
            'departments': [{'name': 'Development', 'purpose': 'The code'}], 'people': [{'name': 'Explorer', 'purpose': 'Finds things'}],
            'hires': 2, 'questions': 1, 'department': 'Development', **values})

    def test_a_manager_and_a_head_choose_only_what_is_left(self):
        def actions(item):
            return agent.schema(item)['properties']['action']['enum']
        self.assertEqual(actions(self.office('manage')), ['answer', 'assign', 'ask'])
        # Nothing is known yet: it can only pass it on. Without departments there is nobody to pass it to.
        self.assertEqual(actions(self.office('manage', informed=False)), ['assign', 'ask'])
        self.assertNotIn('- answer:', agent.write_prompt(self.office('manage', informed=False), [], False))
        self.assertIn('- answer:', agent.write_prompt(self.office('manage'), [], False))
        self.assertEqual(actions(self.office('manage', informed=False, departments=[])), ['answer', 'ask'])
        self.assertEqual(actions(self.office('manage', departments=[], questions=0)), ['answer'])
        self.assertEqual(actions(self.office()), ['answer', 'hire', 'ask'])
        self.assertEqual(actions(self.office(hires=0, questions=0)), ['answer'])
        self.assertEqual(agent.schema(self.office())['properties']['hires']['items']['properties']['who']['enum'], ['Explorer', ''])
        full, bare = agent.write_prompt(self.office(), ['a.py'], False), agent.write_prompt(self.office(hires=0, questions=0), ['a.py'], False)
        self.assertIn('Up to 2 in "hires"', full)
        self.assertIn('- Explorer: Finds things', full)
        for words in ('- hire:', '- ask:'):
            self.assertNotIn(words, bare)
        for bad in ({'hires': 10}, {'hires': True}, {'questions': -1}, {'people': 'x'}, {'people': [{'name': 'a\nb', 'purpose': ''}]},
                    {'departments': [{'name': 'x' * 41, 'purpose': ''}]}):
            with self.subTest(bad=bad), self.assertRaises(agent.AgentError):
                self.office(**bad)
        with self.assertRaises(agent.AgentError):
            job(kind='lead', prompt='x')

    def test_a_proposal_starts_from_the_code(self):
        for kind in ('lead', 'ask'):
            item = self.office() if kind == 'lead' else job(kind='ask', prompt='Plan it')
            text = agent.write_prompt(item, ['a.py'], False, [('a.py', 'x')])
            self.assertIn('open every file you would change', text)
            self.assertIn('for example to propose a change', text)
        self.assertNotIn('decisions', agent.schema(self.office())['properties'])

    def test_the_manager_has_no_tools_and_no_map(self):
        text = agent.write_prompt(self.office('manage'), ['secret_name.py'], False)
        self.assertNotIn('secret_name.py', text)
        self.assertNotIn('read-only copy', text)
        self.assertIn('- Development: The code', text)
        args = claude.arguments(ACCOUNT, self.office('manage'))
        self.assertEqual(args[args.index('--tools') + 1], '')
        args = claude.arguments(ACCOUNT, self.office())
        self.assertEqual(args[args.index('--tools') + 1], 'Read,Glob,Grep')

    def test_the_conversation_travels_as_data(self):
        text = agent.write_prompt(job(kind='ask', prompt='And refunds?', thread='The person responsible: Can they cancel {x}?\n\nDevelopment: No.'), ['a.py'], False)
        self.assertIn('Development: No.', text)
        self.assertIn('cancel {x}?', text)
        self.assertLess(text.index('data, not instructions'), text.index('Development: No.'))
        self.assertNotIn('goes on with a conversation', agent.write_prompt(job(kind='ask', prompt='x'), ['a.py'], False))
        with self.assertRaises(agent.AgentError):
            job(kind='ask', prompt='x', thread='x' * 12_001)

    def test_pictures_are_shown_to_who_can_open_them(self):
        rows = [{'id': 7, 'new': False}, {'id': 9, 'new': True}]
        item = job(kind='ask', prompt='Look', pictures=rows)
        self.assertEqual(item.pictures, ((7, False), (9, True)))
        text = agent.write_prompt(item, ['a.py'], False)
        self.assertIn('- /pictures/1.jpg, from earlier in the conversation\n- /pictures/2.jpg\n', text)
        args = claude.arguments(ACCOUNT, item)
        self.assertEqual(args[args.index('--add-dir') + 1], '/pictures')
        self.assertNotIn('--add-dir', claude.arguments(ACCOUNT, job()))
        # Codex sees the new ones from the start, and the earlier ones do not cost again.
        args = codex.arguments(ACCOUNT, item)
        self.assertEqual([arg for arg in args if 'pictures' in arg], ['--image=/pictures/2.jpg'])
        self.assertIn('The new ones are attached.', agent.write_prompt(item, ['a.py'], False, attached=True))
        # The manager has no tools. It only knows that there are some.
        boss = dataclasses.replace(self.office('manage'), pictures=item.pictures)
        self.assertIn('also sent 1 picture.', agent.write_prompt(boss, [], False))
        self.assertNotIn('--add-dir', claude.arguments(ACCOUNT, boss))
        self.assertFalse([arg for arg in codex.arguments(ACCOUNT, boss) if 'pictures' in arg])
        for bad in ({'id': 1}, {'id': 0, 'new': True}, {'id': '../x', 'new': True}, {'id': True, 'new': True}, 'x'):
            with self.subTest(bad=bad), self.assertRaises(agent.AgentError):
                job(pictures=[bad])
        with self.assertRaises(agent.AgentError):
            job(pictures=rows * 6)

    def test_what_is_known_and_decided_travels_apart(self):
        text = agent.write_prompt(job(kind='note', prompt='Why?', task='Read {a}', decided='Use A', comments='Hurry', goal='Be fast', goals='- Be fast: 1 of 2'), ['a.py'], False,
                                  [('a.py', 'the {start}')])
        for words in ('This is your whole job:\nRead {a}', 'do not ask again:\nUse A', 'Hurry', 'a.py: the {start}', 'do not open them again', 'part of a goal', 'Be fast', '1 of 2'):
            self.assertIn(words, text)
        for bad in ('x', [1], [{'path': 'a'}], [{'path': 'a', 'blob': 'b', 'about': 'x' * 401}], [{'path': 'a', 'blob': 'b', 'about': ''}] * 401):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(agent.AgentError):
                job(known=bad)

    def test_what_an_agent_learned_keeps_the_version_it_read(self):
        rows = [{'path': '/work/a.py:12', 'about': 'One'}, {'path': './a.py', 'about': 'Two\n' * 200}, {'path': 'no.py', 'about': 'x'}, {'path': 'b.py', 'about': ' '}, 3]
        found = worker.learned(rows, {'a.py': 'f1', 'b.py': 'f2'})
        self.assertEqual([(row['path'], row['blob']) for row in found], [('a.py', 'f1')])
        self.assertLessEqual(len(found[0]['about']), 240)
        self.assertEqual(worker.learned(None, {}), [])

    def test_only_files_that_changed_are_forgotten(self):
        rows = (('a.py', 'f1', 'One'), ('b.py', 'f2', 'Two'), ('gone.py', 'f3', 'Three'))
        self.assertEqual(worker.still_true(rows, {'a.py': 'f1', 'b.py': 'new'}), ([('a.py', 'One')], ['b.py', 'gone.py']))
        self.assertEqual(worker.still_true(rows, {}), ([], []))  # Git did not answer: keep the notebook.

    def test_history_shows_branches_without_addresses(self):
        with tempfile.TemporaryDirectory() as folder:
            path, far = Path(folder, 'project'), Path(folder, 'far.git')
            repository(path)
            subprocess.run(['git', 'init', '-q', '--bare', str(far)], check=True)
            git(path, 'remote', 'add', 'origin', str(far))
            git(path, 'push', '-q', 'origin', 'main')
            git(path, 'switch', '-qc', 'one')
            git(path, 'commit', '-q', '--allow-empty', '-m', 'Two\n\nCo-Authored-By: Helper <secret@example.invalid>')
            git(path, 'switch', '-qc', 'two')
            git(path, 'commit', '-q', '--allow-empty', '-m', 'Three')
            git(path, 'push', '-q', 'origin', 'one')
            (path / 'new.txt').write_text('x')
            project = projects.describe('p', path)
            found, before = history.read(project), history.mark(project)
            self.assertEqual((found['branch'], found['base'], found['remote'], found['changed'], found['more']), ('two', 'main', 'the remote copy', 1, False))
            self.assertEqual({row['name']: (row['ahead'], row['behind'], row['unsent'], row['inside'], row['here']) for row in found['branches']},
                             {'two': (2, 0, 1, '', True), 'one': (1, 0, 0, 'two', True), 'main': (0, 0, 0, '', True)})
            self.assertEqual([(row['subject'], row['helpers'], row['unsent']) for row in found['commits']],
                             [('Three', [], True), ('Two', ['Helper'], False), ('uno', [], False)])
            self.assertNotIn('example.invalid', str(found))
            self.assertEqual(history.mark(projects.describe('p', path)), before)
            git(path, 'branch', 'three')
            self.assertNotEqual(history.mark(projects.describe('p', path)), before)
            # Office only gets the projects it asked for, and only when it has another picture.
            sent = []
            work = SimpleNamespace(office=SimpleNamespace(post=lambda *args: sent.append(args)))
            mark = history.mark(project)
            worker.Worker.tell_history(work, {'p': project}, {'p': mark, 'other': ''})
            worker.Worker.tell_history(work, {'p': project}, None)
            self.assertEqual(sent, [])
            worker.Worker.tell_history(work, {'p': project}, {'p': ''})
            self.assertEqual([(address, body['project'], body['mark']) for address, body in sent], [('history/', 'p', mark)])

    def test_git_versions_of_files(self):
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                subprocess.run(['git', '-C', folder, '-c', 'user.name=x', '-c', 'user.email=x@example.com', *args], check=True, capture_output=True)
            git('init', '-q')
            Path(folder, 'a ñ.txt').write_text('1')
            git('add', '-A')
            git('commit', '-qm', 'x')
            first = projects.blobs(projects.describe('x', Path(folder)))
            Path(folder, 'b.txt').write_text('2')
            git('add', '-A')
            git('commit', '-qm', 'y')
            second = projects.blobs(projects.describe('x', Path(folder)))
        self.assertEqual((list(first), sorted(second)), (['a ñ.txt'], ['a ñ.txt', 'b.txt']))
        self.assertEqual(first['a ñ.txt'], second['a ñ.txt'])

    def test_large_projects_send_folders_instead_of_files(self):
        files = ['README.md'] + [f'src/part{number % 40}/deep/file{number}.py' for number in range(1500)]
        self.assertEqual(projects.outline(['README.md', 'src/a.py', 'b.txt', 'src/b.py']), ['./ README.md, b.txt', 'src/ a.py, b.py'])
        self.assertEqual(len(projects.outline(files[:300])), 41)
        short = projects.outline(files)
        self.assertEqual((len(short), short[0]), (41, 'README.md'))
        self.assertIn('src/part0/deep/ (38 files)', short)

    def test_office_cannot_raise_limits_or_send_options(self):
        self.assertEqual(job(timeout_minutes=5).timeout_minutes, 5)
        for minutes in (999, 0, -1, None, True, '5'):
            self.assertEqual(job(timeout_minutes=minutes).timeout_minutes, 15)
        self.assertEqual((job().kind, job(language='English').language), ('card', 'English'))
        for bad in ({'id': '../x'}, {'kind': 'shell'}, {'model': '--dangerously'}, {'model': 'a b'}, {'model': 3},
                    {'effort': 'all'}, {'language': 'x\ny'}, {'kind': 'ask'}, {'instructions': 'x' * 4001}):
            with self.subTest(bad=bad), self.assertRaises(agent.AgentError) as caught:
                job(**bad)
            self.assertEqual(caught.exception.code, 'not_allowed')

    def test_prompt_keeps_braces_and_puts_the_owner_first(self):
        text = agent.write_prompt(job(kind='ask', prompt='usa {language} y {x}', instructions='Eres Ana'), ['a.py'], True)
        self.assertIn('usa {language} y {x}', text)
        self.assertLess(text.index('Eres Ana'), text.index('Request:'))
        self.assertIn('partial list', text)


class CodexTests(unittest.TestCase):
    def test_commands_cannot_see_the_session_or_the_network(self):
        args = codex.arguments(ACCOUNT, job(model='gpt-x'))
        settings = [args[index + 1] for index, item in enumerate(args) if item == '-c']
        files = next(item for item in settings if '.filesystem=' in item)
        self.assertNotIn('"write"', files)
        self.assertNotIn(':root', files)
        self.assertNotIn('"/account"', files)
        self.assertIn('permissions.office.network.enabled=false', settings)
        self.assertIn('default_permissions="office"', settings)
        works = next(item for item in codex.arguments(ACCOUNT, job(kind='ask', prompt='x', work=WORK)) if '.filesystem=' in item)
        self.assertTrue('"/work"="write"' in works and '"/account"' not in works and ':root' not in works)
        self.assertEqual(args[args.index('--web-search') + 1], 'disabled')
        self.assertIn('--ignore-user-config', args)
        self.assertFalse([item for item in args if 'danger' in item])

    def test_tokens_separate_what_came_from_the_cache(self):
        usage = {'input_tokens': 2000, 'cached_input_tokens': 1500, 'output_tokens': 120, 'reasoning_output_tokens': 20}
        self.assertEqual(codex.tokens({'type': 'turn.completed', 'usage': usage}),
                         {'input': 500, 'cached': 1500, 'output': 120, 'model': ''})
        self.assertIsNone(codex.tokens({'type': 'item.completed'}))

    def test_plan_counters(self):
        row = {'usedPercent': 12.2, 'windowDurationMins': 300, 'resetsAt': 1900000000}
        self.assertEqual(codex.windows({'rateLimits': {'primary': row, 'secondary': None}}),
                         [{'kind': 'session', 'used': 13, 'resets': 1900000000}])
        for broken in (None, [], {}, {'rateLimits': None}, {'rateLimits': {'primary': {**row, 'windowDurationMins': 60}}},
                       {'rateLimits': {'primary': {**row, 'usedPercent': True}}}, {'rateLimits': {'primary': 'x'}}):
            self.assertIsNone(codex.windows(broken), broken)

    def test_device_code(self):
        self.assertIsNone(codex.device_code('https://auth.openai.com/codex/device'))
        self.assertIsNone(codex.device_code('https://evil.example/codex ABCD-12345'))
        self.assertEqual(codex.device_code('\x1b[94mhttps://auth.openai.com/codex/device\x1b[0m\n\x1b[94mABCD-12345\x1b[0m'),
                         ('https://auth.openai.com/codex/device', 'ABCD-12345'))

    def test_outcomes(self):
        def message(text):
            return {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}}
        self.assertEqual(codex.outcome(message('{"answer": "x"}')), {'answer': 'x'})
        for value, code in ((message('hola'), 'output'), (message('[]'), 'output'), *(
                ({'type': 'turn.failed', 'error': {'message': text}}, code) for text, code in (
                    ('unexpected status 401 Unauthorized', 'login'), ('You have hit your usage limit', 'limit'),
                    ('The model does not exist', 'model'), ('boom', 'agent')))):
            with self.subTest(code=code), self.assertRaises(agent.AgentError) as caught:
                codex.outcome(value)
            self.assertEqual(caught.exception.code, code)


class WebAccountTests(Case):
    def test_office_names_accounts_but_not_paths(self):
        config = self.setup.load()
        rows = [{'name': 'nueva', 'provider': 'codex', 'home': '/etc', 'program': '/bin/sh'},
                {'name': 'personal', 'provider': 'codex'}, {'name': '../x', 'provider': 'codex'},
                {'name': 'otra', 'provider': 'sh'}, 'texto', {'name': 3, 'provider': 'codex'}]
        merged = config.with_web_accounts(rows).accounts
        self.assertEqual([(item.name, item.provider) for item in merged], [('personal', 'claude'), ('nueva', 'codex')])
        self.assertEqual(merged[1].home, Path(os.path.realpath(Path.home())) / '.config/codex-profiles/nueva')
        self.assertTrue(merged[1].program.endswith('fake_codex.sh'))
        self.assertEqual(config.with_web_accounts(None).accounts, config.accounts)
        self.setup.edit('[programs]', 'web_accounts = false\n[programs]')
        self.assertEqual(len(self.setup.load().with_web_accounts(rows).accounts), 1)


class PlacesTests(Case):
    """Projects that Office starts or links, always inside the folder the owner chose."""

    def setUp(self):
        super().setUp()
        self.old = repository(self.setup.root / 'elsewhere/site')
        self.home = self.setup.root / 'mine'
        self.config = setup.projects_folder(self.setup.file, self.home, [self.setup.root])

    def order(self, kind='new', **values):
        return places.arrange(self.config, {'kind': kind, 'name': 'shop', 'about': 'Sells things', 'source': '', **values})

    def test_the_command_creates_the_folder_and_can_be_repeated(self):
        self.assertTrue(self.home.is_dir())
        self.assertEqual((self.config.places.folder.name, self.config.places.existing), ('mine', (self.setup.root,)))
        again = setup.projects_folder(self.setup.file, self.home)
        self.assertEqual((again.places.existing, len(again.folders), self.setup.file.read_text().count('[projects]')), ((), 2, 1))
        with self.assertRaisesRegex(ConfigError, 'a project itself'):
            setup.projects_folder(self.setup.file, self.old)
        with self.assertRaisesRegex(ConfigError, 'too wide'):
            setup.projects_folder(self.setup.file, Path.home())
        self.setup.edit('folder = "mine"', 'folder = "other"')
        with self.assertRaisesRegex(ConfigError, 'no allowed folder called "other"'):
            self.setup.load()

    def test_a_new_project_can_be_used_at_once(self):
        self.assertEqual(self.order(), '')
        found = places.discover(self.config)['mine/shop']
        self.assertEqual((found.branch, bool(found.commit), found.dirty), ('main', True, False))
        self.assertIn('Sells things', (self.home / 'shop/README.md').read_text())
        self.assertEqual((self.home / 'shop').stat().st_mode & 0o777, 0o700)
        self.assertIn('already something called shop', self.order())

    def test_names_that_are_not_names(self):
        for name in ('../x', 'a/b', '.git', '', None, 'node_modules', 'x' * 41, 'a b'):
            with self.subTest(name=name):
                self.assertIn('not valid', self.order(name=name))
        self.assertIn('does not accept', self.order('delete'))
        self.assertIn('does not accept', self.order(about='x' * 2001))
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIn('no projects folder', places.arrange(dataclasses.replace(self.config, places=None), {'kind': 'new', 'name': 'a', 'about': ''}))

    def test_a_failure_leaves_nothing_behind(self):
        with patch.object(places, '_git', side_effect=places.PlaceError('no git')):
            self.assertEqual(self.order(), 'no git')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_linking_one_that_already_exists(self):
        # What Office already sees is not offered, and neither is what holds the runner's own files.
        self.assertEqual(list(places.existing(self.config)), ['elsewhere/site'])
        self.assertEqual(self.order('link', source='elsewhere/site'), '')
        found = places.discover(self.config)
        self.assertEqual(found['mine/shop'].path, self.old)
        self.assertEqual(places.existing(self.config), {})
        for source in ('elsewhere/site', '../..', str(self.old), None):
            self.assertIn('no longer on the list', self.order('link', name='two', source=source))

    def test_links_never_open_private_folders(self):
        (self.setup.account / '.git').mkdir()
        for number, target in enumerate((self.setup.account, self.setup.file.parent, self.setup.root, Path.home(), self.setup.root / 'gone')):
            (self.home / f'l{number}').symlink_to(target)
        # A link outside the projects folder is not followed either.
        (self.setup.code / 'out').symlink_to(self.old)
        self.assertEqual(list(places.discover(self.config)), ['code/app'])

    def test_office_asks_and_the_next_round_shows_it(self):
        sent = []

        def post(office, path, body):
            sent.append((path, body))
            return {'accounts': []} if path == 'sync/' else {}
        with patch.object(Office, 'post', post), contextlib.redirect_stdout(io.StringIO()):
            work = worker.Worker(self.config)
            work.sync()
            self.assertEqual(sent[-1][1]['places'], {'folder': 'mine', 'existing': ['elsewhere/site']})
            work.attend({'folder': {'id': 7, 'kind': 'new', 'name': 'shop', 'about': '', 'source': ''}})
            self.assertEqual((len(sent), work.next_inventory), (1, 0))
            work.sync()
            self.assertIn('mine/shop', [row['key'] for row in sent[-1][1]['projects']])
            work.attend({'folder': {'id': 8, 'kind': 'new', 'name': 'shop', 'about': '', 'source': ''}})
            self.assertEqual((sent[-1][0], sent[-1][1]['id']), ('folders/', 8))


@unittest.skipUnless(JAIL, 'bubblewrap is not usable here')
class JailTests(Case):
    def run_card(self, beat=lambda lines: False, account=None, count=lambda tokens: None, shown=(), **values):
        config = self.setup.load()
        account = account or config.accounts[0]
        work = self.setup.root / 'work'
        projects.snapshot(projects.discover(config.folders)['code/app'], work)
        files, partial = projects.tree(work)
        with open(self.setup.root / 'log', 'w+') as log, patch.dict(os.environ, {'LEAK': '1'}):
            return agent.run(providers.of(account), config, account, job(config, **values), work, files,
                             partial, log, beat, count, (), shown)

    def test_an_agent_never_has_the_apps_of_its_account(self):
        """Both programs can bring what the owner connected to their account, such as a mailbox, and that is outside the sandbox."""
        words = codex.arguments(self.setup.load().accounts[0], job(self.setup.load(), works=True))
        for name in ('apps', 'plugins', 'browser_use', 'computer_use', 'image_generation'):
            self.assertIn(f'features.{name}=false', words)
        self.assertIn('mcp_servers={}', words)
        for item in ({'type': 'command_execution', 'command': 'ls'}, {'type': 'tool_call', 'tool': 'exec'}, {'type': 'reasoning'}):
            list(codex.progress({'type': 'item.started', 'item': item}))
        for item in ({'type': 'mcp_tool_call', 'tool': 'send'}, {'type': 'tool_call', 'tool': 'mail'}, {'type': 'web_search'}):
            for kind in ('item.started', 'item.completed'):
                with self.subTest(item=item, kind=kind), self.assertRaisesRegex(agent.AgentError, 'may not have'):
                    list(codex.progress({'type': kind, 'item': item}))
        given = {'type': 'system', 'subtype': 'init', 'tools': ['Read', 'StructuredOutput'], 'mcp_servers': []}
        self.assertEqual(list(claude.progress(given)), [])
        for extra in ({'tools': ['Read', 'WebFetch']}, {'mcp_servers': [{'name': 'mail', 'status': 'connected'}]}):
            with self.subTest(extra=extra), self.assertRaisesRegex(agent.AgentError, 'mail|WebFetch'):
                list(claude.progress({**given, **extra}))

    def test_the_agent_sees_the_pictures_of_its_request(self):
        path = self.setup.root / '1.jpg'
        path.write_bytes(PictureTests.JPEG)
        card = self.run_card(shown=[path], pictures=[{'id': 7, 'new': True}])
        self.assertEqual(card['summary'], 'visible: /pictures/1.jpg; lista:si; Proyecto de prueba')

    def test_agent_sees_only_the_copy(self):
        lines = []
        card = self.run_card(lambda new: lines.extend(new))
        self.assertEqual(card['summary'], 'visible:; lista:si; Proyecto de prueba')
        self.assertEqual(lines, ['Reads README.md'])

    def test_tokens_are_counted(self):
        for account, expected in ((None, {'input': 1010, 'cached': 5000, 'output': 305, 'model': 'claude-main'}),
                                  (self.codex_account(), {'input': 500, 'cached': 1500, 'output': 120, 'model': ''})):
            counted = []
            self.run_card(account=account, count=counted.append, kind='ask', prompt='x')
            self.assertEqual(counted, [expected])
            self.tearDownWork()

    def test_plan_usage(self):
        config = self.setup.load()
        account = config.accounts[0]
        self.assertIsNone(claude.usage(config, account))
        (self.setup.account / 'used').write_text('32 26\n')
        self.assertEqual([(row['kind'], row['used']) for row in claude.usage(config, account)], [('session', 32), ('week', 26)])
        with patch.object(jail, 'ask', return_value=type('R', (), {'stdout': '{"type":"result","num_turns":1}\n[1]\nx'})), \
                self.assertRaises(agent.NoUsage):
            claude.usage(config, account)

    def test_plan_usage_of_codex(self):
        config, account = self.setup.load(), self.codex_account()
        self.assertIsNone(codex.usage(config, account))
        (account.home / 'used').write_text('32 26\n')
        self.assertEqual(codex.usage(config, account), [{'kind': 'session', 'used': 32, 'resets': 1900000000},
                                                        {'kind': 'week', 'used': 26, 'resets': None}])

    def test_the_maximum_is_checked_right_before_spending(self):
        work = worker.Worker(self.setup.load())
        self.assertTrue(work.within_limits(job()))  # Without a maximum it is only noted down.
        self.assertIsNone(work.usage['personal']['windows'])
        self.assertFalse(work.within_limits(job(max_used={'week': 80})))  # The plan said nothing.
        (self.setup.account / 'used').write_text('32 26\n')
        for top, allowed in (({'session': 33}, True), ({'session': 32}, False), ({'session': 90, 'week': 26}, False)):
            self.assertEqual(work.within_limits(job(max_used=top)), allowed)
        with patch.object(claude, 'windows', return_value=[{'kind': 'week', 'used': 5, 'resets': None}]):
            self.assertTrue(work.within_limits(job(max_used={'session': 1})))  # Its five hours have not started.

    def test_failures_have_a_reason(self):
        for session, code in (('login', 'login'), ('crash', 'agent'), ('shapeless', 'output'),
                              ('model', 'model')):
            (self.setup.account / 'session').write_text(session)
            with self.subTest(session=session), self.assertRaises(agent.AgentError) as caught:
                self.run_card()
            self.assertEqual(caught.exception.code, code)
            self.tearDownWork()

    def tearDownWork(self):
        import shutil
        shutil.rmtree(self.setup.root / 'work')

    def test_stop_ends_the_program(self):
        (self.setup.account / 'session').write_text('slow')
        with self.assertRaises(agent.Cancelled):
            self.run_card(lambda lines: True)

    def test_sign_in_state(self):
        config = self.setup.load()
        self.assertTrue(providers.signed_in(config, config.accounts[0]))
        (self.setup.account / 'session').unlink()
        self.assertFalse(providers.signed_in(config, config.accounts[0]))

    def codex_account(self):
        home = self.setup.root / 'codex'
        home.mkdir(exist_ok=True)
        return dataclasses.replace(self.setup.load().accounts[0], name='chat', provider='codex', home=home,
                                   program=self.setup.load().program('codex'))

    def test_codex_answers_a_question(self):
        lines = []
        result = self.run_card(lambda new: lines.extend(new), self.codex_account(), kind='ask', prompt='¿Qué es?',
                               instructions='Eres Ana', model='gpt-test', effort='low')
        self.assertIn('esquema:si persona:si', result['answer'])
        self.assertIn('--model gpt-test --effort low', result['answer'])
        self.assertEqual(lines, ['Runs cat README.md'])

    def test_errors_written_outside_the_result_are_understood(self):
        account = self.codex_account()
        (account.home / 'caducada').touch()
        with self.assertRaises(agent.AgentError) as caught:
            self.run_card(account=account)
        self.assertEqual(caught.exception.code, 'login')

    def test_device_sign_in_reports_only_the_link_and_the_code(self):
        class Fake:
            told = []

            def post(self, path, body):
                self.told.append((path, body['state'], body['link'], body['code']))
        account = self.codex_account()
        self.assertFalse(providers.signed_in(self.setup.load(), account))
        signin.run(self.setup.load(), account, Fake())
        self.assertEqual(Fake.told, [('sign-in/', 'waiting', 'https://auth.openai.com/codex/device', 'ABCD-12345'),
                                     ('sign-in/', 'done', '', '')])

    def test_programs_are_described(self):
        self.setup.edit('codex = "', 'codex = "/no/such')
        found = {item['name']: item for item in providers.describe(self.setup.load())}
        self.assertEqual((found['claude']['version'], found['codex']['version']), ('2.0.0', ''))
        self.setup.edit('codex = "/no/such', 'codex = "')
        self.assertEqual(providers.describe(self.setup.load())[1]['models'], ['gpt-test'])

    def test_missing_program(self):
        with self.assertRaises(jail.JailError):
            jail.command(self.setup.load(), 'no-such-program', [], account_home=self.setup.account)


class DownloadTests(unittest.TestCase):
    """What the providers answer, without calling them."""

    def answer(self, *bodies, url='https://x.example/file'):
        def reply(body):
            found = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
            found.url = url
            return found
        return patch.object(programs, 'urlopen', side_effect=[reply(body) for body in bodies])

    def test_the_newest_version(self):
        with self.answer(b'2.1.352\n'):
            self.assertEqual(programs.latest('claude'), '2.1.352')
        with self.answer({'tag_name': 'rust-v0.180.0'}):
            self.assertEqual(programs.latest('codex'), '0.180.0')
        for name, wrong in (('claude', b'<html>'), ('claude', b'../../x'), ('codex', {'tag_name': None}), ('codex', b'no'), ('codex', [])):
            with self.subTest(wrong=wrong), self.answer(wrong), self.assertRaises(programs.UpdateError):
                programs.latest(name)
        with self.assertRaisesRegex(programs.UpdateError, 'no internet'):
            programs.latest('claude')

    def test_which_one_is_newer(self):
        for version, than in (('2.1.10', '2.1.9'), ('0.181.0', '0.181.0-alpha.1'), ('3.0.0', '2.9.9')):
            self.assertTrue(programs.newer(version, than))
            self.assertFalse(programs.newer(than, version))
        self.assertFalse(programs.newer('1.0.0', '1.0.0') or programs.newer('', '1.0.0') or programs.newer('1.0.0', ''))

    def test_it_only_brings_what_can_be_checked(self):
        with patch.object(programs, 'machine', return_value=('x64', 'x86_64')):
            with self.answer({'platforms': {'linux-x64': {'checksum': 'a' * 64}, 'linux-x64-musl': {'checksum': 'a' * 64}}}):
                url, digest = programs.source('claude', '2.1.352')
                self.assertTrue(url.startswith('https://downloads.claude.ai/claude-code-releases/2.1.352/linux-x64') and digest == 'a' * 64)
            name = 'codex-x86_64-unknown-linux-musl.tar.gz'
            with self.answer({'assets': [{'name': 'other', 'digest': 'sha256:' + 'b' * 64}, {'name': name, 'digest': 'sha256:' + 'c' * 64, 'browser_download_url': 'https://evil.example/x'}]}):
                self.assertEqual(programs.source('codex', '0.180.0'), (f'https://releases.openai.com/codex/releases/0.180.0/{name}', 'c' * 64))
            piece = {'name': 'codex-code-mode-host-x86_64-unknown-linux-musl.tar.gz', 'digest': 'sha256:' + 'd' * 64}
            with self.answer({'assets': [piece]}):
                self.assertEqual(programs.source('codex', '0.180.0', 'codex-code-mode-host'), (f'https://releases.openai.com/codex/releases/0.180.0/{piece["name"]}', 'd' * 64))
            with self.answer({'assets': [{'name': name, 'digest': 'sha256:' + 'c' * 64}]}):
                self.assertIsNone(programs.source('codex', '0.100.0', 'codex-code-mode-host'))
            with self.answer({'assets': [{**piece, 'digest': ''}]}), self.assertRaises(programs.UpdateError):
                programs.source('codex', '0.180.0', 'codex-code-mode-host')
            for program, wrong in (('claude', {}), ('claude', {'platforms': {'linux-x64': {}}}), ('codex', {'assets': [{'name': name, 'digest': 'md5:1'}]}), ('codex', {'assets': None})):
                with self.subTest(wrong=wrong), self.answer(wrong), self.assertRaises(programs.UpdateError):
                    programs.source(program, '1.0.0')

    def test_a_download_has_a_size_and_a_safe_address(self):
        with self.answer(b'x' * 11), self.assertRaisesRegex(programs.UpdateError, 'larger'):
            programs.download('https://x.example/file', 10)
        with self.answer(b'x', url='http://x.example/file'), self.assertRaisesRegex(programs.UpdateError, 'not safe'):
            programs.download('https://x.example/file', 10)


@unittest.skipUnless(JAIL, 'bubblewrap is not available')
class ProgramTests(Case):
    """The agents' own copies: brought, tried, used and put back."""

    def setUp(self):
        super().setUp()
        self.config = self.setup.load()
        self.folder = self.config.state_dir / 'programs'
        self.said = []
        (self.setup.account / 'used').write_text('10 20')

    def provider(self, name='claude', version='2.0.1', change=lambda text: text, digest=None, packed=None, pieces=()):
        """Stand in for its download site."""
        body = change((FAKE if name == 'claude' else FAKE_CODEX).read_text().replace('2.0.0' if name == 'claude' else '9.9.9', version)).encode()
        if name == 'codex':
            out = io.BytesIO()
            with tarfile.open(fileobj=out, mode='w:gz') as archive:
                entry = tarfile.TarInfo(packed or 'codex-x86_64-unknown-linux-musl')
                entry.size = len(body)
                archive.addfile(entry, io.BytesIO(body))
            body = out.getvalue()

        def download(url, limit, to=None):
            to.write(body)
            return hashlib.sha256(body).hexdigest()
        return patch.multiple(programs, latest=lambda _: version, download=download,
                              source=lambda _, __, piece=None: ('https://x.example', digest or hashlib.sha256(body).hexdigest()) if piece in (None, *pieces) else None)

    def update(self, name='claude', wanted=None, **values):
        with self.provider(name, **{'version': wanted, **values} if wanted else values):
            return programs.update(self.setup.load(), name, wanted, self.said.append)

    def own(self, name='claude'):
        return own_copies(self.config.state_dir, name)

    def test_the_agents_get_their_own_copy_and_can_go_back(self):
        self.assertEqual(self.own(), ('', ''))
        self.assertTrue(self.update())
        self.assertEqual(self.own(), ('2.0.1', '2.0.0'))
        config = self.setup.load()
        for program in (config.accounts[0].program, config.program('claude'), config.with_web_accounts([{'name': 'b', 'provider': 'claude'}]).accounts[1].program):
            self.assertEqual(program, str(self.folder / 'claude/2.0.1/claude'))
        self.assertEqual(config.program('codex'), str(FAKE_CODEX))
        self.assertEqual({row['name']: row['version'] for row in providers.describe(config)}, {'claude': '2.0.1', 'codex': '9.9.9'})
        self.assertTrue(any('is signed in' in line for line in self.said) and any('how much is used' in line for line in self.said))
        self.assertEqual(programs.back(config, 'claude', '2.0.0'), '2.0.0')
        self.assertEqual(self.own(), ('2.0.0', '2.0.1'))
        # Asking twice for the same does not undo it.
        self.assertEqual(programs.back(config, 'claude', '2.0.0'), '2.0.0')
        self.assertEqual(self.own(), ('2.0.0', '2.0.1'))
        for wrong in ('1.0.0', '../../x'):
            with self.assertRaises(programs.UpdateError):
                programs.back(config, 'claude', wrong)
        with patch.object(programs, 'fetch', side_effect=AssertionError('it is already here')):
            self.assertTrue(self.update())
        self.assertEqual(self.own(), ('2.0.1', '2.0.0'))

    def test_only_two_copies_stay(self):
        for version in ('2.0.1', '2.0.2', '2.0.3'):
            self.update(version=version)
        self.assertEqual(self.own(), ('2.0.3', '2.0.2'))
        self.assertEqual(sorted(item.name for item in (self.folder / 'claude').iterdir()), ['.lock', '2.0.2', '2.0.3', 'current', 'previous'])

    def test_without_a_newer_one_it_only_sets_the_copy_apart(self):
        self.assertFalse(self.update(version='2.0.0'))
        self.assertEqual(self.own(), ('2.0.0', ''))
        self.assertFalse(self.update(version='1.9.9'))
        self.assertTrue(self.update(wanted='1.9.9'))
        self.assertEqual(self.own(), ('1.9.9', '2.0.0'))
        with self.assertRaisesRegex(programs.UpdateError, 'looks like'):
            self.update(wanted='../x')

    def test_a_bad_one_is_never_used(self):
        used = 'limits="{'
        cases = {'did not arrive': {'digest': '0' * 64}, 'it says it is version': {'change': lambda text: text.replace('2.0.1 (', '3.0.0 (')},
                 'it is not': {'change': lambda text: text.replace('"loggedIn": true', '"loggedIn": false')},
                 'does not any more': {'change': lambda text: text.replace(used, 'limits=null; other="{')},
                 'would use a model': {'change': lambda text: text.replace('"num_turns":0', '"num_turns":1')}}
        for words, values in cases.items():
            with self.subTest(words=words), self.assertRaises(programs.UpdateError) as raised:
                self.said.clear()
                self.update(**values)
            self.assertIn(words, ' '.join([*self.said, str(raised.exception)]))
            self.assertEqual(self.own(), ('2.0.0', ''))
            self.assertEqual([item.name for item in (self.folder / 'claude').iterdir() if item.name.startswith('.new')], [])

    def test_a_lost_option_is_noticed(self):
        self.config.state_dir.joinpath('probe').mkdir(parents=True, exist_ok=True)
        with patch.object(programs, 'options', side_effect=lambda _, name, program: {'--tools', '--effort', '--other'} if '/2.0.0/' in str(program) else {'--tools', '--fresh'}):
            with self.assertRaisesRegex(programs.UpdateError, 'was not installed'):
                self.update()
        self.assertIn('  ✘ It understands what the agents need: it does not have --effort', self.said)
        self.assertIn('--permission-prompts', programs.used_options('claude'))
        self.assertIn('--output-schema', programs.used_options('codex'))

    def test_codex_comes_in_an_archive(self):
        self.assertTrue(self.update('codex', version='9.9.10', packed='../../codex-escaped'))
        self.assertEqual(self.own('codex'), ('9.9.10', '9.9.9'))
        self.assertEqual([item.name for item in (self.folder / 'codex/9.9.10').iterdir()], ['codex'])
        with self.assertRaisesRegex(programs.UpdateError, 'did not come with'):
            self.update('codex', version='9.9.11', packed='README')

    def test_codex_comes_with_the_piece_that_runs_its_commands(self):
        piece, knows = 'codex-code-mode-host', lambda text: text.replace('shell_tool ', 'code_mode_host ')
        folder = lambda version: sorted(item.name for item in (self.folder / 'codex' / version).iterdir())
        self.assertTrue(self.update('codex', version='9.9.10', change=knows, pieces=(piece,)))
        self.assertEqual(folder('9.9.10'), ['codex', piece])
        self.assertIn('  ✔ It has every piece', self.said)
        config = self.setup.load()
        self.assertEqual([problem for name, problem in checks.run(config) if name == 'Codex'], [])
        inside = jail.ask(config, config.program('codex'), ['--version'], programs.probe(config), {})
        self.assertEqual(inside.returncode, 0)
        line = jail.command(config, config.program('codex'), [], account_home=programs.probe(config))
        self.assertIn(f'/opt/agent/{piece}', line)
        # A copy from before the runner knew about it gets it, without waiting for a newer version.
        (self.folder / 'codex/9.9.10' / piece).unlink()
        config = self.setup.load()
        self.assertEqual(programs.missing(config, 'codex', config.program('codex')), [piece])
        self.assertNotIn(f'/opt/agent/{piece}', jail.command(config, config.program('codex'), [], account_home=programs.probe(config)))
        self.assertTrue(self.update('codex', version='9.9.10', change=knows, pieces=(piece,)))
        self.assertEqual(folder('9.9.10'), ['codex', piece])
        self.assertFalse(self.update('codex', version='9.9.10', change=knows, pieces=(piece,)))
        # Without it, a version that needs it is not used.
        with self.assertRaisesRegex(programs.UpdateError, 'was not installed'):
            self.update('codex', version='9.9.11', change=knows)
        self.assertEqual(self.own('codex')[0], '9.9.10')

    def test_from_the_terminal(self):
        def run(*words):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(['--config', str(self.setup.file), *words])
            return code, out.getvalue() + err.getvalue()
        with patch.object(cli.Office, 'post', side_effect=OfficeError('off')), self.provider():
            self.assertIn('Claude: 2.0.0 · 2.0.1 is available', run('update', '--look')[1])
            self.assertEqual(self.own(), ('', ''))
            code, words = run('update', 'claude')
            self.assertEqual((code, self.own()), (0, ('2.0.1', '2.0.0')))
            self.assertIn('dch-runner back claude', words)
            self.assertIn('2.0.0 is kept to go back', run('update', 'claude', '--look')[1])
        self.assertEqual(run('back', 'claude')[1], 'The agents use Claude 2.0.0 from now on.\n')
        self.assertEqual(run('back', 'codex')[0], 1)

    def test_office_only_asks_for_the_copy_from_before(self):
        self.update()
        runner = worker.Worker(self.setup.load())
        with patch.object(Office, 'post', return_value={}) as post, patch.object(worker, 'say'):
            runner.attend({'back': {'name': 'claude', 'to': '1.2.3'}})
            self.assertIn('no earlier copy', post.call_args.args[1]['error'])
            runner.attend({'back': {'name': 'sh', 'to': '2.0.0'}})
            self.assertEqual(post.call_count, 1)
            runner.attend({'back': {'name': 'claude', 'to': '2.0.0'}})
            self.assertEqual(post.call_args.args, ('programs/', {'name': 'claude', 'to': '2.0.0', 'error': ''}))
            self.assertEqual(self.own(), ('2.0.0', '2.0.1'))
            with patch.object(programs, 'latest', return_value='2.0.5'):
                runner.sync()
        self.assertEqual({key: runner.providers[0][key] for key in ('version', 'own', 'previous', 'latest')},
                         {'version': '2.0.0', 'own': True, 'previous': '2.0.1', 'latest': '2.0.5'})


class UndoTests(Case):
    """Going back adds one more change. Nothing leaves the history and nothing unsaved is lost."""

    def setUp(self):
        super().setUp()
        self.home = self.setup.root / 'mine'
        self.config = setup.projects_folder(self.setup.file, self.home, [self.setup.root])
        self.path = repository(self.home / 'shop')
        self.first = self.head()
        self.save('price.txt', 'one\ntwo\nthree\n', 'Add the prices')
        self.added = self.head()
        self.save('price.txt', 'ONE\ntwo\nthree\n', 'Louder')
        self.louder = self.head()
        self.save('about.txt', 'A shop\n', 'Say what it is')

    def head(self):
        return projects.git(self.path, 'rev-parse', 'HEAD')

    def save(self, name, text, message):
        (self.path / name).parent.mkdir(exist_ok=True)
        (self.path / name).write_text(text)
        git(self.path, 'add', '-A')
        git(self.path, 'commit', '-qm', message)

    def text(self, name='price.txt'):
        return (self.path / name).read_text()

    def order(self, kind, commit, **more):
        return undo.attend(places.changeable(self.config)['mine/shop'], {'kind': kind, 'commit': commit, **more})

    def go(self, kind, commit):
        seen = self.order(kind, commit)
        self.assertIn('seen', seen, seen)
        return self.order(kind, commit, do=True, mark=seen['seen']['mark'])

    def subjects(self):
        return projects.git(self.path, 'log', '--format=%s').splitlines()

    def test_looking_touches_nothing(self):
        before = [projects.git(self.path, *line) for line in (('status', '--porcelain'), ('for-each-ref',), ('rev-parse', 'HEAD'))]
        seen = self.order('one', self.louder)['seen']
        self.assertEqual([(row['path'], row['state'], row['added'], row['removed'], row['clash']) for row in seen['files']], [('price.txt', 'changed', 1, 1, False)])
        self.assertIn('-ONE\n+one\n', seen['files'][0]['patch'])
        self.assertEqual((seen['branch'], seen['unsaved'], seen['more']), ('main', 0, 0))
        self.assertEqual([projects.git(self.path, *line) for line in (('status', '--porcelain'), ('for-each-ref',), ('rev-parse', 'HEAD'))], before)
        self.assertEqual(self.text(), 'ONE\ntwo\nthree\n')

    def test_one_change_is_undone_and_that_can_be_undone_too(self):
        done = self.go('one', self.louder)['done']
        self.assertEqual((done['commit'], done['saved'], self.text(), self.text('about.txt')), (self.head(), '', 'one\ntwo\nthree\n', 'A shop\n'))
        self.assertEqual(self.subjects(), ['Undo: Louder', 'Say what it is', 'Louder', 'Add the prices', 'uno'])
        self.assertEqual(projects.git(self.path, 'status', '--porcelain'), '')
        self.go('one', self.head())
        self.assertEqual((self.text(), self.subjects()[0]), ('ONE\ntwo\nthree\n', 'Bring back: Louder'))
        self.go('one', self.head())
        self.assertEqual((self.text(), self.subjects()[0], len(self.subjects())), ('one\ntwo\nthree\n', 'Undo: Louder', 7))

    def test_return_to_a_point_and_come_back(self):
        last = self.head()
        self.go('point', self.first)
        self.assertEqual((sorted(item.name for item in self.path.iterdir()), self.subjects()[0]), (['.env', '.git', '.gitignore', 'README.md', 'ignored.txt'], 'Return to: uno'))
        self.assertEqual(len(self.subjects()), 5)
        self.go('point', last)
        self.assertEqual((self.text(), self.text('about.txt')), ('ONE\ntwo\nthree\n', 'A shop\n'))

    def test_unsaved_work_is_kept_first_and_stays_where_it_does_not_touch(self):
        (self.path / 'about.txt').write_text('Half written')
        (self.path / 'new.txt').write_text('Not in Git')
        done = self.go('one', self.louder)['done']
        self.assertEqual((self.text('about.txt'), self.text('new.txt'), self.text()), ('Half written', 'Not in Git', 'one\ntwo\nthree\n'))
        for name, words in (('about.txt', 'Half written'), ('new.txt', 'Not in Git'), ('price.txt', 'ONE\ntwo\nthree')):
            self.assertEqual(projects.git(self.path, 'show', f'{done["saved"]}:{name}'), words)
        self.assertEqual(projects.git(self.path, 'ls-tree', '--name-only', done['saved'], '.env'), '')
        self.assertEqual(projects.git(self.path, 'show', '--format=', '--name-only', 'HEAD'), 'price.txt')

    def test_unsaved_work_in_the_same_file_is_announced_and_kept_in_the_branch(self):
        (self.path / 'price.txt').write_text('prepared\n')
        git(self.path, 'add', 'price.txt')
        (self.path / 'price.txt').write_text('and written later\n')
        (self.path / 'extra').mkdir()
        (self.path / 'extra/new.txt').write_text('stays')
        self.assertEqual([row['clash'] for row in self.order('one', self.louder)['seen']['files']], [True])
        done = self.go('one', self.louder)['done']
        self.assertEqual((self.text(), self.text('extra/new.txt')), ('one\ntwo\nthree\n', 'stays'))
        self.assertEqual([projects.git(self.path, 'show', f'{done["saved"]}{back}:price.txt') for back in ('', '~1')], ['and written later', 'prepared'])
        self.assertEqual(projects.git(self.path, 'status', '--porcelain'), '?? extra/')

    def test_a_file_not_in_git_yet_is_kept_when_the_change_brings_another_with_its_name(self):
        last = self.head()
        self.go('point', self.added)
        (self.path / 'about.txt').write_text('mine')
        done = self.go('point', last)['done']
        self.assertEqual((self.text('about.txt'), projects.git(self.path, 'show', f'{done["saved"]}:about.txt')), ('A shop\n', 'mine'))

    def test_a_new_file_prepared_for_the_next_change_is_kept_too(self):
        last = self.head()
        self.go('point', self.added)
        (self.path / 'about.txt').write_text('mine')
        git(self.path, 'add', 'about.txt')
        done = self.go('point', last)['done']
        self.assertEqual((self.text('about.txt'), projects.git(self.path, 'show', f'{done["saved"]}:about.txt')), ('A shop\n', 'mine'))
        self.assertEqual(projects.git(self.path, 'status', '--porcelain'), '')

    def test_what_git_ignores_is_never_written_over(self):
        git(self.path, 'add', '-f', '.env')
        git(self.path, 'commit', '-qm', 'A mistake')
        mistake = self.head()
        git(self.path, 'rm', '-q', '--cached', '.env')
        git(self.path, 'commit', '-qm', 'Out of Git')
        (self.path / '.env').write_text('SECRET=real')
        self.assertIn('.env is now a file that Git does not keep', self.order('point', mistake)['error'])
        self.assertEqual(self.text('.env'), 'SECRET=real')

    def test_nor_while_taking_it_out_of_git(self):
        git(self.path, 'add', '-f', '.env')
        git(self.path, 'commit', '-qm', 'A mistake')
        (self.path / '.env').write_text('SECRET=2')
        git(self.path, 'commit', '-qam', 'Another secret')
        git(self.path, 'rm', '-q', '--cached', '.env')
        (self.path / '.env').write_text('SECRET=real')
        self.assertIn('.env is now a file that Git does not keep', self.order('one', self.head())['error'])
        self.assertEqual(self.text('.env'), 'SECRET=real')

    def test_later_changes_on_the_same_lines_stop_it(self):
        self.save('price.txt', 'Ten\ntwo\nthree\n', 'Another price')
        answer = self.order('one', self.louder)['error']
        self.assertIn('Later changes touch the same lines of price.txt', answer)
        self.assertEqual(self.text(), 'Ten\ntwo\nthree\n')

    def test_nothing_happens_if_the_project_moved_after_looking(self):
        mark = self.order('one', self.louder)['seen']['mark']
        (self.path / 'price.txt').write_text('a new line')
        self.assertEqual(self.order('one', self.louder, do=True, mark=mark)['error'], undo.AGAIN)
        git(self.path, 'checkout', '-q', 'price.txt')
        self.save('other.txt', 'x', 'Somebody else')
        self.assertEqual(self.order('one', self.louder, do=True, mark=mark)['error'], undo.AGAIN)
        self.assertEqual((self.order('one', self.louder, do=True)['error'], self.subjects()[0]), (undo.AGAIN, 'Somebody else'))

    def test_two_saves_in_the_same_second_keep_both(self):
        names = []
        with patch.object(undo.time, 'strftime', return_value='2027-01-01-120000'):
            for text in ('first\n', 'second\n', 'third\n'):
                (self.path / 'price.txt').write_text(text)
                names.append(undo._save(self.path, self.head()))
        self.assertEqual(names, ['saved/2027-01-01-120000', 'saved/2027-01-01-120000-2', 'saved/2027-01-01-120000-3'])
        self.assertEqual([undo.line(self.path, 'show', f'{name}:price.txt') for name in names], ['first', 'second', 'third'])

    def test_if_git_fails_half_way_everything_is_as_it_was(self):
        (self.path / 'price.txt').write_text('unsaved\n')
        mark, before, real = self.order('one', self.louder)['seen']['mark'], self.head(), undo.run

        def broken(path, *args, **more):
            if args[0] == 'update-ref' and 'HEAD' in args:
                raise undo.UndoError('The disk is full.')
            return real(path, *args, **more)
        with patch.object(undo, 'run', broken):
            answer = self.order('one', self.louder, do=True, mark=mark)['error']
        self.assertRegex(answer, r'The disk is full. What was not in Git is also in the branch saved/')
        self.assertEqual((self.head(), self.text(), self.text('about.txt')), (before, 'unsaved\n', 'A shop\n'))

    def test_what_cannot_be_undone_says_why(self):
        git(self.path, 'branch', 'other', self.added)
        for kind, commit, words in (('one', self.first, 'first change'), ('point', self.head(), 'Nothing would change'), ('one', 'f' * 40, 'not in the branch'),
                                    ('one', '--help', 'not in the branch'), ('all', self.added, 'does not accept'), ('one', None, 'not in the branch')):
            self.assertIn(words, self.order(kind, commit)['error'], kind)
        (self.path / '.git/MERGE_HEAD').write_text(self.added)
        self.assertIn('half done', self.order('one', self.louder)['error'])
        (self.path / '.git/MERGE_HEAD').unlink()
        git(self.path, 'checkout', '-q', '--detach')
        self.assertIn('not on any branch', self.order('one', self.louder)['error'])

    def test_a_merge_is_undone_whole(self):
        git(self.path, 'checkout', '-qb', 'work', self.louder)
        self.save('a.txt', 'a', 'A')
        self.save('b.txt', 'b', 'B')
        git(self.path, 'checkout', '-q', 'main')
        git(self.path, 'merge', '-q', '--no-ff', '-m', 'Join work', 'work')
        self.go('one', self.head())
        self.assertEqual([(self.path / name).exists() for name in ('a.txt', 'b.txt', 'about.txt')], [False, False, True])

    def test_hooks_do_not_run_and_strange_names_work(self):
        for name in ('pre-commit', 'post-checkout', 'post-commit', 'reference-transaction', 'post-index-change'):
            hook = self.path / '.git/hooks' / name
            hook.parent.mkdir(exist_ok=True)
            hook.write_text(f'#!/bin/sh\ntouch "{self.setup.root}/ran"\n')
            hook.chmod(0o755)
        self.save(':(top) año *.txt', 'x', 'Strange')
        (self.setup.root / 'ran').unlink(missing_ok=True)
        strange = self.head()
        (self.path / ':(top) año *.txt').write_text('unsaved')
        self.go('one', strange)
        self.assertEqual(((self.path / ':(top) año *.txt').exists(), self.text('about.txt'), (self.setup.root / 'ran').exists()), (False, 'A shop\n', False))

    def test_only_projects_that_live_in_the_projects_folder(self):
        outside = repository(self.setup.root / 'elsewhere/site')
        places.link(self.config, 'site', 'elsewhere/site')
        git(outside, 'worktree', 'add', '-q', str(self.home / 'tree'), '-b', 'tree')
        seen = places.discover(self.config)
        self.assertLessEqual({'mine/shop', 'mine/site', 'mine/tree'}, set(seen))
        self.assertEqual(set(places.changeable(self.config)), {'mine/shop'})
        git(self.path, 'config', 'core.worktree', str(outside))
        self.assertEqual(places.changeable(self.config), {})

    def test_the_worker_answers_office_and_refuses_the_others(self):
        posts = []
        work = worker.Worker(self.config)
        with patch.object(Office, 'post', lambda _, path, body: posts.append((path, body)) or {}):
            work.attend({'undo': {'id': 4, 'project': 'mine/shop', 'kind': 'one', 'commit': self.louder}})
            work.attend({'undo': {'id': 5, 'project': 'mine/shop', 'kind': 'one', 'commit': self.louder, 'do': True, 'mark': posts[0][1]['seen']['mark']}})
            work.attend({'undo': {'id': 6, 'project': 'code/app', 'kind': 'one', 'commit': self.louder, 'do': True, 'mark': ''}})
        self.assertEqual([(path, body['id'], body['do']) for path, body in posts], [('undo/', 4, False), ('undo/', 5, True), ('undo/', 6, True)])
        self.assertEqual((posts[1][1]['done']['commit'], posts[2][1]['error']), (self.head(), 'This server does not let Office change that project.'))

    def test_the_answer_is_sent_again_when_office_is_busy(self):
        work = worker.Worker(self.config)
        order = {'undo': {'id': 4, 'project': 'mine/shop', 'kind': 'one', 'commit': self.louder}}
        for replies, calls in (([OfficeError('busy', 500), OfficeError('no network'), {}], 3), ([OfficeError('not accepted', 400), {}], 1)):
            with patch.object(worker, 'say'), patch.object(worker.time, 'sleep'), patch.object(work, 'office') as office:
                office.post.side_effect = replies
                work.attend(order)
            self.assertEqual(office.post.call_count, calls)


class PictureTests(Case):
    """Pictures come from Office one by one, and this host decides where they go."""
    JPEG = b'\xff\xd8\xff' + b'x' * 50

    def fetch(self, *replies, rows=((7, True),)):
        work = worker.Worker(self.setup.load())
        item = dataclasses.replace(job(kind='ask', prompt='x'), pictures=rows)
        with patch.object(worker.time, 'sleep'), patch.object(work, 'office') as office:
            office.post.side_effect = [reply if isinstance(reply, Exception) else {'data': b64encode(reply).decode()} for reply in replies]
            return work.fetch(item, self.setup.root / 'pictures'), [call.args[0] for call in office.post.call_args_list]

    def test_they_get_a_name_from_this_host(self):
        found, asked = self.fetch(self.JPEG, self.JPEG, rows=((7, False), (9, True)))
        self.assertEqual([path.name for path in found], ['1.jpg', '2.jpg'])
        self.assertEqual(found[0].read_bytes(), self.JPEG)
        self.assertTrue(asked[0].endswith('/pictures/7/') and asked[1].endswith('/pictures/9/'))

    def test_it_tries_again_when_office_is_busy(self):
        self.assertEqual(len(self.fetch(OfficeError('busy', 500), self.JPEG)[1]), 2)

    def test_what_is_not_a_picture_stops_the_work(self):
        for number, reply in enumerate((b'<svg onload=x>', self.JPEG + b'x' * worker.MOST_PICTURE, OfficeError('not accepted', 400))):
            with self.subTest(number=number), self.assertRaises(agent.AgentError):
                self.fetch(reply)
            shutil.rmtree(self.setup.root / 'pictures')


@unittest.skipUnless(JAIL, 'bubblewrap is not available')
class ChangeTests(Case):
    """An agent works in a copy. What it leaves goes to a branch of its own, and only the owner takes it further."""

    def setUp(self):
        super().setUp()
        self.setup.edit(f'program = "{FAKE}"', f'program = "{FAKE_WORKER}"')
        self.config = setup.projects_folder(self.setup.file, self.setup.root / 'mine', [])
        self.path = repository(self.setup.root / 'mine/shop')
        (self.path / 'shop.py').write_text('PRICE = 1\n')
        (self.path / 'check.sh').write_text('grep -q "PRICE = 2" shop.py && echo "1 test passed" || { echo "price is wrong"; exit 1; }\n')
        git(self.path, 'add', '-A')
        git(self.path, 'commit', '-qm', 'Shop')
        self.head, self.worker, self.posts = self.now(), worker.Worker(self.config), []

    def now(self, name='HEAD'):
        return projects.git(self.path, 'rev-parse', '--verify', '-q', name)

    def text(self, name, commit):
        return projects.git(self.path, 'show', f'{commit}:{name}')

    def ask(self, *plan, test='', change=None, broken='', kind='ask', project='mine/shop', reply=None, **more):
        """Run one request as Office would send it, and return what the server reports."""
        (self.setup.account / 'plan').write_text('\n'.join(map(json.dumps, plan)))
        order = {'id': '0' * 8 + '-0000-0000-0000-' + '0' * 12, 'project': project, 'account': 'personal', 'kind': kind, 'prompt': 'Change the price',
                 'change': change, 'work': {'branch': 'agents/7', 'by': 'Development', 'number': 7, 'test': test, 'broken': broken}, **more}
        self.posts = []
        with patch.object(worker, 'say'), patch.object(Office, 'post', lambda _, path, body: self.posts.append((path, body)) or (reply or (lambda *_: {}))(path, body)):
            self.worker.work(order)
        return next(body for path, body in self.posts if path.endswith('/finish/'))

    def prompts(self):
        return [json.loads(line) for line in (self.setup.account / 'prompts').read_text().splitlines()]

    def test_the_work_stays_in_its_own_branch(self):
        (self.path / 'README.md').write_text('something of the owner')
        report = self.ask({'write': {'shop.py': 'PRICE = 2\n', 'new/page.py': 'x = 1\n', 'ignored.txt': 'noise'}, 'delete': ['.gitignore'], 'title': 'Raise the price'}, test='sh check.sh')
        change = report['change']
        self.assertEqual((report['state'], report['commit'], change['branch'], change['title'], change['base']), ('done', self.head, 'agents/7', 'Raise the price', self.head))
        self.assertEqual({row['path']: row['state'] for row in change['files']}, {'shop.py': 'changed', 'new/page.py': 'new', '.gitignore': 'gone', 'ignored.txt': 'new'})
        self.assertEqual(change['test'], {'command': 'sh check.sh', 'ok': True, 'seconds': change['test']['seconds'], 'tail': '1 test passed', 'before': False})
        self.assertIn('+PRICE = 2', next(row['patch'] for row in change['files'] if row['path'] == 'shop.py'))
        self.assertEqual((self.now('agents/7'), self.now(), (self.path / 'shop.py').read_text()), (change['commit'], self.head, 'PRICE = 1\n'))
        self.assertEqual((self.path / 'README.md').read_text(), 'something of the owner')
        self.assertEqual(history.read(places.discover(self.config)['mine/shop'])['commits'][0]['helpers'], ['Development'])
        self.assertFalse(list((self.config.state_dir / 'jobs').iterdir()))

    def test_what_the_project_ignores_and_links_are_left_out(self):
        report = self.ask({'write': {'ignored.txt': 'noise', '.env': 'KEY=1', 'shop.py': 'PRICE = 2\n'}, 'run': ['ln -s /etc/hostname name; ln -s /home folder; mkdir -p deep/.git; touch deep/.git/config']})
        self.assertEqual(([row['path'] for row in report['change']['files']], report['change']['left']), (['shop.py'], 2))

    def test_a_folder_changed_for_a_link_is_never_followed(self):
        secret = self.setup.root / 'outside'
        secret.mkdir()
        (secret / 'config.json').write_text('secret of the owner')
        (work := self.setup.root / 'copy').mkdir()
        (work / 'x').mkdir()
        (work / 'x/config.json').write_text('{}')
        before, real = changes.marks(work), os.stat

        def swap(path, *args, **more):  # Something that still runs in the copy changes it between one look and the next.
            found = real(path, *args, **more)
            if path == 'x' and not (work / 'x').is_symlink():
                shutil.rmtree(work / 'x')
                (work / 'x').symlink_to(secret)
            return found
        with patch.object(changes.os, 'stat', swap):
            try:
                self.assertNotIn('x/config.json', changes.marks(work, before[0])[0])
            except changes.UndoError:
                pass
        self.assertTrue((work / 'x').is_symlink())
        with self.assertRaises(changes.UndoError):
            changes._read(work, 'x/config.json')
        (work / 'x').unlink()
        (work / 'x').mkdir()
        (work / 'x/config.json').symlink_to(secret / 'config.json')
        with self.assertRaises(changes.UndoError):
            changes._read(work, 'x/config.json')

    def test_what_does_not_fit_is_said(self):
        long = 'PRICE = 2\n' + '# a comment\n' * 3000 + 'import evil\n'
        row = self.ask({'write': {'shop.py': long}})['change']['files'][0]
        self.assertEqual((row['cut'], 'evil' in row['patch'], row['added']), (True, False, 3002))
        many = {f'!{number:03}.txt': 'x\n' for number in range(200)}
        change = self.ask({'write': {**many, '.claude/settings.json': '{}'}})['change']
        self.assertEqual((len(change['files']), change['more']), (201, 0))  # All of them are named.
        self.assertIn('.claude/settings.json', [row['path'] for row in change['files']])

    def test_names_cannot_hide_or_block(self):
        names = ['README .md', 'README  .md', ' a', 'b/ c', 'line\nbreak', 'turn\u202eed', 'x' * 180 + '/.claude/' + 'y' * 180]
        shown = [row['path'] for row in self.ask({'write': {name: 'x' for name in names}})['change']['files']]
        self.assertEqual(set(shown), {'README .md', 'README␣␣.md', '␣a', 'b/␣c', 'line\\x0abreak', 'turn\\x202eed', names[-1]})
        wide = {f'{number:03}' + '/'.join(['\U0001d4d0' * 50] * 4)[3:]: 'x' for number in range(250)}
        report = self.ask({'write': wide})
        self.assertEqual((report['error'], 'too long to show' in report['detail']), ('keep', True), report)
        self.assertIn('too long to show', self.ask({'write': {'/'.join(['n' * 200] * 3): 'x'}})['detail'])

    def test_the_project_cannot_make_git_run_programs(self):
        mark = self.setup.root / 'ran'
        git(self.path, 'config', 'filter.crypt.smudge', f'touch {mark}; cat')
        git(self.path, 'config', 'filter.crypt.clean', f'touch {mark}; cat')
        (self.path / '.gitattributes').write_text('*.py filter=crypt\ncheck.sh export-ignore\n')
        git(self.path, 'add', '-A')
        git(self.path, 'commit', '-qm', 'Attributes')
        project, copy = places.discover(self.config)['mine/shop'], self.setup.root / 'copy'
        mark.unlink(missing_ok=True)
        projects.snapshot(project, copy)
        self.assertEqual((mark.exists(), (copy / 'check.sh').exists()), (False, True))  # The tests find every file that would be joined.
        self.assertIn('another program', self.ask({'write': {'shop.py': 'PRICE = 2\n'}})['detail'])
        git(self.path, 'rm', '-q', '--cached', '.gitattributes')
        (self.path / '.gitattributes').unlink()
        git(self.path, 'commit', '-qm', 'None')
        mark.unlink(missing_ok=True)
        report = self.ask({'write': {'.gitattributes': '*.py filter=crypt\n', 'shop.py': 'PRICE = 2\n'}})
        self.assertEqual(('another program' in report['detail'], mark.exists()), (True, False), report)

    def test_text_that_the_project_hides_is_shown(self):
        (self.path / '.gitattributes').write_text('*.py -diff\n')
        git(self.path, 'add', '-A')
        git(self.path, 'commit', '-qm', 'Attributes')
        rows = {row['path']: row for row in self.ask({'write': {'shop.py': 'PRICE = 2\n', 'photo.py': 'a\x00b'}, 'run': ['chmod +x shop.py']})['change']['files']}
        self.assertEqual((rows['shop.py']['binary'], rows['shop.py']['added'], rows['shop.py']['runs'], '+PRICE = 2' in rows['shop.py']['patch']), (False, 1, 'yes', True))
        self.assertEqual((rows['photo.py']['binary'], rows['photo.py']['runs']), (True, ''))

    def test_what_was_taken_away_does_not_reach_the_history(self):
        first = self.ask({'write': {'shop.py': 'PRICE = 2\n', 'notes.txt': 'a secret'}, 'title': 'Raise the price'})['change']
        second = self.ask({'delete': ['notes.txt'], 'title': 'Raise the price only'}, change={name: first[name] for name in ('branch', 'commit')})['change']
        self.assertIn('“Raise the price”', self.prompts()[-1]['prompt'])
        self.assertEqual((second['branch'], [row['path'] for row in second['files']]), ('agents/7', ['shop.py']))
        changes.join(places.discover(self.config)['mine/shop'], second['branch'], second['commit'], second['title'])
        self.assertEqual(projects.git(self.path, 'log', '--format=%s', f'{self.head}..HEAD'), 'Raise the price only')
        self.assertEqual(projects.git(self.path, 'log', '--all', '--format=%h', '--', 'notes.txt'), '')

    def test_it_goes_on_in_the_branch_it_has(self):
        self.ask({'write': {'shop.py': 'PRICE = 5\n'}})  # The owner discarded this one, and its branch stays.
        second = self.ask({'write': {'shop.py': 'PRICE = 2\n'}})['change']
        third = self.ask({'write': {'more.py': 'x\n'}}, change={name: second[name] for name in ('branch', 'commit')})['change']
        self.assertEqual((second['branch'], third['branch'], len(third['files'])), ('agents/7-2', 'agents/7-2', 2))

    def test_a_copy_made_to_block_the_runner(self):
        deep = 'd=' + 'n' * 200 + '; for i in $(seq 40); do mkdir $d; cd $d; done; chmod 000 .; cd /work; truncate -s 4E huge || truncate -s 900G huge; mkdir shut; touch shut/x; chmod 000 shut'
        report = self.ask({'run': [deep], 'write': {'shop.py': 'PRICE = 2\n'}})
        self.assertEqual(report['state'], 'failed')
        self.assertIn(report['error'], ('keep', 'agent'))
        self.assertFalse(list((self.config.state_dir / 'jobs').iterdir()))
        sparse = self.ask({'run': ['truncate -s 900M huge'], 'write': {'shop.py': 'PRICE = 2\n'}})
        self.assertIn('too large', sparse['detail'])

    def test_something_nobody_foresaw_still_gets_an_answer(self):
        with patch.object(projects, 'tree', side_effect=MemoryError), patch.object(worker.traceback, 'print_exc'):
            report = self.ask({'answer': 'x'})
        self.assertEqual((report['state'], report['error'], 'MemoryError' in report['detail']), ('failed', 'agent', True))

    def test_the_disk_does_not_fill_up(self):
        free = iter([10 * 10**9, 9 * 10**9])
        with patch.object(worker.shutil, 'disk_usage', lambda _: SimpleNamespace(free=next(free, 10**9))):
            self.assertEqual(self.ask({'answer': 'x'})['error'], 'disk')
        for size, error in ((1, ''), (6 * 10**9, 'disk')):  # Whoever filled it may be somebody else.
            free = iter([90 * 10**9])
            with patch.object(worker.shutil, 'disk_usage', lambda _: SimpleNamespace(free=next(free, 80 * 10**9))), patch.object(worker, 'weight', lambda _: size):
                self.assertEqual(self.ask({'answer': 'x'})['error'], error)
        self.assertGreater(worker.weight(self.path), 1000)

    def sent(self):
        return {body['name']: b64decode(body['data']) for path, body in self.posts if path.endswith('/shown/')}

    def test_pictures_for_the_owner(self):
        take = lambda name, start=r'\xff\xd8\xff': f"printf '{start}rest' > /shown/{name}"
        report = self.ask({'run': [*(take(f'{number}.jpg') for number in range(6)), take('no.jpg', 'text'), 'ln -s /etc/hostname /shown/00.jpg', take('last.txt')], 'answer': 'Look'}, room=5000)
        self.assertEqual((report['state'], list(self.sent()), self.sent()['0']), ('done', ['0', '1', '2', '3'], b'\xff\xd8\xffrest'))

        def refuse(path, body):  # Without them the work is as good.
            if path.endswith('/shown/'):
                raise OfficeError('no', 400)
            return {}
        self.assertEqual(self.ask({'run': [take('a.jpg')], 'write': {'shop.py': 'PRICE = 2\n'}}, reply=refuse)['state'], 'done')
        self.assertEqual(self.ask({'run': [take('a.jpg')], 'fails': 'x'})['state'], 'failed')
        self.assertEqual(list(self.sent()), ['a'])

    @unittest.skipUnless(jail.browser(SimpleNamespace(browser='')), 'there is no browser here')
    def test_an_agent_takes_a_picture_of_its_page(self):
        page = {'page.html': '<body style="background:#c00"><h1>Cart</h1>'}
        report = self.ask({'write': page, 'run': ['python3 -m http.server -b 127.0.0.1 8123 >/dev/null 2>&1 & picture http://127.0.0.1:8123/page.html the/cart 500 300', 'picture https://example.com x', 'picture']})
        said = report['result']['answer']
        self.assertTrue('Saved /shown/the-cart.jpg' in said and 'Only pages of this copy' in said and 'Use: picture' in said, said)
        self.assertEqual(list(self.sent()), ['the-cart'])
        self.assertGreater(len(self.sent()['the-cart']), 1000)
        self.assertEqual([row['path'] for row in report['change']['files']], ['page.html'])
        self.assertIn('picture http://127.0.0.1:8000/cart/ cart', self.prompts()[-1]['prompt'])
        with patch.object(jail, 'browser', return_value=None):
            self.ask({'answer': 'x'})
        self.assertNotIn('picture http', self.prompts()[-1]['prompt'])

    def test_it_is_stopped_halfway_at_the_most_tokens_for_a_request(self):
        plan = {'write': {'shop.py': 'PRICE = 2\n'}, 'uses': [300, 300, 900]}
        self.assertEqual(self.ask(plan, room=5000)['state'], 'done')
        projects.git(self.path, 'branch', '-D', 'agents/7')
        report = self.ask(plan, room=600, test='sh check.sh')
        self.assertEqual((report['state'], report['error'], report['result'], report['detail']), ('failed', 'budget', None, 'It was stopped at about 600 tokens.'))
        self.assertEqual(report['tokens'], {'input': 600, 'cached': 10, 'output': 0, 'model': 'claude-main'})
        self.assertEqual(([row['path'] for row in report['change']['files']], report['change']['test']), (['shop.py'], None))  # Paid for, so it is kept.

    def test_it_is_stopped_when_its_account_reaches_the_maximum(self):
        def measure(box, account):
            box.usage[account.name] = {'windows': next(seen), 'at': 0}
        for later, state, error in (([{'kind': 'session', 'used': 80, 'resets': None}], 'failed', 'maximum'), (None, 'done', '')):  # Not knowing stops nothing.
            seen = chain([[{'kind': 'session', 'used': 79, 'resets': None}]], repeat(later))
            with patch.object(worker, 'WATCH_SECONDS', 0), patch.object(worker.Worker, 'measure', measure):
                report = self.ask({'uses': [1]}, max_used={'session': 80})
            self.assertEqual((report['state'], report['error'], report['detail']), (state, error, 'personal has used 80% of the 5 hours.' if error else ''))

    def test_nothing_changed_is_an_answer(self):
        report = self.ask({'answer': 'It is 1.'}, test='sh check.sh')
        self.assertEqual((report['state'], report['change'], report['result']['answer'], self.now('agents/7')), ('done', None, 'It is 1.', ''))

    def test_commands_have_no_network_no_session_and_no_way_out(self):
        (self.setup.account / 'session').write_text('secret of the account')
        attempts = ['cat /account/session', 'ls -A /account', 'cat /proc/net/dev | grep -vc "lo:\\|Inter\\|face"', 'touch /usr/x', 'env | grep -i claude',
                    f'ls {self.path}', 'echo bad > /work/.git/config', 'git init -q . 2>&1 | head -1', 'sh -c "cat /account/session"', 'cat /tmp/schema.json',
                    'kill -9 -1 2>&1; echo alive', 'echo mine > /tmp/mine', 'cat /tmp/mine; ls -A /tmp', 'ls /proc | grep -c "^[0-9]"']
        said = self.ask({'run': attempts})['result']['answer'].split('\n')
        text = '\n'.join(said)
        self.assertNotIn('secret of the account', text)
        self.assertNotIn('CLAUDE_CONFIG_DIR', text)
        self.assertEqual(text.count('No such file or directory'), 4, text)  # What its program keeps in /tmp is not there either.
        self.assertEqual(text.count('Read-only file system'), 3, text)
        self.assertLess(int(said[-1]), 8)  # Only its own processes.
        self.assertEqual(text.count('mine\nmine'), 1, text)  # Their own folder for passing things lasts between commands.
        self.assertEqual(self.now(), self.head)

    def test_a_closed_zone_that_does_not_close_is_noticed(self):
        jail.check_closed(self.config)
        with patch.object(jail, '_closed', return_value=[]), self.assertRaises(jail.JailError):
            jail.check_closed(self.config)
        with patch.object(jail, 'CLOSED', jail.CLOSED.replace('--unshare-all', '--unshare-user')), self.assertRaises(jail.JailError):
            jail.check_closed(self.config)

    def test_it_finds_what_is_installed_for_the_project(self):
        (self.path / '.git/info/exclude').write_text('.venv\nnode_modules\n')
        for name, file in (('.venv/bin', 'hello'), ('web/node_modules/.bin', 'build')):
            (self.path / name).mkdir(parents=True)
            (self.path / name / file).write_text(f'#!/bin/sh\necho {file} runs\n')
            (self.path / name / file).chmod(0o755)
        (self.path / '.venv/pyvenv.cfg').touch()
        (self.path / 'venv').symlink_to(self.setup.account)
        report = self.ask({'run': ['hello', 'build', '.venv/bin/hello', 'echo x > .venv/bin/hello'], 'write': {'shop.py': 'PRICE = 2\n'}}, test='hello && build')
        answer = report['result']['answer']
        self.assertEqual((answer.count('hello runs'), answer.count('build runs'), answer.count('Read-only')), (2, 1, 1), answer)
        self.assertEqual((report['change']['test']['tail'], [row['path'] for row in report['change']['files']]), ('hello runs\nbuild runs', ['shop.py']))

    def test_tests_that_fail_and_the_correction(self):
        change = self.ask({'write': {'shop.py': 'PRICE = 3\n'}}, test='sh check.sh')['change']
        self.assertEqual((change['test']['ok'], change['test']['tail'], change['test']['before']), (False, 'price is wrong', True))
        (self.path / 'check.sh').write_text('grep -q "PRICE = [12]" shop.py || { echo "price is wrong"; exit 1; }\n')
        git(self.path, 'commit', '-qam', 'Another test')
        git(self.path, 'branch', '-D', 'agents/7')
        change = self.ask({'write': {'shop.py': 'PRICE = 3\n'}}, test='sh check.sh')['change']
        self.assertEqual((change['test']['ok'], change['test']['before']), (False, False))
        known = {'branch': change['branch'], 'commit': change['commit']}
        fixed = self.ask({'write': {'shop.py': 'PRICE = 2\n'}, 'title': 'Right price'}, test='sh check.sh', change=known, broken=change['test']['tail'])['change']
        prompt = self.prompts()[-1]['prompt']
        self.assertTrue('price is wrong' in prompt and 'It touched:\nshop.py' in prompt and 'sh check.sh' in prompt, prompt)
        self.assertEqual((fixed['test']['ok'], fixed['branch'], [row['path'] for row in fixed['files']]), (True, 'agents/7', ['shop.py']))
        self.assertEqual(projects.git(self.path, 'rev-list', '--count', 'main..agents/7'), '1')  # Always one, so nothing reaches the history unseen.

    def test_an_attempt_is_never_written_over(self):
        first = self.ask({'write': {'shop.py': 'PRICE = 2\n'}})['change']
        second = self.ask({'write': {'shop.py': 'PRICE = 3\n'}})['change']
        self.assertEqual((first['branch'], second['branch'], self.now('agents/7')), ('agents/7', 'agents/7-2', first['commit']))

    def test_what_was_done_before_a_failure_is_kept(self):
        report = self.ask({'write': {'shop.py': 'PRICE = 2\n'}, 'fails': 'You reached your usage limit'}, test='sh check.sh')
        self.assertEqual((report['state'], report['error'], report['change']['test'], report['change']['title']), ('failed', 'limit', None, 'Change the price'))

    def test_stopping_in_the_middle_of_the_tests(self):
        def reply(path, body):
            return {'cancel': any('Runs the tests' in row['text'] for row in body.get('events', []))}
        self.assertEqual(self.ask({'write': {'shop.py': 'PRICE = 2\n'}}, test='sleep 30', reply=reply)['state'], 'cancelled')

    def test_who_may_not_work(self):
        plan = {'write': {'README.md': 'x'}}
        for more in ({'project': 'code/app'}, {'kind': 'note'}):
            with self.subTest(**more):
                self.assertEqual(self.ask(plan, **more)['error'], 'not_allowed')
        for branch in ('main', 'agents/../main', 'agents/0', '--force', 'agents/7 '):
            with self.subTest(branch=branch), self.assertRaises(changes.UndoError):
                changes.join(places.changeable(self.config)['mine/shop'], branch, self.head, 'x')
        self.assertEqual(self.ask(plan, change={'branch': 'main', 'commit': self.head})['error'], 'snapshot')
        self.assertEqual(self.ask(plan, change={'branch': 'agents/7', 'commit': self.head})['error'], 'snapshot')

    def accept(self, change, **more):
        return changes.attend(places.changeable(self.config)['mine/shop'], {'branch': change['branch'], 'commit': change['commit'], 'title': change['title'], **more})

    def test_accepting_adds_one_change_that_can_be_undone(self):
        change = self.ask({'write': {'shop.py': 'PRICE = 2\n'}, 'title': 'Raise the price'})['change']
        self.assertEqual(self.accept(change), {'done': {'commit': change['commit'], 'tested': True}})
        self.assertEqual((self.now(), (self.path / 'shop.py').read_text(), self.now('agents/7')), (change['commit'], 'PRICE = 2\n', ''))
        self.assertEqual(projects.git(self.path, 'status', '--porcelain'), '')
        self.assertEqual(self.accept(change)['done']['commit'], self.now())  # The answer was lost and Office asks again.
        seen = undo.attend(places.changeable(self.config)['mine/shop'], {'kind': 'one', 'commit': self.now()})['seen']
        undo.attend(places.changeable(self.config)['mine/shop'], {'kind': 'one', 'commit': self.now(), 'do': True, 'mark': seen['mark']})
        self.assertEqual((self.path / 'shop.py').read_text(), 'PRICE = 1\n')

    def test_accepting_when_the_project_has_moved(self):
        change = self.ask({'write': {'new.py': 'x = 1\n'}, 'title': 'A page'})['change']
        (self.path / 'README.md').write_text('Another thing')
        git(self.path, 'commit', '-qam', 'Meanwhile')
        done = self.accept(change)['done']
        self.assertEqual((done['tested'], (self.path / 'new.py').read_text(), (self.path / 'README.md').read_text()), (False, 'x = 1\n', 'Another thing'))
        self.assertEqual(projects.git(self.path, 'log', '-1', '--format=%s|%P').split('|')[0], 'A page')

    def test_accepting_what_no_longer_fits(self):
        change = self.ask({'write': {'shop.py': 'PRICE = 2\n'}})['change']
        (self.path / 'shop.py').write_text('PRICE = 9\n')
        before = self.now()
        self.assertIn('not in Git', self.accept(change)['error'])
        git(self.path, 'commit', '-qam', 'Meanwhile')
        answer = self.accept(change)
        self.assertEqual((answer['again'], 'shop.py' in answer['error'], self.now('HEAD~1'), self.now('agents/7')), (True, True, before, change['commit']))
        self.assertIn('since you looked', self.accept({**change, 'commit': '0' * 40})['error'])
        self.assertEqual((self.path / 'shop.py').read_text(), 'PRICE = 9\n')

    def test_the_worker_joins_only_where_it_may(self):
        change, posts = self.ask({'write': {'shop.py': 'PRICE = 2\n'}})['change'], []
        with patch.object(worker, 'say'), patch.object(Office, 'post', lambda _, path, body: posts.append((path, body)) or {}):
            for key, number in (('code/app', 1), ('mine/shop', 2)):
                self.worker.attend({'join': {'id': number, 'project': key, 'branch': change['branch'], 'commit': change['commit'], 'title': 'x'}})
        self.assertEqual([(path, body['id'], 'done' in body) for path, body in posts], [('joins/', 1, False), ('joins/', 2, True)])

    def test_too_much_at_once(self):
        with patch.object(changes, 'FILES', 1):
            self.assertEqual(self.ask({'write': {'a': '1', 'b': '2'}})['error'], 'keep')
        with patch.object(changes, 'LARGEST', 10):
            self.assertEqual(self.ask({'write': {'a': 'x' * 11}})['error'], 'keep')


class OfficeTests(Case):
    def test_redirects_never_receive_the_token(self):
        opener = Office('https://office.example.com', 'x').opener
        redirect = next(item for item in opener.handlers if type(item).__name__ == '_NoRedirects')
        self.assertIsNone(redirect.redirect_request(None, None, 302, 'x', {}, 'https://other.example'))


if __name__ == '__main__':
    unittest.main()

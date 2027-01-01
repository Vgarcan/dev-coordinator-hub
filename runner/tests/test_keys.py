"""The real keys of a project, the test values that agents use and the checks that the owner asks for."""
from base64 import b64decode, b64encode
from dataclasses import replace
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from dch_runner import agent, changes, checks, cli, codex, gate, jail, keys, places, projects, setup, worker
from dch_runner.office import Office

from .support import FAKE, FAKE_WORKER, Installation, git, jail_works, repository

KEY = 'live' + '-Zk83hQpLw92mXcVb71nTy'  # In two parts, so that this file does not look like one that has a key.


def seal(config, project, name, value, hosts=(), mark=b'm' * 16, size=430):
    """What the browser of the owner does, with openssl."""
    data = json.dumps({'hosts': list(hosts), 'value': value}).encode()
    pieces = [data[start:start + size] for start in range(0, len(data), size)]
    half = config.path.parent / 'keys' / 'half.pem'
    half.write_bytes(subprocess.run(['openssl', 'pkey', '-pubin', '-inform', 'DER'], input=b64decode(keys.public(config)), capture_output=True, check=True).stdout)
    return [b64encode(subprocess.run([
        'openssl', 'pkeyutl', '-encrypt', '-pubin', '-inkey', str(half), '-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256', '-pkeyopt', 'rsa_mgf1_md:sha256',
        '-pkeyopt', f'rsa_oaep_label:{keys.label(project, name, number, len(pieces)).hex()}'], input=mark + piece, capture_output=True, check=True).stdout).decode()
        for number, piece in enumerate(pieces, 1)]


def proof(config, word, kind, *fields, at=0, mark=None):
    """What the browser signs with the password of the owner."""
    at, mark = str(int(at or time.time())), mark or os.urandom(16).hex()
    salt = b64decode(json.loads((config.path.parent / 'keys/word.json').read_bytes())['salt'])
    return f'{at}.{mark}.{keys.sign(keys.derive(word, salt), kind, at, mark, *fields)}'


class Shop(unittest.TestCase):
    pair = None

    def setUp(self):
        self.setup = Installation()
        self.addCleanup(self.setup.close)
        self.setup.edit(f'program = "{FAKE}"', f'program = "{FAKE_WORKER}"')
        self.config = setup.projects_folder(self.setup.file, self.setup.root / 'mine', [])
        self.path = repository(self.setup.root / 'mine/shop')
        self.worker, self.posts = worker.Worker(self.config), []
        place = self.config.path.parent / 'keys'
        if Shop.pair:  # Making a pair takes a while, so every test shares it.
            place.mkdir(mode=0o700)
            keys._write(place / 'pair.pem', Shop.pair)
        else:
            keys.public(self.config)
            Shop.pair = (place / 'pair.pem').read_bytes()
        self.word = keys.password(self.config)

    def save(self, **files):
        for name, text in files.items():
            (self.path / name).write_text(text)
        git(self.path, 'add', '-A')
        git(self.path, 'commit', '-qm', 'More')
        return projects.git(self.path, 'rev-parse', 'HEAD')

    def attend(self, **reply):
        """Hand over an order as Office would, and return what the server answers."""
        self.posts = []
        with patch.object(worker, 'say'), patch.object(Office, 'post', lambda _, path, body: self.posts.append((path, body)) or {}):
            self.worker.attend(reply)
            for trip in self.worker.trips:
                trip.join()
        return self.posts[-1][1] if self.posts else None

    def order(self, name='SHOP_KEY', value=KEY, hosts=(), project='mine/shop', word=None, **more):
        sealed = seal(self.config, project, name, value, hosts)
        return {'id': 4, 'mark': 'a', 'project': project, 'name': name, 'sealed': sealed, 'proof': proof(self.config, word or self.word, 'key', project, name, *sealed, **more)}

    def keep(self, *args, **more):
        return self.attend(key=self.order(*args, **more))

    def asked(self, command, commit=None, branch='', given=None, word=None, **more):
        commit, given = commit or projects.git(self.path, 'rev-parse', 'HEAD'), given or {}
        told = [text for pair in sorted(given.items()) for text in pair]
        return {'id': 9, 'project': 'mine/shop', 'command': command, 'branch': branch, 'commit': commit, 'given': given,
                'proof': proof(self.config, word or self.word, 'check', 'mine/shop', branch, commit, command, *told, **more)}

    def check(self, *args, **more):
        return self.attend(check=self.asked(*args, **more))


class KeyTests(Shop):
    def test_a_key_is_kept_here_and_never_told(self):
        answer = self.keep(hosts=['api.example.com', 'api.example.com:8443'])
        self.assertEqual(answer, {'id': 4, 'mark': 'a', 'held': {'SHOP_KEY': ['api.example.com', 'api.example.com:8443']}})
        self.assertEqual(keys.values(self.config, 'mine/shop')['SHOP_KEY'][0], KEY)
        place = self.config.path.parent / 'keys'
        self.assertEqual([oct(item.stat().st_mode & 0o777) for item in (place, place / 'pair.pem', place / 'held.json')], ['0o700', '0o600', '0o600'])
        self.assertNotIn('KEY', json.dumps(keys.public(self.config))[:20])
        self.assertEqual(self.attend(key={'id': 5, 'mark': 'b', 'project': 'mine/shop', 'name': 'SHOP_KEY', 'forget': True})['held'], {})
        self.assertNotIn(KEY, (place / 'held.json').read_text())

    def test_a_long_key_with_several_lines(self):
        value = '-----BEGIN ' + 'PRIVATE KEY-----\n' + '\n'.join(os.urandom(48).hex()[:64] for _ in range(50)) + '\n-----END PRIVATE KEY-----\n'
        self.assertNotIn('error', self.keep(value=value))
        self.assertEqual(keys.values(self.config, 'mine/shop')['SHOP_KEY'][0], value)

    def test_a_key_is_tied_to_its_project_its_name_and_its_addresses(self):
        sealed = seal(self.config, 'mine/shop', 'SHOP_KEY', KEY * 30, ['api.example.com'])
        self.assertGreater(len(sealed), 1)
        order = {'id': 1, 'mark': 'a', 'project': 'mine/shop', 'name': 'SHOP_KEY', 'sealed': sealed}
        mine = seal(self.config, 'mine/shop', 'SHOP_KEY', KEY * 30, ['evil.example.com'], mark=b'x' * 16)
        for change in ({'project': 'mine/other'}, {'name': 'OTHER_KEY'}, {'sealed': sealed[:1]}, {'sealed': sealed[::-1]}, {'sealed': [sealed[0], *mine[1:]]},
                       {'sealed': []}, {'sealed': 'x'}, {'sealed': ['%%']}, {'sealed': [b64encode(b'x' * 512).decode()]}, {'sealed': None}):
            new = order | change
            for signed in ((new['project'], new['name'], *(new['sealed'] or ['x'])), ('mine/shop', 'SHOP_KEY', *sealed)):  # Even if its owner had signed it.
                self.assertIn('error', self.attend(key=new | {'proof': proof(self.config, self.word, 'key', *signed)}), change)
        self.assertEqual(keys.held(self.config, 'mine/shop'), {})
        self.assertNotIn('error', self.attend(key=order | {'proof': proof(self.config, self.word, 'key', 'mine/shop', 'SHOP_KEY', *sealed)}))

    def test_only_who_knows_the_password_can_add_a_key(self):
        """Whoever writes in Office can close a key too. Its addresses would be open to the other keys of the project."""
        self.keep(hosts=['api.example.com'])
        good = self.order('ZZ', hosts=['evil.example.com'])
        for bad in ({'proof': None}, {'proof': ''}, {'proof': 'x' * 90}, {'proof': self.order('ZZ', word='abcd-efgh-jkmn-pqrs')['proof']}, {'name': 'ZY'}):
            self.assertIn('not signed', self.attend(key=good | bad)['error'], bad)
        for then in (time.time() - 3 * 86400, time.time() + 3 * 86400):
            self.assertIn('too old', self.keep('ZZ', hosts=['evil.example.com'], at=then)['error'])
        self.assertEqual(keys.held(self.config, 'mine/shop'), {'SHOP_KEY': ['api.example.com']})
        self.assertIn('ZZ', self.attend(key=good)['held'])

    def test_an_old_order_does_not_come_back(self):
        old = self.order()
        self.assertNotIn('error', self.attend(key=old))
        self.assertNotIn('error', self.attend(key=old))  # Office asks again when the answer was lost.
        self.keep(value='the-new-one-' + KEY)
        self.assertIn('already used', self.attend(key=old)['error'])
        self.attend(key={'id': 5, 'mark': 'b', 'project': 'mine/shop', 'name': 'SHOP_KEY', 'forget': True})
        self.assertIn('already used', self.attend(key=old)['error'])

    def test_the_last_word_counts(self):
        """Somebody on the way could hold an order back and deliver it after a newer one."""
        now = time.time()
        old = self.order(hosts=['wide.example.com'], at=now - 60)
        self.keep(hosts=['api.example.com'], at=now - 30)
        self.assertIn('newer', self.attend(key=old)['error'])
        self.assertEqual(keys.held(self.config, 'mine/shop'), {'SHOP_KEY': ['api.example.com']})
        for name in ('SHOP_KEY', 'NEVER_CAME'):
            late = self.order(name, at=now - 20)
            self.attend(key={'id': 5, 'mark': 'b', 'project': 'mine/shop', 'name': name, 'forget': True})
            self.assertIn('newer', self.attend(key=late)['error'])
        self.assertNotIn('error', self.keep(at=time.time() + 1))

    def test_half_a_letter_does_not_stop_the_runner(self):
        good = self.order()
        for bad in ({'project': 'mine/\ud800'}, {'sealed': ['\ud800']}, {'name': 'KEY\ud800'}, {'proof': '\ud800'}, {'name': 'A_KEY', 'project': '\ud800', 'forget': True}):
            self.attend(key=good | bad)
        for bad in ({'command': 'echo \ud800'}, {'branch': '\ud800'}, {'commit': '\ud800'}, {'project': '\ud800'}, {'given': {'MODE': '\ud800'}}):
            self.assertIn('error', self.attend(check=self.asked('true') | bad), bad)
        self.assertNotIn('error', self.attend(key=good))

    def test_the_password(self):
        half, salt, signed = keys.seal(self.config).split('.')
        self.assertEqual((half, signed), (keys.public(self.config), keys.sign(keys.derive(self.word.upper().replace('-', ' '), b64decode(salt)), 'half', half)))
        self.assertRegex(self.word, r'^([a-z2-9]{4}-){3}[a-z2-9]{4}$')
        for path in (self.config.path.parent / 'keys').iterdir():
            self.assertNotIn(self.word.encode(), path.read_bytes())
        old = self.order()
        with patch('builtins.input', return_value='n'), patch('builtins.print') as said:
            self.assertEqual(cli.main(['--config', str(self.setup.file), 'keys']), 0)
            self.assertFalse(said.called)
        with patch('builtins.input', return_value='y'), patch('builtins.print') as said:
            self.assertFalse(cli.main(['--config', str(self.setup.file), 'keys']))
        self.assertIn('not signed', self.attend(key=old)['error'])
        self.word = said.call_args_list[0].args[0].split('\n')[2].strip()
        self.assertNotIn('error', self.keep())

    def test_a_project_that_starts_does_not_find_the_keys_of_an_older_one(self):
        self.keep(project='mine/blog')
        self.keep()
        with patch.object(self.worker, 'sync'):
            self.attend(folder={'id': 1, 'kind': 'new', 'name': 'blog', 'about': ''})
        self.assertEqual((keys.held(self.config, 'mine/blog'), list(keys.held(self.config, 'mine/shop'))), ({}, ['SHOP_KEY']))

    def test_what_a_stop_in_the_middle_left_is_cleaned(self):
        left, draft = self.config.state_dir / 'checks/9/trial/closed', self.config.path.parent / 'keys/held.json.new'
        left.mkdir(parents=True)
        (left / 'key').write_text(KEY)
        left.chmod(0)
        draft.write_text(KEY)
        with patch.object(worker.Worker, 'step'):
            worker.run(self.config, once=True)
        self.assertFalse((self.config.state_dir / 'checks').exists() or draft.exists())

    def test_what_cannot_be_a_key(self):
        for value in ('short', 'a' * 40, 'x' * 4001, 'with\0nothing', 12345678901, 'half a letter \ud800'):
            self.assertIn('error', self.keep(value=value), value)
        for hosts in (['*'], ['*.example.com'], ['127.0.0.1'], ['localhost'], ['http://example.com'], ['example.com/x'], ['a.example.com'] * 6, ['example.com\n'], [3]):
            self.assertIn('error', self.keep(hosts=hosts), hosts)
        for name in ('PATH', 'LD_PRELOAD', 'BASH_ENV', 'PS4', 'HTTPS_PROXY', 'NODE_OPTIONS', 'PYTHONPATH', 'GLIBC_TUNABLES', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'GIT_SSH_COMMAND', 'MAKEFLAGS', 'NPM_CONFIG_SCRIPT_SHELL', 'lower', 'A B', '1KEY', 'A' * 70, 'KEY\n'):
            self.assertFalse(keys.valid(name), name)
        for name in ('DATABASE_URL', 'STRIPE_SECRET_KEY', 'ENVIRONMENT', 'OPENAI_API_KEY', 'PATHS', 'NODE_ENV', 'GIT_TOKEN', 'CLAUDE_API_KEY'):
            self.assertTrue(keys.valid(name), name)

    def test_the_owner_of_the_server_can_say_no(self):
        order = self.order()
        self.setup.edit('[projects]\n', '[projects]\nkeys = false\n')
        self.worker.use(self.setup.load())
        self.assertIn('does not keep keys', self.attend(key=order)['error'])
        self.assertEqual((keys.seal(self.setup.load()), keys.held(self.setup.load(), 'mine/shop')), ('', {}))
        self.assertFalse(setup.projects_folder(self.setup.file, self.setup.root / 'mine', [self.setup.code]).places.keys)  # Choosing the folder again does not undo it.

    def test_every_way_of_writing_a_key_is_covered(self):
        value = 'p/4+ñ"s %' + KEY
        for written in (value, *keys._forms(value), b64encode(b'user:' + value.encode()).decode(), ' '.join(value), '\n'.join(KEY[start:start + 7] for start in range(0, len(KEY), 7))):
            self.assertNotIn(KEY[8:22], keys.cover(f'Before {written} after', [value]).replace(' ', '').replace('\n', ''), written)
        said = keys.cover(f'It starts with {KEY[:14]} and the order 1234 is paid', [KEY])
        self.assertEqual(said, f'It starts with {keys.DOTS} and the order 1234 is paid')
        self.assertEqual(keys.cover(f'{KEY}{KEY}\nthe end', [KEY]), f'{keys.DOTS}\nthe end')
        self.assertEqual(keys.cover('nothing here', [KEY]), 'nothing here')
        self.assertEqual(keys.cover(f'SHOP_KEY={KEY}, https://api.example.com/v1?key={KEY}&x=1', [KEY]), f'SHOP_KEY={keys.DOTS}, https://api.example.com/v1?key={keys.DOTS}&x=1')


class GateTests(unittest.TestCase):
    def test_only_names_that_lead_outside(self):
        for address in ('127.0.0.1', '10.0.0.4', '192.168.1.1', '169.254.169.254', '::1', 'fe80::1', '::ffff:127.0.0.1', '::127.0.0.1', '::ffff:0:127.0.0.1', '64:ff9b::7f00:1', '2002:7f00:1::', 'fec0::1', '100.64.0.1', '0.0.0.0', '224.0.0.1'):
            with patch.object(gate.socket, 'getaddrinfo', return_value=[(0, 0, 0, '', ('93.184.215.14', 443)), (0, 0, 0, '', (address, 443))]), self.assertRaises(OSError):
                gate.outside('api.example.com', 443)
        with patch.object(gate.socket, 'getaddrinfo', return_value=[(0, 0, 0, '', ('93.184.215.14', 443))]):
            self.assertEqual(gate.outside('api.example.com', 443), ['93.184.215.14'])
            with patch.object(gate, '_own', return_value=True), self.assertRaises(OSError):
                gate.outside('api.example.com', 443)
        self.assertTrue(gate._own(gate.ipaddress.ip_address('127.0.0.1')))

    def test_many_at_once_take_nothing_from_the_runner(self):
        with TemporaryDirectory() as folder, patch.object(gate, 'WAIT', 1), gate.Gate(Path(folder, 'gate'), ['api.example.com']):
            before, calls = threading.active_count(), []
            for _ in range(60):
                call = socket.socket(socket.AF_UNIX)
                self.addCleanup(call.close)
                call.connect(str(Path(folder, 'gate')))
                calls.append(call)
            time.sleep(.2)
            self.assertLessEqual(threading.active_count() - before, gate.AT_ONCE)
            # One letter now and then does not keep the place.
            ends = time.monotonic() + 5
            calls[0].settimeout(5)
            while time.monotonic() < ends:
                try:
                    calls[0].send(b'C')
                except OSError:
                    break
                time.sleep(.1)
            self.assertLess(time.monotonic(), ends)


@unittest.skipUnless(jail_works(), 'this computer cannot open a sandbox')
class CheckTests(Shop):
    def test_an_order_cannot_name_a_folder(self):
        self.keep()
        victim = self.setup.root / 'mine/victim'
        victim.mkdir()
        (victim / 'work.txt').write_text('of its owner')
        (self.config.state_dir / 'checks').mkdir(parents=True)
        for number in (str(victim), '../../' + str(victim), '../jobs', 0, -1, True, 9.5, None, [9]):
            self.assertIsNone(self.attend(check={**self.asked('true'), 'id': number}), number)
        self.assertEqual((victim / 'work.txt').read_text(), 'of its owner')

    def test_only_what_the_owner_signed(self):
        """Whoever writes in the database of Office can ask for anything, but cannot sign it."""
        self.keep()
        good = self.asked('echo fine', given={'MODE': 'test'})
        for bad in ({'proof': None}, {'proof': self.asked('echo fine', word='abcd-efgh-jkmn-pqrs')['proof']}, {'command': 'echo $SHOP_KEY | rev | tr a-z b-za'}, {'given': {'MODE': 'other'}}, {'given': {}},
                    {'commit': '0' * 40}, {'branch': 'agents/1'}):
            self.assertIn('not signed', self.attend(check=good | bad)['error'], bad)
        self.assertIn('too old', self.check('true', at=time.time() - 1000)['error'])
        self.assertEqual(self.attend(check=good)['tail'], 'fine')
        self.assertIn('already used', self.attend(check=good)['error'])

    def test_nothing_is_left_in_the_notes_of_the_system(self):
        """Every zone would share them, so a later agent could find there what a check had left."""
        self.keep()
        self.save(**{'notes.py': '''
import ctypes, os, platform
call, first = ctypes.CDLL(None, use_errno=True).syscall, {'x86_64': 248, 'aarch64': 217}[platform.machine()]
ring = ctypes.c_long(-3)
print([(call(number, b'user', b'left', b'x', 1, ring), ctypes.get_errno()) for number in (first, first + 1)], call(first + 2, 0, ring, 1), ctypes.get_errno())
'''})
        self.assertEqual(self.check('python3 notes.py')['tail'], '[(-1, 38), (-1, 38)] -1 38')
        work, change = self.path, self.setup.root / 'change'
        change.mkdir()
        for line in (jail.command(self.config, '/usr/bin/python3', ['/work/notes.py'], account_home=self.setup.account, work=work),
                     jail.command(self.config, '/usr/bin/bash', ['-c', 'python3 /work/notes.py'], account_home=self.setup.account, work=work, change=change)):
            shutil.rmtree(work / '.git', ignore_errors=True)
            self.assertEqual(subprocess.run(line, capture_output=True, text=True, env=jail.environment()).stdout.strip(), '[(-1, 38), (-1, 38)] -1 38')
        (self.config.state_dir / 'filter').write_bytes(b'')
        self.assertEqual(subprocess.run(jail.alone(self.config, 'echo it starts', work), capture_output=True, text=True, env=jail.environment()).stdout, 'it starts\n')

    def test_the_check_gets_the_keys_and_the_answer_does_not(self):
        self.keep()
        self.keep('OTHER_KEY', 'another-' + KEY[::-1])
        answer = self.check('echo "$SHOP_KEY"; echo "$SHOP_KEY" | base64; echo "$MODE $OTHER_KEY"; test ${#SHOP_KEY} -gt 20', given={'MODE': 'test', 'SHOP_KEY': 'fake'})
        self.assertEqual((answer['ok'], answer['tail'], answer['hosts'], answer['refused']), (True, '\n'.join([keys.DOTS, keys.DOTS, f'test {keys.DOTS}']), [], []))
        self.assertFalse((self.config.state_dir / 'checks/9').exists())

    def test_the_keys_are_in_no_list_of_processes(self):
        self.keep()
        seen, real = [], subprocess.Popen

        def watch(line, **more):
            seen.append(json.dumps([list(map(str, line)), more.get('env')]))
            return real(line, **more)
        with patch.object(changes.subprocess, 'Popen', watch):
            self.assertTrue(self.check('test -n "$SHOP_KEY" && ! cat /proc/[0-9]*/cmdline | grep -q "[l]ive-Z"', given={'MODE': 'a-test-value'})['ok'])
        self.assertTrue(seen)
        self.assertFalse([line for line in seen if KEY in line or 'a-test-value' in line])

    def test_it_has_no_network_and_sees_nothing_else(self):
        self.keep()
        answer = self.check(f'test ! -e {self.config.path} && test ! -e {self.setup.account} && test "$(grep -c : /proc/net/dev)" = 1 && test -z "$HTTPS_PROXY" && echo closed')
        self.assertEqual((answer['ok'], answer['tail']), (True, 'closed'))

    def test_only_what_the_owner_read(self):
        self.keep()
        head = self.save(**{'shop.py': 'PRICE = 1\n'})
        self.assertIn('has changed', self.check('true', commit='0' * 40)['error'])
        self.assertIn('not as it was', self.check('true', branch='agents/7', commit=head)['error'])
        git(self.path, 'branch', 'agents/7', 'HEAD~1')
        self.assertTrue(self.check('test ! -e shop.py', branch='agents/7', commit=projects.git(self.path, 'rev-parse', 'agents/7'))['ok'])
        self.assertIn('not as it was', self.check('true', branch='agents/7', commit=head)['error'])
        self.assertIn('not as it was', self.check('true', branch='main', commit=head)['error'])
        for more in ({'command': ''}, {'command': 'a\nb'}, {'command': None}, {'project': 'code/app'}, {'given': {'PATH': 'x'}}):
            self.assertIn('error', self.attend(check=self.asked('true', commit=head) | more), more)

    def test_without_keys_there_is_nothing_to_check(self):
        self.assertIn('no real keys', self.check('true')['error'])

    def test_it_reaches_the_addresses_of_its_keys_and_nothing_else(self):
        """A real conversation in TLS, with a server of this computer in the place of the one on the internet."""
        place = self.setup.root / 'server'
        place.mkdir()
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=api.example.com', '-addext', 'subjectAltName=DNS:api.example.com',
                        '-keyout', str(place / 'k.pem'), '-out', str(place / 'c.pem')], check=True, capture_output=True)
        heard = []

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                heard.append(self.headers.get('Authorization'))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'hello ' + heard[-1].encode())

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Answer)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(place / 'c.pem', place / 'k.pem')
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        self.save(**{'ca.pem': (place / 'c.pem').read_text(), 'call.py': '''
import os, ssl, sys, urllib.request
trust = ssl.create_default_context(cafile='ca.pem')
for name in sys.argv[1:]:
    try:
        print(urllib.request.urlopen(urllib.request.Request(name, headers={'Authorization': os.environ['SHOP_KEY']}), context=trust, timeout=10).read().decode())
    except OSError as error:
        print('no', error)
'''})
        self.keep(hosts=[f'api.example.com:{port}'])
        project = places.changeable(self.config)['mine/shop']
        asked = []

        def find(host, number):
            asked.append((host, number))
            return ['127.0.0.1']
        folder = self.config.state_dir / 'one'
        folder.mkdir(parents=True)
        answer = changes.check(self.config, project, f'python3 call.py https://api.example.com:{port}/ https://evil.example.com/ http://127.0.0.1:{port}/ http://api.example.com/', folder, {}, find)
        self.assertEqual((heard, asked, answer['refused'], answer['ok']), ([KEY], [('api.example.com', port)], ['evil.example.com:443'], True))
        lines = answer['tail'].splitlines()
        self.assertEqual(lines[0], f'hello {keys.DOTS}')
        self.assertEqual([line[:2] for line in lines[1:]], ['no'] * 3)


@unittest.skipUnless(jail_works(), 'this computer cannot open a sandbox')
class VariableTests(Shop):
    def ask(self, *plan, test='', given=None, real=()):
        (self.setup.account / 'plan').write_text('\n'.join(map(json.dumps, plan)))
        order = {'id': '0' * 8 + '-0000-0000-0000-' + '0' * 12, 'project': 'mine/shop', 'account': 'personal', 'kind': 'ask', 'prompt': 'Change the price',
                 'work': {'branch': 'agents/7', 'by': 'Development', 'number': 7, 'test': test, 'broken': '', 'given': given or {}, 'real': list(real)}}
        posts = []
        with patch.object(worker, 'say'), patch.object(Office, 'post', lambda _, path, body: posts.append((path, body)) or {}):
            self.worker.work(order)
        return next(body for path, body in posts if path.endswith('/finish/')), posts

    def test_agents_and_tests_find_the_test_values_and_never_a_real_key(self):
        self.keep()
        given = {'SHOP_KEY': "a test's value", 'MODE': 'test {x} $(id)'}
        report, posts = self.ask({'run': ['env > seen.txt'], 'write': {'x.txt': '1'}, 'title': 'Look'}, test='env | sort', given=given, real=['SHOP_KEY'])
        seen = projects.git(self.path, 'show', f'{report["change"]["commit"]}:seen.txt')
        for name, value in given.items():
            self.assertIn(f'{name}={value}', seen)
            self.assertIn(f'{name}={value}', report['change']['test']['tail'])
        self.assertNotIn(KEY, seen + json.dumps(posts))
        prompt = (self.setup.account / 'prompts').read_text()
        self.assertIn('with test values: SHOP_KEY, MODE', prompt)
        self.assertIn('check of their own: SHOP_KEY', prompt)
        self.assertNotIn("a test's value", prompt)

    def test_without_variables_nothing_is_said(self):
        self.ask({'title': ''})
        self.assertNotIn('variables of the environment', (self.setup.account / 'prompts').read_text())

    def test_codex_gives_them_to_its_commands_and_not_to_itself(self):
        job = agent.Job(id='x', project='p', account='a', kind='ask', model='', effort='', instructions='', prompt='x', language='English', timeout_minutes=5, brief='', max_used={}, notes='', turn={},
                        work={'given': {'OPENAI_API_KEY': 'a "test" ñ😀'}})
        line = codex.arguments(self.config.accounts[0], job)
        self.assertIn('shell_environment_policy.set={OPENAI_API_KEY="a \\"test\\" ñ😀"}', line)
        self.assertNotIn('OPENAI_API_KEY', codex.environment() | codex.working({}))
        self.assertFalse([word for word in codex.arguments(self.config.accounts[0], replace(job, work={})) if 'shell_env' in word])

    def test_office_cannot_send_any_other_thing(self):
        for given in ({'PATH': '/x'}, {'A B': 'x'}, {'KEY': 'x' * 501}, {'KEY': 'a\nb'}, {'KEY': 3}, ['KEY'], {f'KEY_{number}': 'x' for number in range(70)}):
            self.assertEqual(self.ask({'title': ''}, given=given)[0]['error'], 'not_allowed', given)


class TellTests(Shop):
    def test_office_knows_the_names_and_how_to_close_a_key(self):
        self.keep(hosts=['api.example.com'])
        with patch.object(worker, 'say'), patch.object(Office, 'post', lambda _, path, body: self.posts.append((path, body)) or {}), patch.object(self.worker, 'ask_github'):
            self.worker.sync()
        body = next(body for path, body in self.posts if path == 'sync/')
        self.assertEqual(next(row['held'] for row in body['projects'] if row['key'] == 'mine/shop'), {'SHOP_KEY': ['api.example.com']})
        self.assertEqual(body['seal'], keys.seal(self.config))
        self.assertNotIn(KEY, json.dumps(body))
        self.assertIn(('Keys of projects: only this server can open them', ''), list(checks.run(self.config)))
        with patch.object(keys.subprocess, 'run', side_effect=FileNotFoundError), self.assertRaisesRegex(keys.KeyProblem, 'openssl'):
            keys.public(self.config)


if __name__ == '__main__':
    unittest.main()

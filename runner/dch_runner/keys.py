"""The real keys of a project. They stay on this host, and only a check that the owner asks for ever gets them.

What an agent reads reaches its provider, so agents work with test values and only know the names. The browser of the owner
closes a real key with the public half of a pair that is made here, so Office and whatever is between both only carry something
they cannot open. Each key is closed together with the addresses it may go to: nobody can change them without typing the key again.

Office carries the orders too, and somebody could write in its database. So this host makes a password, once, in its terminal.
The browser signs with it each key and each check, and Office never receives it. What is not signed is not done here.
"""
from base64 import b64decode, b64encode, urlsafe_b64encode
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import subprocess
import threading
import time
from urllib.parse import quote, quote_plus

from . import jail

NAME = re.compile(r'[A-Z][A-Z0-9_]{1,63}')
# What decides how a program runs is not a setting of the project.
TAKEN = re.compile(r'PATH|HOME|SHELL|PWD|USER|TERM|LANG|ENV|IFS|PS4|CI|(?:LD|DYLD|BASH|SHELLOPTS|LC)(?:_.*)?|.*_PROXY|(?:PYTHON|CODEX_|CLAUDE_CO|GIT_(?!TOKEN)|GLIBC_|PERL5|RUBY|NPM_CONFIG_)[A-Z0-9_]*'
                   r'|NODE_(?:OPTIONS|PATH|USE_ENV_PROXY|EXTRA_CA_CERTS)|(?:GNU)?MAKEFLAGS|MAKEFILES|BASHOPTS|GCONV_PATH|LOCPATH|NLSPATH|TMPDIR|_?JAVA_(?:TOOL_)?OPTIONS')
HOST = re.compile(r'(?=.{4,253}(?::|$))(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9](?::[1-9][0-9]{0,4})?')
SHORTEST, LONGEST, HOSTS, MANY = 8, 4000, 5, 30  # Letters of a key, addresses of one and keys of a project.
BITS, MARK, PIECES = 4096, 16, 16
LETTERS, ROUNDS = 'abcdefghjkmnpqrstuvwxyz23456789', 300_000  # Of the password: none that looks like another one.
PROOF = re.compile(r'([1-9][0-9]{9})\.([0-9a-f]{32})\.([A-Za-z0-9+/]{43}=)')  # When it was signed, a number that is used once and the signature.
SOON, LATER = 15 * 60, 2 * 24 * 3600  # How long a signed check is good for, and a signed key, which waits for a server that was off.
WINDOW = 12  # A piece of a key this long is covered too: programs like to print how a key starts.
DOTS = '••••••••'
AROUND = re.compile('[A-Za-z0-9+/_-]*\0[A-Za-z0-9+/_\0-]*=*')  # The rest of a word that has a piece of a key.
writing = threading.Lock()


class KeyProblem(Exception):
    """Something the owner can read."""


def _folder(config):
    place = config.path.parent / 'keys'
    place.mkdir(mode=0o700, exist_ok=True)
    return place


def _write(path, data):
    draft = path.with_name(path.name + '.new')
    draft.unlink(missing_ok=True)
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(draft, path)


def _openssl(*args, given=b''):
    try:
        result = subprocess.run(['openssl', *args], input=given, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise KeyProblem('This server needs openssl to keep keys.') from None
    if result.returncode:
        raise KeyProblem('That key could not be opened here. Load the page again and type it once more.')
    return result.stdout


def allowed(config):
    return bool(config.places and config.places.keys and jail.filtered())


def public(config):
    """The half that closes. The one that opens never leaves this host."""
    if not allowed(config):
        return ''
    with writing:
        pair = _folder(config) / 'pair.pem'
        if not pair.exists():
            _write(pair, _openssl('genpkey', '-algorithm', 'RSA', '-pkeyopt', f'rsa_keygen_bits:{BITS}'))
        return b64encode(_openssl('pkey', '-in', str(pair), '-pubout', '-outform', 'DER')).decode()


def _word(config):
    return config.path.parent / 'keys' / 'word.json'


def stamp(config):
    """Changes when the owner makes a password, so Office knows soon."""
    try:
        return _word(config).stat().st_mtime_ns
    except OSError:
        return None


def password(config):
    """Make the password that signs the orders. It is told once. This host keeps what comes out of it, to recognise a signature."""
    made, salt = '-'.join(''.join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4)), os.urandom(16)
    _write(_folder(config) / 'word.json', json.dumps({'salt': b64encode(salt).decode(), 'key': derive(made, salt).hex()}).encode())
    return made


def derive(words, salt):
    return hashlib.pbkdf2_hmac('sha256', re.sub('[^a-z0-9]', '', words.lower()).encode(), salt, ROUNDS)


def sign(key, *fields):
    """Each field goes with its length, so that two different orders never have the same signature."""
    told = b''.join(b'%d:%s' % (len(data), data) for data in (field.encode() for field in fields))
    return b64encode(hmac.digest(key, told, 'sha256')).decode()


def _key(config):
    try:
        found = json.loads(_word(config).read_bytes())
        return bytes.fromhex(found['key']), found['salt']
    except FileNotFoundError:
        raise KeyProblem('This server has no keys password yet. Run dch-runner keys there.') from None
    except (OSError, ValueError, KeyError, TypeError):
        raise KeyProblem('The keys password of this server cannot be read.') from None


def seal(config):
    """What the browser needs: the half that closes, and the proof that it comes from the host that made the password.

    Without that proof, whoever writes in Office could put a half of their own there and open what the owner types next.
    """
    if not allowed(config) or stamp(config) is None:
        return ''
    (key, salt), half = _key(config), public(config)
    return f'{half}.{salt}.{sign(key, "half", half)}'


def _signed(config, proof, patience, *fields):
    """Whether the owner asked for this, and not long ago. Returns the number of the order and when it was signed."""
    found = PROOF.fullmatch(proof) if isinstance(proof, str) else None
    if not found or not hmac.compare_digest(sign(_key(config)[0], fields[0], found[1], found[2], *fields[1:]), found[3]):
        raise KeyProblem('That order is not signed with the keys password of this server, so nothing was done.')
    if abs(time.time() - int(found[1])) > patience:
        raise KeyProblem('That order is too old, or the clock of your device is wrong. Ask for it again.')
    return found[2], int(found[1])


def _recent(rows):
    """What is older says nothing any more, because no order of that time is good."""
    return {name: then for name, then in rows.items() if then > time.time() - 2 * LATER}


def _use(found, mark, at):
    """Each order is good once."""
    if mark in found['used']:
        raise KeyProblem('That order was already used. Ask for it again.')
    found['used'] = {**_recent(found['used']), mark: at}


def _last(found, project, name, at):
    """The last word about each key is the one that counts, also when an older order was held back and arrives later."""
    place = f'{project}\n{name}'
    if at < found['last'].get(place, 0):
        raise KeyProblem('Something newer was done with that key. Type it again.')
    found['last'] = {**_recent(found['last']), place: at}


def approve(config, project, branch, commit, command, given, proof):
    """A check uses the real keys only when its owner signed all of it: what runs, on which commit and with which test values."""
    told = [text for name in sorted(given) for text in (name, given[name])]
    mark, at = _signed(config, proof, SOON, 'check', project, branch, commit, command, *told)
    with writing:
        found = _all(config)
        _use(found, mark, at)
        _save(config, found)


def sweep(config):
    """What a stop in the middle of writing left."""
    for draft in (config.path.parent / 'keys').glob('*.new'):
        draft.unlink(missing_ok=True)


def _all(config):
    try:
        found = json.loads((config.path.parent / 'keys' / 'held.json').read_bytes())
        return {'keys': dict(found['keys']), 'used': dict(found['used']), 'last': dict(found['last'])}
    except FileNotFoundError:
        return {'keys': {}, 'used': {}, 'last': {}}
    except (OSError, ValueError, KeyError, TypeError):
        raise KeyProblem('The keys kept on this server cannot be read.') from None


def _save(config, found):
    found['keys'] = {project: rows for project, rows in found['keys'].items() if rows}
    _write(_folder(config) / 'held.json', json.dumps(found).encode())


def held(config, project):
    """What this host has for a project: names and addresses, never a value."""
    return {name: row['hosts'] for name, row in _all(config)['keys'].get(project, {}).items()} if allowed(config) else {}


def values(config, project):
    return {name: (row['value'], row['hosts']) for name, row in _all(config)['keys'].get(project, {}).items()} if allowed(config) else {}


def valid(name):
    return isinstance(name, str) and bool(NAME.fullmatch(name)) and not TAKEN.fullmatch(name)


def label(project, name, number, total):
    """Ties each piece to its place, so a key of one project cannot be handed over as the one of another."""
    return f'{project}\n{name}\n{number}/{total}'.encode()


def _open(config, project, name, sealed):
    if not isinstance(sealed, list) or not 0 < len(sealed) <= PIECES or not all(isinstance(piece, str) and len(piece) <= 1000 for piece in sealed):
        raise KeyProblem('Office sent something this server does not accept.')
    pair, found, marks = str(_folder(config) / 'pair.pem'), [], set()
    for number, piece in enumerate(sealed, 1):
        try:
            given = b64decode(piece, validate=True)
        except ValueError:
            raise KeyProblem('Office sent something this server does not accept.') from None
        text = _openssl('pkeyutl', '-decrypt', '-inkey', pair, '-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256',
                        '-pkeyopt', 'rsa_mgf1_md:sha256', '-pkeyopt', f'rsa_oaep_label:{label(project, name, number, len(sealed)).hex()}', given=given)
        marks.add(text[:MARK])
        found.append(text[MARK:])
    # Anybody can close something for this host. Only who closed a piece knows its mark, so nobody can add another end to it.
    if len(marks) != 1 or len(next(iter(marks))) != MARK:
        raise KeyProblem('The pieces of that key do not belong together. Type it again.')
    return b''.join(found)


def take(config, project, name, sealed, proof):
    """Keep a key that the owner closed and signed in their browser, instead of the one there was."""
    if not allowed(config):
        raise KeyProblem('This server does not keep keys of projects.')
    if not valid(name):
        raise KeyProblem('That name cannot be used.')
    if not isinstance(sealed, list) or not all(isinstance(piece, str) for piece in sealed):
        raise KeyProblem('Office sent something this server does not accept.')
    mark, at = _signed(config, proof, LATER, 'key', project, name, *sealed)
    if _all(config)['keys'].get(project, {}).get(name, {}).get('mark') == mark:
        return  # It is kept already: only the answer was lost.
    try:
        data = json.loads(_open(config, project, name, sealed))
        value, hosts = data['value'], data['hosts']
        str(value).encode()
    except (ValueError, KeyError, TypeError):
        raise KeyProblem('That key could not be read. Type it again.') from None
    if not isinstance(value, str) or not SHORTEST <= len(value) <= LONGEST or any(ord(char) < 32 and char not in '\n\r\t' for char in value) or len(set(value)) < 4:
        raise KeyProblem(f'A key has between {SHORTEST} and {LONGEST} characters. Shorter ones could not be covered in the results.')
    if not isinstance(hosts, list) or len(hosts) > HOSTS or not all(isinstance(item, str) and HOST.fullmatch(item) for item in hosts):
        raise KeyProblem(f'Write up to {HOSTS} addresses such as api.example.com.')
    with writing:
        found = _all(config)
        rows = found['keys'].setdefault(project, {})
        if name not in rows and len(rows) >= MANY:
            raise KeyProblem(f'A project can have {MANY} keys at most.')
        _use(found, mark, at)
        _last(found, project, name, at)
        rows[name] = {'value': value.replace('\r\n', '\n'), 'hosts': sorted(set(hosts)), 'mark': mark}
        _save(config, found)


def drop(config, project, name=None):
    """Forget one key, or all of them for a project that starts now with the name of an older one. It needs no signature: it gives nothing away."""
    with writing:
        found = _all(config)
        rows = found['keys'].get(project, {})
        for key in rows if name is None else [name]:
            if valid(key) and len(project) <= 300:
                found['last'] = {**_recent(found['last']), f'{project}\n{key}': int(time.time())}
        found['keys'][project] = {key: row for key, row in rows.items() if name is not None and key != name}
        _save(config, found)


def attend(config, order):
    """Do what Office asks with one key. It can add one or forget one. Nothing here ever answers with a value."""
    project, name = str(order.get('project')), str(order.get('name'))
    try:
        if order.get('forget') is True:
            drop(config, project, name)
        else:
            take(config, project, name, order.get('sealed'), order.get('proof'))
        return {'held': held(config, project)}
    except KeyProblem as error:
        return {'error': str(error)}
    except OSError as error:
        return {'error': f'This server could not save it: {error.strerror}.'}
    except ValueError:  # Such as half of a letter, which cannot be written anywhere.
        return {'error': 'Office sent something this server does not accept.'}


def _forms(value):
    """The ways in which a program may write a key: as it is, for an address, in JSON, backwards, in base64 or in hexadecimal."""
    data = value.encode()
    yield from (value, quote(value, safe=''), quote_plus(value), json.dumps(value)[1:-1], repr(value)[1:-1], shlex.quote(value), value[::-1], data.hex(), data.hex().upper())
    for before in range(3):  # In base64 the same words look different after one or two more letters. The ends depend on what is beside them.
        for code in (b64encode, urlsafe_b64encode):
            yield code(b'\0' * before + data).decode().rstrip('=')[(0, 2, 3)[before]:-1]


def cover(text, values, loose=False):
    """The same text without the keys, whole or in pieces. Spaces and ends of line inside one do not hide it. ``loose`` is for
    names of addresses, where capital letters are lost.

    It stops accidents, such as a program that prints its settings. Code that wants to disguise a key can always find a way, which
    is why the result goes only to the owner and never to an agent.
    """
    places, pieces = [index for index, char in enumerate(text) if not char.isspace()], {}
    tight, hidden = ''.join(text[index] for index in places), bytearray(len(text))
    for form in {''.join(form.split()) for value in values for form in _forms(value)}:
        form = form.lower() if loose else form
        size = min(WINDOW, len(form))
        if size >= SHORTEST - 2:
            pieces.setdefault(size, set()).update(form[start:start + size] for start in range(len(form) - size + 1))
    for size, known in pieces.items():
        for start in range(len(tight) - size + 1):
            if tight[start:start + size] in known:
                first, last = places[start], places[start + size - 1]
                hidden[first:last + 1] = b'\1' * (last + 1 - first)
    return AROUND.sub(DOTS, ''.join('\0' if hidden[index] else char for index, char in enumerate(text)))

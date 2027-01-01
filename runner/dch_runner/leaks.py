"""Look for passwords and keys in what is about to leave this computer. No AI, and nothing found here is ever repeated.

It reads every version of every file that would go out, not only the last one: what was written and then removed is still
in the history. Two kinds of findings: the ones with the exact form of a real key, which stop everything, and the ones that
only look like one, which the owner decides after looking at them.
"""
import re
import subprocess

from . import projects

MOST, EACH, SHOWN = 300_000_000, 20_000_000, 40

# The exact form that each service gives to its keys, after the words that are always in it: finding those first is what makes it fast.
KEYS = [(what, starts.split(b' '), re.compile(form)) for what, starts, form in (
    ('a private key', b'KEY-----', rb'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:\\[nr]|[\s"\'+]){1,20}(?:Proc-Type|Version:|Comment:|[A-Za-z0-9+/=]{16})'),
    ('a key of GitHub', b'ghp_ gho_ ghu_ ghs_ ghr_ github_pat_', rb'(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40})'),
    ('a key of GitLab', b'glpat-', rb'(?<![A-Za-z0-9_-])glpat-[A-Za-z0-9_-]{20}'),
    ('a key of Claude', b'sk-ant-', rb'(?<![A-Za-z0-9_-])sk-ant-[A-Za-z0-9_-]{24}'),
    ('a key of OpenAI', b'sk-', rb'(?<![A-Za-z0-9_-])sk-(?:(?:proj|svcacct|admin)-[A-Za-z0-9_-]{24}|[A-Za-z0-9]{40})'),
    ('a key of Amazon', b'AKIA ASIA', rb'(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])'),
    ('a key of Google', b'AIza GOCSPX-', rb'(?<![A-Za-z0-9_-])(?:AIza[A-Za-z0-9_-]{35}|GOCSPX-[A-Za-z0-9_-]{28})'),
    ('a key of Slack', b'xox hooks.slack.com', rb'(?<![A-Za-z0-9])xox[abeoprs]-[A-Za-z0-9-]{20}|hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16}'),
    ('a key of Stripe', b'k_live_ whsec_', rb'(?<![A-Za-z0-9_])(?:[sr]k_live_[A-Za-z0-9]{16}|whsec_[A-Za-z0-9+/]{24})'),
    ('a key of Telegram', b':AA', rb'(?<![A-Za-z0-9])[0-9]{8,10}:AA[A-Za-z0-9_-]{33}(?![A-Za-z0-9_-])'),
    ('a key of SendGrid', b'SG.', rb'(?<![A-Za-z0-9])SG\.[A-Za-z0-9_-]{20,24}\.[A-Za-z0-9_-]{39}'),
    ('a key to publish programs', b'npm_ pypi-AgE', rb'(?<![A-Za-z0-9_])(?:npm_[A-Za-z0-9]{36}|pypi-AgE[A-Za-z0-9_-]{40})'),
    ('a key of a cloud service', b'dop_v1_ hf_ AccountKey=', rb'(?<![A-Za-z0-9_])(?:dop_v1_[0-9a-f]{64}|hf_[A-Za-z0-9]{34}|AccountKey=[A-Za-z0-9+/]{80})'),
)]
# Something called a password with a value beside it. The value is always the first group.
WORDS = [*b'passw pwd clave secret token apikey api_key api-key accesskey access_key access-key privatekey private_key private-key encryption_key credential'.split(), 'contraseña'.encode()]
QUOTED = re.compile(rb'(?i)[a-z0-9\xc3\xb1_-]{2,45}["\']?\]?[ \t]{0,8}(?:=>|:=|==?|:)[ \t]{0,8}[a-z]{0,2}["\']([^"\'\s]{8,200})["\']')
BARE = re.compile(rb'(?im)[ \t]*(?:export[ \t]+|set[ \t]+|-[ \t]+)?[a-z0-9\xc3\xb1_.-]{2,80}[ \t]{0,8}[=:][ \t]{0,8}([^"\'\s#(){}\[\],;]{8,200})[ \t]*\r?$')
ADDRESS = re.compile(rb'://[^\s/:@"\'<>]{0,80}:([^\s/@"\'<>]{4,200})@')
NAMES = re.compile(r'(?i)(?:^|/)(?:\.env(?:\.(?!example$|sample$|template$|dist$)[^/]+)?|\.netrc|\.pgpass|\.htpasswd|\.npmrc|\.pypirc|id_(?:rsa|dsa|ecdsa|ed25519)'
                   r'|credentials(?:\.json)?|[^/]+\.(?:pem|key|p12|pfx|jks|keystore|kdbx|ovpn|sqlite3?|db|dump|sql\.gz))$')
# In these, a value without quotes is a name of something else and not the value itself.
CODE = re.compile(r'(?i)\.(?:py|pyi|js|mjs|cjs|jsx|ts|tsx|vue|svelte|java|kt|scala|go|rs|rb|php|cs|c|h|cc|cpp|hpp|swift|dart|lua|html?|css|scss|less|sql)$')
# Words that stand for a value, or code that reads it from somewhere else.
EMPTY = re.compile(rb'(?i)^(?:(?-i:\$[A-Z_{(])|[<{%]|.*(?:\$\{|\{\{|<[a-z]|%\(|os\.environ|getenv|process\.env|settings\.|config\.|request\.|example|changeme|change-me|change_me'
                   rb'|your[-_]|placeholder|dummy|xxxx|\*\*\*|\.\.\.)|(.)\1*$|(?:true|false|none|null|undefined|required|password|secret|token)$)')


class TooMuch(Exception):
    """More than can be looked at here."""


def _places(data, word):
    start = data.find(word)
    while start >= 0:
        yield start
        start = data.find(word, start + len(word))


def _found(data, name=''):
    """Each thing in a text: where it starts, what it is, whether it is certain, and the words themselves."""
    for what, starts, form in KEYS:
        if any(start in data for start in starts):
            for match in form.finditer(data):
                if b'EXAMPLE' not in match[0]:  # The ones that the manuals print.
                    yield match.start(), what, True, match[0]
    low, code, seen = data.lower(), CODE.search(name), set()
    matches = [('an address with its password', ADDRESS.match(data, place)) for place in _places(data, b'://')]
    for word in WORDS:
        for place in _places(low, word):
            line = data.rfind(b'\n', max(0, place - 60), place) + 1 or (0 if place <= 60 else None)
            matches += [('a password or a key in the text', match) for match in (QUOTED.match(data, place), None if code or line is None else BARE.match(data, line))]
    for what, match in matches:
        if match and match.start(1) not in seen and not EMPTY.match(match[1]):
            seen.add(match.start(1))
            yield match.start(1), what, False, match[1]


def plain(data):
    """Text written with two bytes for each letter would hide everything."""
    return data.replace(b'\0', b'') if b'\0' in data else data


def hide(text, name):
    """The same text without what looks like a key, to show it in Office."""
    data = text.encode('utf-8', 'surrogateescape')
    for _, _, _, words in list(_found(data, name)):
        data = data.replace(words, b'\xe2\x80\xa2' * 8)
    return data.decode('utf-8', 'replace')


def _objects(path, head, known):
    """Every file version and every change that the other side would receive, with the name of each file."""
    given = '\n'.join([head, *(f'^{item}' for item in known)]).encode() + b'\n'
    line, env = [*projects.GIT, '-C', str(path)], projects.env()
    listed = subprocess.run([*line, 'rev-list', '--objects', '--stdin'], input=given, env=env, capture_output=True, timeout=300)
    if listed.returncode:
        raise TooMuch('Git could not list what would go out.')
    checked = subprocess.run([*line, 'cat-file', '--batch-check=%(objectname) %(objecttype) %(objectsize) %(rest)'], input=listed.stdout, env=env, capture_output=True, timeout=300)
    rows = [row.split(b' ', 3) for row in checked.stdout.split(b'\n') if row]
    if checked.returncode or len(rows) != listed.stdout.count(b'\n') or any(len(row) < 4 or not row[2].isdigit() for row in rows):
        raise TooMuch('Git does not have everything that would go out.')
    return [(name.decode(), kind, int(size), rest) for name, kind, size, rest in rows if kind != b'tree']


def look(path, head, known, base):
    """What looks like a password or a key in everything that would go out. ``base`` is what the other side already has of this branch."""
    rows, found, line, env = _objects(path, head, known), {}, [*projects.GIT, '-C', str(path)], projects.env()
    if sum(size for _, _, size, _ in rows) > MOST:
        raise TooMuch('It is too much to look for passwords in all of it from here.')
    listed = subprocess.run([*line, 'ls-tree', '-r', '-z', '--full-tree', head], env=env, capture_output=True, timeout=120).stdout.split(b'\0')
    now = {name: about.split(b' ')[2].decode() for about, _, name in (row.partition(b'\t') for row in listed) if name}

    def there(name):
        """The version that is already out. What it says is no news."""
        if not base:
            return b''
        result = subprocess.run([*line, 'cat-file', 'blob', b':'.join([base.encode(), name])], env=env, capture_output=True, timeout=60)
        return plain(result.stdout) if result.returncode == 0 else b''

    def add(name, number, what, sure, blob, words=b''):
        key, still = (name, what, words), now.get(name) == blob
        if key not in found or still and not found[key]['now']:
            found[key] = {'path': name, 'line': number if still or not name else 0, 'what': what, 'sure': sure, 'now': still}
    with subprocess.Popen([*line, 'cat-file', '--batch'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        for blob, kind, size, name in rows:
            if kind == b'blob' and NAMES.search(name.decode('utf-8', 'surrogateescape')) and not there(name):
                add(name, 0, 'a file that usually holds private data', False, blob)
            if size > EACH:
                add(name, 0, 'a file too large to look inside', False, blob)
                continue
            process.stdin.write(f'{blob}\n'.encode())
            process.stdin.flush()
            if process.stdout.readline().split()[1:] != [kind, str(size).encode()]:
                raise TooMuch('Git does not have everything that would go out.')
            data, out = plain(process.stdout.read(size)), None
            process.stdout.read(1)
            for start, what, sure, words in _found(data, name.decode('utf-8', 'surrogateescape')):
                out = there(name) if out is None and kind == b'blob' else out or b''
                if words not in out:
                    add(name if kind == b'blob' else b'', data.count(b'\n', 0, start) + 1 if kind == b'blob' else 0, what, sure, blob, words)
        process.stdin.close()
    ordered = sorted(found.values(), key=lambda row: (not row['sure'], not row['now'], row['path'], row['line']))
    return [{**row, 'path': row['path'].decode('utf-8', 'surrogateescape')} for row in ordered]

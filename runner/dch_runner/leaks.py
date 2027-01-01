"""Look for passwords and keys in what is about to leave this computer. No AI, and nothing found here is ever repeated.

It reads every version of every file that would go out, with every name it had, not only the last one: what was written and
then removed is still in the history. The names count too. Two kinds of findings: the ones with the exact form of a real key, which stop everything, and the ones that
only look like one, which the owner decides after looking at them.
"""
from collections import defaultdict
import re
import subprocess
import time

from . import projects

MOST, EACH, SHOWN = 300_000_000, 20_000_000, 40
SECONDS, MANY, ALL = 240, 300, 5_000  # For all of it, and how many findings are kept of one file and in total.

# The exact form that each service gives to its keys, after the words that are always in it: finding those first is what makes it fast.
KEYS = [(what, starts.split(b' '), re.compile(form)) for what, starts, form in (
    ('a private key', b'KEY-----', rb'-----BEGIN (?:[A-Z0-9]{1,20} ){0,4}PRIVATE KEY(?: BLOCK)?-----(?:\\{1,4}[nr]|[\s"\'+,]){1,200}(?:Proc-Type|Version:|Comment:|[A-Za-z0-9+/=]{16})'),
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
# Something called a password with a value beside it, in the ways that files and programs write it.
WORDS = [*b'passw passphrase passcode pass pwd clave secret token apikey api_key api-key accesskey access_key access-key privatekey private_key private-key'
         b' encryption_key signing_key master_key credential'.split(), 'contraseña'.encode()]
_NAME, _QUOTE, _VALUE = rb'[a-z0-9\xc3\xb1_-]{2,45}+', rb'\\{0,3}["\']', rb'(?P<value>[^"\'\s]{8,8000}+)["\']'
# Each one starts at the word itself.
NEAR = [re.compile(rb'(?i)' + form) for form in (
    _NAME + rb'(?:' + _QUOTE + rb')?\]?(?:[ \t]{0,4}:[ \t]{0,4}[a-z][a-z0-9_.|<>\[\] ]{0,40}|[ \t]{1,4}string)?[ \t]{0,8}(?:=>|:=|==?|:|\|\||\?\?)[ \t]{0,8}[a-z]{0,2}' + _QUOTE + _VALUE,
    _NAME + rb'>(?P<value>[^<>"\'\s]{8,8000}+)</',
    _NAME + rb'["\'][ \t]{1,8}value[ \t]?=[ \t]?["\']' + _VALUE,
    _NAME + rb'\([ \t]{0,4}' + _QUOTE + rb'(?=[^"\'\s]{0,200}[0-9])' + _VALUE)]  # Only with a number: most calls have a name there.
# In these two the value has no quotes, which in code means another thing.
INLINE = re.compile(rb'(?i)' + _NAME + rb'=(?P<value>[^"\'\s({\[<,&;`\\][^"\'\s&;`]{7,8000}+)')
LINE = re.compile(rb'(?im)[ \t]*(?:(?:export|set|env|arg|local|readonly|declare|-)[ \t]+){0,2}[a-z0-9\xc3\xb1_.-]{2,80}[ \t]{0,8}[=:][ \t]{0,8}'
                  rb'(?P<value>[^"\'\s({\[<,][^"\'\s]{7,8000}+)(?=[ \t]*\r?$|[ \t]+(?:#|//|;))')
# And these start at other words: an address, a header, a session, and a value to use when the real one is missing.
ALONE = [(what, starts, re.compile(form)) for what, starts, form in (
    ('an address with its password', b'://', rb'://[^\s/:@"\'<>]{0,80}+:(?P<value>[^\s/@"\'<>]{4,1000}+)@'),
    ('a key in a header', b'bearer ', rb'(?i)bearer[ \t]{1,4}(?P<value>[a-z0-9._~+/=-]{20,8000}+)'),
    ('a key in a header', b'authorization', rb'(?i)authorization(?:\\{0,3}["\'])?\]?[ \t]{0,4}[:=,][ \t]{0,4}(?:\\{0,3}["\'])?(?:basic|token|digest|apikey)[ \t]{1,4}(?P<value>[^\s"\'<>{}$]{12,8000}+)'),
    ('the key of a session', b'eyj', rb'(?P<value>eyJ[A-Za-z0-9_-]{10,2000}+\.eyJ[A-Za-z0-9_-]{10,8000}+\.[A-Za-z0-9_-]{10,2000}+)'),
    *(('a password or a key in the text', starts, rb'(?i)[a-z.]{3,12}\([ \t]{0,4}\\{0,3}["\'](?P<name>[^"\'\n]{1,80}+)["\'][ \t]{0,4},[ \t]{0,4}(?:[a-z_]{1,12}[ \t]?=[ \t]?)?\\{0,3}["\']' + _VALUE)
      for starts in (b'env(', b'.get(', b'config(', b'fetch(', b'define(')))]
NAMES = re.compile(r'(?i)(?:^|/)(?:(?!example\.|sample\.|template\.)[^/]*\.env(?:\.(?!example$|sample$|template$|dist$)[^/]+)?|\.envrc|[._]netrc|\.pgpass|\.my\.cnf|\.htpasswd|\.npmrc|\.pypirc'
                   r'|\.git-credentials|\.dockercfg|\.docker/config\.json|\.kube/config|kubeconfig|\.vault-token|\.s3cfg|\.boto|id_(?:rsa|dsa|ecdsa|ed25519)(?![^/]*\.pub$)[^/]*|wp-config\.php'
                   r'|credentials(?:\.json)?|(?:client_secret|service[-_]?account)[^/]*\.json|secrets?\.(?:ya?ml|json|toml|ini)|[^/]*(?:dump|backup)[^/]*\.sql'
                   r'|[^/]+\.(?:pem|key|p12|pfx|ppk|jks|keystore|kdbx|ovpn|sqlite3?|db|dump|sql\.gz|tfstate(?:\.backup)?|tfvars))$')
PACKED = re.compile(r'(?i)\.(?:zip|tar|tgz|tbz2?|txz|gz|bz2|xz|zst|7z|rar|jar|war|whl|apk|ipa|xlsx|docx|pptx|ods|odt)$')
# In these, a value without quotes is a name of something else and not the value itself.
CODE = re.compile(r'(?i)\.(?:py|pyi|js|mjs|cjs|jsx|ts|tsx|vue|svelte|java|kt|scala|go|rs|rb|php|cs|c|h|cc|cpp|hpp|swift|dart|lua|html?|css|scss|less|sql)$')
# Words that stand for a value, or code that reads it from somewhere else.
EMPTY = re.compile(rb'(?i)^(?:(?-i:\$[A-Z_{(])|[<{%]|.*(?:\$\{|\{\{|<[a-z _-]{1,40}>|%\(|os\.environ|getenv|process\.env|settings\.|config\.|request\.|(?<![a-z0-9])example(?![a-z0-9])|changeme|change-me|change_me'
                   rb'|your[-_]|placeholder|dummy|xxxx|\*\*\*|\.\.\.)|(.)\1*$|(?:true|false|none|null|undefined|required|password|secret|token|same-origin)$)')
SIGN, BODY = re.compile(rb'(?m)^[+ -]'), re.compile(rb'(?s)(PRIVATE KEY(?: BLOCK)?-----).*?(-----END|\Z)')
DOTS = '••••••••'.encode()


class TooMuch(Exception):
    """More than can be looked at here."""


def _places(data, word, until):
    start = data.find(word)
    while start >= 0:
        if until and time.monotonic() > until:
            raise TooMuch('It would take too long to look for passwords in all of it from here.')
        yield start
        start = data.find(word, start + len(word))


def _found(data, code=False, until=None):
    """Each thing in a text: where it starts, what it is, whether it is certain, and the words themselves. The certain ones come first."""
    for what, starts, form in KEYS:
        if any(start in data for start in starts):
            for match in form.finditer(data):
                if b'EXAMPLE' not in match[0]:  # The ones that the manuals print.
                    yield match.start(), what, True, match[0]
    low, seen = data.lower(), set()

    def matches():
        for what, starts, form in ALONE:
            for place in _places(low, starts, until):
                match = form.match(data, place)
                if match and ('name' not in form.groupindex or any(word in match['name'].lower() for word in WORDS)):
                    yield what, match
        for word in WORDS:
            for place in _places(low, word, until):
                if word == b'pass' and low[place + 4:place + 5].isalpha():
                    continue  # Passed, passenger.
                line = data.rfind(b'\n', max(0, place - 60), place) + 1 or (0 if place <= 60 else None)
                for match in (*(form.match(data, place) for form in NEAR), None if code else INLINE.match(data, place), None if code or line is None else LINE.match(data, line)):
                    if match and place < match.start('value'):
                        yield 'a password or a key in the text', match
    for what, match in matches():
        start = match.start('value')
        if start not in seen and not EMPTY.match(match['value']):
            seen.add(start)
            yield start, what, False, match['value']


def plain(data):
    """Text written with two bytes for each letter would hide everything."""
    return data.replace(b'\0', b'') if b'\0' in data else data


def hide(text, name=''):
    """The same text without what looks like a key, to show it in Office. Also when each line has the sign of a change before it."""
    data, code, found = text.encode('utf-8', 'surrogateescape'), bool(CODE.search(name)), set()
    versions = {data, SIGN.sub(b'', data)}
    if any(KEYS[0][2].search(version) for version in versions):
        data = BODY.sub(rb'\1 ' + DOTS + rb' \2', data)
    for version in versions:
        for _, _, _, words in _found(version, code):
            found.update(piece for piece in words.split(b'\n') if piece.strip())
            if len(found) > MANY:
                return ''
    for words in sorted(found, key=len, reverse=True):
        data = data.replace(words, DOTS)
    return data.decode('utf-8', 'replace')


def _outgoing(path, head, known):
    """Every file version and every change that the other side would receive, and every name that each file version had."""
    given = '\n'.join([head, *(f'^{item}' for item in known)]).encode() + b'\n'

    def git(*args, given):
        result = subprocess.run([*projects.GIT, '-C', str(path), *args], input=given, env=projects.env(), capture_output=True, timeout=300)
        if result.returncode:
            raise TooMuch('Git does not have everything that would go out.')
        return result.stdout
    listed = git('rev-list', '--objects', '--no-object-names', '--stdin', given=given)
    rows = [row.split(b' ') for row in git('cat-file', '--batch-check=%(objectname) %(objecttype) %(objectsize)', given=listed).split(b'\n') if row]
    if len(rows) != listed.count(b'\n') or any(len(row) != 3 or not row[2].isdigit() for row in rows):
        raise TooMuch('Git does not have everything that would go out.')
    # A join of several lines only says what is in none of them: the rest was said by the change that made it.
    changes = b''.join(name + b'\n' for name, kind, _ in rows if kind == b'commit')
    parts, names = git('diff-tree', '--stdin', '-r', '-c', '--root', '-z', '--raw', '--no-renames', '--no-commit-id', given=changes).split(b'\0'), defaultdict(set)
    for about, name in zip(parts[::2], parts[1::2]):
        fields = about.lstrip(b':').split(b' ')
        made = fields[len(fields) - 2].decode()
        if made.strip('0'):
            names[made].add(name)
    return [(name.decode(), kind, int(size)) for name, kind, size in rows if kind != b'tree'], names


def look(path, head, known, base, branch=''):
    """What looks like a password or a key in everything that would go out, and the name of every file in it.

    ``base`` is what the other side already has of this branch.
    """
    until = time.monotonic() + SECONDS
    (rows, names), found, line, env = _outgoing(path, head, known), {}, [*projects.GIT, '-C', str(path)], projects.env()
    if sum(size for _, _, size in rows) > MOST:
        raise TooMuch('It is too much to look for passwords in all of it from here.')
    listed = subprocess.run([*line, 'ls-tree', '-r', '-z', '--full-tree', head], env=env, capture_output=True, timeout=120).stdout.split(b'\0')
    now = {name: about.split(b' ')[2].decode() for about, _, name in (row.partition(b'\t') for row in listed) if name}

    def there(name):
        """The version that is already out, if there is one. What it says is no news."""
        if not base:
            return None
        result = subprocess.run([*line, 'cat-file', 'blob', b':'.join([base.encode(), name])], env=env, capture_output=True, timeout=60)
        return plain(result.stdout) if result.returncode == 0 else None

    def add(name, number, what, sure, blob, words=b''):
        key, still = (name, what, words), blob is not None and now.get(name) == blob
        if key not in found or still and not found[key]['now']:
            found[key] = {'path': name, 'line': number if still else 0, 'what': what, 'sure': sure, 'now': still}
            if len(found) > ALL:
                raise TooMuch('Too many things in it look like a password.')
    for _, what, sure, words in _found(branch.encode('utf-8', 'surrogateescape'), until=until):
        add(b'', 0, f'{what}, in the name of the branch', sure, None, words)
    for name, blob in sorted({(name, blob) for blob, given in names.items() for name in given}):
        text = name.decode('utf-8', 'surrogateescape')
        what = 'a file that usually holds private data' if NAMES.search(text) else 'a packed file, which is not opened' if PACKED.search(text) else ''
        inside = list(_found(name, until=until))
        if (what or inside) and there(name) is None:
            for told, sure in [(what, False)] * bool(what) + [(f'{kind}, in its name', sure) for _, kind, sure, _ in inside]:
                add(name, 0, told, sure, blob)
    with subprocess.Popen([*line, 'cat-file', '--batch'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            for blob, kind, size in rows:
                # The same content may have had several names. The one it has now says more to the owner.
                called = sorted(names.get(blob, ()), key=lambda name: (now.get(name) != blob, name)) if kind == b'blob' else []
                if size > EACH:
                    add(called[0] if called else b'', 0, 'a file too large to look inside', False, blob)
                    continue
                process.stdin.write(f'{blob}\n'.encode())
                process.stdin.flush()
                if process.stdout.readline().split()[1:] != [kind, str(size).encode()]:
                    raise TooMuch('Git does not have everything that would go out.')
                data, news, out = plain(process.stdout.read(size)), [], None
                process.stdout.read(1)
                code = bool(called) and all(CODE.search(name.decode('utf-8', 'surrogateescape')) for name in called)
                for start, what, sure, words in _found(data, code, until):
                    if out is None:
                        out = {row[3] for name in called[:20] for row in _found(there(name) or b'', code, until)}
                    if words not in out:
                        news.append((start, what, sure, words))
                        if len(news) > MANY:
                            add(called[0] if called else b'', 0, 'too many things like a password to list them', False, blob)
                            break
                number, last = 1, 0
                for start, what, sure, words in sorted(news):  # Counting from the last one and not from the top, which would take for ever.
                    number, last = number + data.count(b'\n', last, start), start
                    add(called[0] if called else b'', number, what, sure, blob, words)
        finally:
            process.stdin.close()
            process.kill()
    ordered = sorted(found.values(), key=lambda row: (not row['sure'], not row['now'], row['path'], row['line']))
    return [{**row, 'path': row['path'].decode('utf-8', 'surrogateescape')} for row in ordered], {name.decode('utf-8', 'surrogateescape') for given in names.values() for name in given}

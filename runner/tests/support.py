"""Disposable installations for the tests. Nothing touches the real home folder."""
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch
from urllib.error import URLError

from dch_runner import config, jail, programs

FAKE = Path(__file__).with_name('fake_claude.sh')
FAKE_WORKER = Path(__file__).with_name('fake_worker.py')  # Claude for an agent that works.
FAKE_CODEX = Path(__file__).with_name('fake_codex.sh')
TOKEN = 't' * 43
patch.object(programs, 'urlopen', side_effect=URLError('no internet in the tests')).start()


def git(folder, *args):
    subprocess.run(['git', '-C', str(folder), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args],
                   check=True, capture_output=True)


def repository(path, commit=True):
    path.mkdir(parents=True)
    git(path, 'init', '-q', '-b', 'main')
    (path / 'README.md').write_text('Proyecto de prueba')
    (path / '.gitignore').write_text('.env\nignored.txt\n')
    if commit:
        git(path, 'add', '.')
        git(path, 'commit', '-qm', 'uno')
    (path / '.env').write_text('SECRET=1')
    (path / 'ignored.txt').write_text('x')
    return path


class Installation:
    def __init__(self, url='https://office.example.com', session='ok'):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.temporary.name))
        self.code = self.root / 'code'
        repository(self.code / 'app')
        self.account = self.root / 'account'
        self.account.mkdir()
        if session:
            (self.account / 'session').write_text(session)
        self.file = self.root / 'settings/config.toml'
        self.file.parent.mkdir()
        self.write('settings/token', TOKEN)
        self.write('settings/config.toml', f'''
name = "prueba"
state_dir = "{self.root}/state"
[office]
url = "{url}"
[programs]
codex = "{FAKE_CODEX}"
claude = "{FAKE}"
[[accounts]]
name = "personal"
provider = "claude"
home = "{self.account}"
program = "{FAKE}"
[[folders]]
name = "code"
path = "{self.code}"
''')

    def write(self, name, text):
        path = self.root / name
        path.write_text(text)
        path.chmod(0o600)

    def edit(self, old, new):
        text = self.file.read_text()
        assert old in text
        self.file.write_text(text.replace(old, new))

    def load(self):
        return config.load(self.file)

    def close(self):
        self.temporary.cleanup()


def jail_works():
    installation = Installation()
    try:
        jail.check(installation.load())
        return True
    except jail.JailError:
        return False
    finally:
        installation.close()

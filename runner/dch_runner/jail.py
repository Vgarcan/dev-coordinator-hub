"""Run one program inside bubblewrap, seeing only what the job needs.

The home folder, SSH keys, other projects, other accounts and the Docker socket
do not exist inside. The program of the agent needs the network to reach its provider,
so the commands that an agent chooses never run there: they get a second jail inside the
first one, with no network and without the session of the account.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import threading

from .config import PIECES

WORK = '/work'
PICTURES = '/pictures'
ACCOUNT = '/account'
TOOLS = '/tools'
SHARED = '/opt/agent/tmp'  # What commands find as /tmp. The program keeps its own files in the real one, and no command may touch them.
SHOWN = '/shown'  # Where an agent that works leaves the pictures it wants the owner to see.
BROWSER = '/opt/agent/browser'
PYTHON = '/usr/bin/python3'  # The one of the system, which every jail has.
SHELLS = ('bash', 'sh', 'dash', 'zsh', 'ksh', 'fish')
SYSTEM = ('/bin', '/sbin', '/lib', '/lib32', '/lib64')
ETC = ('ssl', 'pki', 'ca-certificates', 'crypto-policies', 'resolv.conf', 'hosts',
       'nsswitch.conf', 'localtime', 'alternatives', 'ld.so.cache', 'fonts')


# Takes the place of every shell for an agent that works. A command that cannot be closed in does not run.
CLOSED = '''#!/opt/agent/shells/bash
args=()
for real in /opt/agent/shells/*; do args+=(--ro-bind "$real" "/usr/bin/${{real##*/}}"); done
while IFS= read -r tool; do [ -n "$tool" ] && args+=(--ro-bind "{tools}/$tool" "{work}/$tool"); done < /opt/agent/tools
case "$PWD" in {work}|{work}/*) here=$PWD;; *) here={work};; esac
ulimit -c 0 -f {largest}
exec {bwrap} --unshare-all --die-with-parent --ro-bind / / --bind {work} {work} --bind {shared} /tmp --bind {shown} {shown} --dev /dev --proc /proc \\
  --tmpfs {account} --tmpfs /home --dir /home/agent "${{args[@]}}" --clearenv {settings} --chdir "$here" -- "$0" "$@"
'''
# What an agent uses to take a picture of a page that it has started in the same command.
PICTURE = '''#!/usr/bin/bash
[ $# -ge 2 ] || {{ echo "Use: picture ADDRESS NAME [WIDTH] [HEIGHT]" >&2; exit 2; }}
case "$1" in http://127.0.0.1*|http://localhost*|file:///work/*) ;; *) echo "Only pages of this copy, such as http://127.0.0.1:8000/" >&2; exit 2;; esac
if [[ "$1" =~ ^http://[^/:]+:([0-9]+) ]]; then for _ in $(seq 100); do (echo > "/dev/tcp/127.0.0.1/${{BASH_REMATCH[1]}}") 2>/dev/null && break; sleep 0.2; done; fi
name=${{2//[^A-Za-z0-9_-]/-}} width=${{3//[^0-9]/}} height=${{4//[^0-9]/}}
width=${{width:-390}} height=${{height:-844}}
timeout 40 {browser} --headless --no-sandbox --disable-gpu --disable-dev-shm-usage --hide-scrollbars --user-data-dir=/tmp/browser --virtual-time-budget=4000 \\
  --window-size="$width,$height" --screenshot="{shown}/${{name:0:60}}.jpg" "$1" > /tmp/browser.log 2>&1
[ -s "{shown}/${{name:0:60}}.jpg" ] && echo "Saved {shown}/${{name:0:60}}.jpg" || {{ tail -5 /tmp/browser.log >&2; exit 1; }}
'''
LARGEST = 1_000_000  # The size of a file that a command may write, in blocks of 1024 bytes.
# Whatever an agent starts inherits these limits. When memory runs out, the system ends it before the runner.
LIMITED = f'ulimit -c 0 -f {LARGEST}; echo 800 > /proc/self/oom_score_adj; exec "$@"'


# The system keeps small notes in memory for its programs (add_key, request_key and keyctl), and every zone would share them: what
# one leaves, another could find. For each kind of computer, its name for the system and the numbers of those three.
NOTES = {'x86_64': (0xC000003E, (248, 249, 250)), 'aarch64': (0xC00000B7, (217, 218, 219))}
# Opens the filter where no other file is, and hands it over. Without it, nothing starts.
FILTERED = 'exec {filter}<"$1" || exit 1; program=$2; shift 2; exec "$program" --seccomp "$filter" "$@"'


class JailError(Exception):
    pass


def filtered():
    """Whether this computer is of a kind whose notes can be closed."""
    return os.uname().machine in NOTES


def _filter(config):
    """A small program for the system, which answers that those three do not exist. So it does to calls written for another kind of computer."""
    system, notes = NOTES[os.uname().machine]
    rules = [(0x20, 0, 0, 4), (0x15, 1, 0, system), (0x06, 0, 0, 0x50000 | 38), (0x20, 0, 0, 0)]  # Which kind of call, and which one.
    rules += [(0x35, 0, 1, 0x40000000), (0x06, 0, 0, 0x50000 | 38)] if system == 0xC000003E else []  # The other way of writing them.
    for number in notes:
        rules += [(0x15, 0, 1, number), (0x06, 0, 0, 0x50000 | 38)]
    data = b''.join(struct.pack('=HBBI', *rule) for rule in [*rules, (0x06, 0, 0, 0x7FFF0000)])
    path = config.state_dir / 'filter'
    try:
        if path.read_bytes() == data:
            return path
    except OSError:
        pass
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    draft = path.with_name(f'filter.{os.getpid()}.{threading.get_ident()}')
    draft.write_bytes(data)
    os.replace(draft, path)
    return path


def started(config, line):
    """The same program, without the notes that the system keeps for everybody."""
    return ['/usr/bin/bash', '-c', FILTERED, 'bash', str(_filter(config)), *line] if filtered() else line


def limited(line):
    return ['/usr/bin/bash', '-c', LIMITED, 'bash', *line]


def environment(**extra):
    """Start from nothing. The runner's own variables may hold secrets."""
    return {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/home/agent',
            'LANG': 'C.UTF-8', 'TERM': 'dumb', **extra}


def browser(config):
    """A browser that can take pictures: the one in the configuration, one of this computer or the newest that Playwright left. It installs none."""
    if config.browser == 'none':
        return None
    found = [shutil.which(os.path.expanduser(name)) for name in ([config.browser] if config.browser else ['chromium', 'chromium-browser', 'google-chrome'])]
    if not config.browser:
        found += sorted(map(str, Path('~/.cache/ms-playwright').expanduser().glob('chromium_headless_shell-*/*/chrome-headless-shell')), key=lambda name: (len(name), name), reverse=True)
    return next((Path(os.path.realpath(name)) for name in found if name and os.access(name, os.X_OK)), None)


def inside(tools):
    """What a command of the project finds: the programs that are already installed for it, and nothing that leaves traces."""
    found = [f'{WORK}/{name}/{"bin" if name.endswith("venv") else ".bin"}' for name in tools]
    return environment(PATH=':'.join([*found, '/opt/agent/bin:/usr/local/bin:/usr/bin:/bin']), PYTHONDONTWRITEBYTECODE='1', CI='1')


def program_path(program):
    found = shutil.which(os.path.expanduser(program))
    if not found:
        raise JailError(f'The program "{program}" was not found.')
    return Path(os.path.realpath(found))


def _base(config, *, network):
    """An empty computer with the programs of this one and nothing of its owner."""
    bwrap = shutil.which(config.bwrap)
    if not bwrap:
        raise JailError(f'bubblewrap ("{config.bwrap}") was not found.')
    line = [bwrap, '--unshare-all', *(['--share-net'] if network else []), '--die-with-parent', '--new-session',
            '--ro-bind', '/usr', '/usr']
    for name in SYSTEM:
        if os.path.islink(name):
            line += ['--symlink', os.readlink(name), name]
        elif os.path.isdir(name):
            line += ['--ro-bind', name, name]
    for name in ETC:
        line += ['--ro-bind-try', f'/etc/{name}', f'/etc/{name}']
    line += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--tmpfs', '/home', '--dir', '/home/agent']
    for path in config.read_only:
        line += ['--ro-bind', str(path), str(path)]
    return line


def _shells():
    """Every shell of this computer by its real place, once each."""
    found = {}
    for name in SHELLS:
        for folder in ('/usr/bin', '/bin', '/usr/local/bin'):
            real = os.path.realpath(f'{folder}/{name}')
            if os.path.isfile(real):
                found[real] = os.path.basename(real)
    if '/usr/bin/bash' not in found or any(os.path.dirname(real) != '/usr/bin' for real in found):
        raise JailError('The shells of this computer are not in /usr/bin, so commands cannot be closed in.')
    return found


def _closed(config, folder, tools, shows, given):
    """Put a second jail in the place of every shell, so that no command an agent chooses has network or sees its session."""
    bwrap = os.path.realpath(shutil.which(config.bwrap) or '')
    if not bwrap.startswith('/usr/'):
        raise JailError('bubblewrap is not in /usr, so commands cannot be closed in.')
    script, listed = folder / 'closed', folder / 'tools'
    settings = ' '.join(f'--setenv {name} {shlex.quote(value)}' for name, value in {**inside(tools), **given}.items())
    script.write_text(CLOSED.format(shared=SHARED, shown=SHOWN, tools=TOOLS, work=WORK, account=ACCOUNT, largest=LARGEST, bwrap=bwrap, settings=settings), encoding='utf-8')
    script.chmod(0o755)
    listed.write_text(''.join(f'{name}\n' for name in tools), encoding='utf-8')
    (folder / 'shown').mkdir(exist_ok=True)
    line = ['--ro-bind', str(listed), '/opt/agent/tools', '--tmpfs', SHARED, '--bind', str(folder / 'shown'), SHOWN]
    for name, path in tools.items():
        line += ['--ro-bind', str(path), f'{TOOLS}/{name}']
    for real, name in _shells().items():
        line += ['--ro-bind', real, f'/opt/agent/shells/{name}']
    for real in _shells():
        line += ['--ro-bind', str(script), real]
    if shows:
        place = str(shows) if str(shows).startswith('/usr/') else f'{BROWSER}/{shows.name}'
        (folder / 'picture').write_text(PICTURE.format(browser=shlex.quote(place), shown=SHOWN), encoding='utf-8')
        (folder / 'picture').chmod(0o755)
        line += ['--ro-bind', str(folder / 'picture'), '/opt/agent/bin/picture']
        line += ['--ro-bind', str(shows.parent), BROWSER] if place != str(shows) else []
    return line


def command(config, program, args, *, account_home, work=None, files=None, change=None, closed=True, tools=None, shows=None, given=None):
    """Build the bubblewrap command for the program of an agent. The project copy and ``files`` are mounted read-only.

    ``change`` is a folder of this job, for an agent that works: the copy can be written and every shell opens the second jail.
    A program that closes its commands in by itself (``closed=False``) finds the ``tools`` of the project in the copy instead.
    ``shows`` is a browser for taking pictures of what changed. ``given`` are the variables of the project, with test values: only its
    commands find them, and not the program of the agent, which could take one for a setting of its own.
    """
    line = _base(config, network=True)
    executable = program_path(program)
    visible = [Path('/usr'), *config.read_only]
    name = str(executable)
    if not any(root in executable.parents for root in visible):
        name = f'/opt/agent/{executable.name}'
        line += ['--ro-bind', str(executable), name]
        for piece in PIECES.get(executable.name, ()):
            if (executable.parent / piece).is_file():
                line += ['--ro-bind', str(executable.parent / piece), f'/opt/agent/{piece}']
    line += ['--bind', str(account_home), ACCOUNT]
    if work:
        line += ['--bind' if change else '--ro-bind', str(work), WORK, '--chdir', WORK]
    if change:
        # The program of the agent may run git by itself, outside the second jail. A repository made there could tell it what to run.
        (change / 'empty').mkdir(exist_ok=True)
        line += ['--ro-bind', str(change / 'empty'), f'{WORK}/.git']
        if closed:
            line += _closed(config, change, tools or {}, shows, given or {})
        else:
            for place, path in (tools or {}).items():
                line += ['--ro-bind', str(path), f'{WORK}/{place}']
    for inside_path, path in (files or {}).items():
        line += ['--ro-bind', str(path), inside_path]
    line += ['--', name, *args]
    line = started(config, line)
    return limited(line) if change else line


def alone(config, words, work, tools=None, given=None, gate=None):
    """Run a command of the project on a copy, such as its tests: no network, no account and no agent.

    ``given`` is an open file with its variables, as ``handed`` leaves them. ``gate`` is the only way out, for a check with real keys.
    """
    line = [*_base(config, network=False), '--bind', str(work), WORK, '--chdir', WORK]
    if given is not None:
        line += ['--args', str(given)]
    start = []
    if gate:
        if not os.access(PYTHON, os.X_OK):
            raise JailError(f'{PYTHON} is missing, and a check that connects to somewhere needs it.')
        line += ['--ro-bind', str(Path(__file__).with_name('bridge.py')), '/opt/agent/bridge.py', '--bind', str(gate), '/opt/agent/gate']
        start = [PYTHON, '-I', '/opt/agent/bridge.py', '/opt/agent/gate']
    for name, path in (tools or {}).items():
        line += ['--ro-bind', str(path), f'{WORK}/{name}']
    return limited(started(config, [*line, '--', *start, '/usr/bin/bash', '-c', words]))


@contextmanager
def handed(given):
    """Variables for the closed zone, in memory. Neither the list of processes nor the shell outside of it ever has them."""
    if not given:
        yield None
        return
    with os.fdopen(os.memfd_create('given'), 'w+b') as file:
        file.write(b''.join(b'--setenv\0%s\0%s\0' % (name.encode(), value.encode()) for name, value in given.items()))
        file.flush()
        file.seek(0)
        yield file.fileno()


def ask(config, program, args, account_home, env):
    """Run a short command that needs no project and return its result."""
    line = command(config, program, args, account_home=account_home)
    try:
        return subprocess.run(line, env=env, capture_output=True, text=True, errors='replace',
                              timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise JailError(str(error)) from None


def _probe(config, line, problem):
    try:
        result = subprocess.run(line, env=environment(), capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise JailError(str(error)) from None
    if result.stdout.strip() != 'ok':
        raise JailError(result.stderr.strip()[-300:] or problem)


def check(config):
    """Prove that a jail opens and hides the home folder on this machine."""
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    script = 'test ! -e "$1" && test ! -S /var/run/docker.sock && test ! -S /run/docker.sock && echo ok'
    _probe(config, command(config, 'sh', ['-c', script, 'sh', str(config.path)], account_home=config.state_dir), 'The sandbox does not hide private files.')


def check_closed(config):
    """Prove that the commands of an agent that works have no network and cannot see the session of its account."""
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=config.state_dir) as folder:
        folder = Path(folder)
        work, account = folder / 'work', folder / 'account'
        for path in (work, account):
            path.mkdir()
        (account / 'session').touch()
        script = (f'test ! -e {ACCOUNT}/session && test "$(ls /sys/class/net 2>/dev/null | grep -vx lo)" = "" && test "$(grep -c : /proc/net/dev)" = 1 '
                  f'&& touch {WORK}/mark && ! touch /opt/mark 2>/dev/null && echo ok')
        _probe(config, command(config, 'sh', ['-c', script], account_home=account, work=work, change=folder),
               'The commands of an agent would reach the network or its session.')

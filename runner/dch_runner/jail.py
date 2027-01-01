"""Run one program inside bubblewrap, seeing only what the job needs.

The home folder, SSH keys, other projects, other accounts and the Docker socket
do not exist inside. The network is shared, so keep network tools away from the
agent until outgoing traffic is filtered.
"""
import os
from pathlib import Path
import shutil
import subprocess

WORK = '/work'
PICTURES = '/pictures'
ACCOUNT = '/account'
SYSTEM = ('/bin', '/sbin', '/lib', '/lib32', '/lib64')
ETC = ('ssl', 'pki', 'ca-certificates', 'crypto-policies', 'resolv.conf', 'hosts',
       'nsswitch.conf', 'localtime', 'alternatives', 'ld.so.cache')


class JailError(Exception):
    pass


def environment(**extra):
    """Start from nothing. The runner's own variables may hold secrets."""
    return {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/home/agent',
            'LANG': 'C.UTF-8', 'TERM': 'dumb', **extra}


def program_path(program):
    found = shutil.which(os.path.expanduser(program))
    if not found:
        raise JailError(f'The program "{program}" was not found.')
    return Path(os.path.realpath(found))


def command(config, program, args, *, account_home, work=None, files=None):
    """Build the bubblewrap command. The project copy and ``files`` are mounted read-only."""
    bwrap = shutil.which(config.bwrap)
    if not bwrap:
        raise JailError(f'bubblewrap ("{config.bwrap}") was not found.')
    jail = [bwrap, '--unshare-all', '--share-net', '--die-with-parent', '--new-session',
            '--ro-bind', '/usr', '/usr']
    for name in SYSTEM:
        if os.path.islink(name):
            jail += ['--symlink', os.readlink(name), name]
        elif os.path.isdir(name):
            jail += ['--ro-bind', name, name]
    for name in ETC:
        jail += ['--ro-bind-try', f'/etc/{name}', f'/etc/{name}']
    jail += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--tmpfs', '/home', '--dir', '/home/agent']
    for path in config.read_only:
        jail += ['--ro-bind', str(path), str(path)]

    executable = program_path(program)
    visible = [Path('/usr'), *config.read_only]
    inside = str(executable)
    if not any(root in executable.parents for root in visible):
        inside = f'/opt/agent/{executable.name}'
        jail += ['--ro-bind', str(executable), inside]
    jail += ['--bind', str(account_home), ACCOUNT]
    if work:
        jail += ['--ro-bind', str(work), WORK, '--chdir', WORK]
    for inside_path, path in (files or {}).items():
        jail += ['--ro-bind', str(path), inside_path]
    return [*jail, '--', inside, *args]


def ask(config, program, args, account_home, env):
    """Run a short command that needs no project and return its result."""
    line = command(config, program, args, account_home=account_home)
    try:
        return subprocess.run(line, env=env, capture_output=True, text=True, errors='replace',
                              timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise JailError(str(error)) from None


def check(config):
    """Prove that a jail opens and hides the home folder on this machine."""
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    script = 'test ! -e "$1" && test ! -S /var/run/docker.sock && test ! -S /run/docker.sock && echo ok'
    line = command(config, 'sh', ['-c', script, 'sh', str(config.path)], account_home=config.state_dir)
    try:
        result = subprocess.run(line, env=environment(), capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise JailError(str(error)) from None
    if result.stdout.strip() != 'ok':
        raise JailError(result.stderr.strip()[-300:] or 'The sandbox does not hide private files.')

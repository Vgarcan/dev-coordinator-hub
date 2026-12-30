"""Drive the official Codex program through its documented non-interactive mode.

Codex reads files by running commands, so its own sandbox matters here. The
allow-list below lets those commands see the project copy and the system tools.
The account's session, writing and the network stay out of their reach.
"""
import json
import os
import re
import subprocess

from . import jail
from .agent import AgentError, failure, plain

SCHEMA = '/tmp/schema.json'
SIGN_IN_FROM_OFFICE = True
PERMISSIONS = (
    'permissions.lector.filesystem={":minimal"="read","' + jail.WORK + '"="read",'
    '"/opt/agent"="read","' + jail.ACCOUNT + '/tmp"="read"}',
    'permissions.lector.network.enabled=false',
    'default_permissions="lector"',
    'approval_policy="never"',
)
ANSI = re.compile(r'\x1b\[[0-9;]*m')
LINK = re.compile(r'https://auth\.openai\.com/[A-Za-z0-9/_-]{1,80}')
CODE = re.compile(r'[A-Z0-9]{4}-[A-Z0-9]{4,6}')


def environment():
    return jail.environment(CODEX_HOME=jail.ACCOUNT)


def signed_in(config, account):
    return jail.ask(config, account.program, ['login', 'status'], account.home, environment()).returncode == 0


def login(account):
    """A server rarely has a browser, so the terminal shows a link and a code."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(('OPENAI_', 'CODEX_'))}
    env['CODEX_HOME'] = str(account.home)
    return subprocess.call([str(jail.program_path(account.program)), 'login', '--device-auth'], env=env)


def device_login(config, account):
    """Start the official device sign-in. Its output carries no credential."""
    line = jail.command(config, account.program, ['login', '--device-auth'], account_home=account.home)
    return subprocess.Popen(line, env=environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True, text=True, errors='replace')


def device_code(text):
    """Find the link and the code, or return None while they are not complete."""
    text = ANSI.sub('', text)
    link, code = LINK.search(text), CODE.search(text)
    return (link[0], code[0]) if link and code else None


def models(config, program, folder):
    result = jail.ask(config, program, ['debug', 'models'], folder, environment())
    try:
        rows = json.loads(result.stdout)['models']
        return [row['slug'] for row in rows if row.get('visibility') == 'list']
    except (KeyError, TypeError, ValueError):
        return []


def arguments(account, job):
    args = ['exec', '--json', '--ephemeral', '--skip-git-repo-check', '--ignore-user-config', '--ignore-rules',
            '--web-search', 'disabled', '--no-subagents', '--output-schema', SCHEMA]
    for setting in PERMISSIONS:
        args += ['-c', setting]
    if model := job.model or account.model:
        args += ['--model', model]
    if job.effort:
        args += ['--effort', job.effort]
    return [*args, '-']


def progress(message):
    item = message.get('item')
    if message.get('type') != 'item.started' or not isinstance(item, dict):
        return
    if item.get('type') == 'command_execution':
        yield plain('Ejecuta ' + str(item.get('command', '')))


def final(message):
    if message.get('type') == 'turn.failed':
        return message
    item = message.get('item')
    if (message.get('type') == 'item.completed' and isinstance(item, dict)
            and item.get('type') == 'agent_message'):
        return message
    return None


def outcome(message):
    if message['type'] == 'turn.failed':
        raise failure(plain((message.get('error') or {}).get('message') or ''))
    try:
        result = json.loads(message['item'].get('text') or '')
    except ValueError:
        result = None
    if not isinstance(result, dict):
        raise AgentError('output', 'La respuesta no es un objeto JSON')
    return result

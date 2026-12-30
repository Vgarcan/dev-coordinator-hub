"""Drive the official Claude Code program through its documented print mode."""
import json
import os
import subprocess

from . import jail
from .agent import SCHEMAS, AgentError, failure, plain

SCHEMA = '/tmp/schema.json'
# Aliases the program resolves to its latest model of each family.
MODELS = ('opus', 'sonnet', 'haiku', 'fable')
SIGN_IN_FROM_OFFICE = False  # Its terms do not let other applications relay the sign-in.


def environment():
    return jail.environment(CLAUDE_CONFIG_DIR=jail.ACCOUNT, DISABLE_AUTOUPDATER='1',
                            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')


def signed_in(config, account):
    """Ask the program itself. It answers without spending usage."""
    result = jail.ask(config, account.program, ['auth', 'status', '--json'], account.home, environment())
    try:
        return json.loads(result.stdout).get('loggedIn') is True
    except (AttributeError, ValueError):
        return False


def login(account):
    """Hand the terminal to the official sign-in. Nothing here sees the credentials."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('ANTHROPIC_', 'CLAUDE_'))}
    env['CLAUDE_CONFIG_DIR'] = str(account.home)
    return subprocess.call([str(jail.program_path(account.program)), 'auth', 'login'], env=env)


def models(config, program, folder):
    return list(MODELS)


def arguments(account, job):
    args = ['-p', '--output-format', 'stream-json', '--verbose',
            '--restricted', '--tools', 'Read,Glob,Grep', '--strict-mcp-config',
            '--disable-slash-commands', '--permission-prompts', 'none',
            '--no-session-persistence', '--max-turns', '60', '--json-schema', json.dumps(SCHEMAS[job.kind])]
    if model := job.model or account.model:
        args += ['--model', model]
    if job.effort:
        args += ['--effort', job.effort]
    return args


def progress(message):
    """Turn a stream message into short lines for the owner."""
    if message.get('type') != 'assistant':
        return
    content = (message.get('message') or {}).get('content')
    for block in content if isinstance(content, list) else ():
        if block.get('type') == 'text' and block.get('text', '').strip():
            yield plain(block['text'])
        elif block.get('type') == 'tool_use':
            target = block.get('input') or {}
            if block.get('name') == 'Read':
                yield plain('Reads ' + str(target.get('file_path', '')).removeprefix(jail.WORK + '/'))
            elif block.get('name') in ('Glob', 'Grep'):
                yield plain('Searches ' + str(target.get('pattern', '')))


def final(message):
    return message if message.get('type') == 'result' else None


def outcome(message):
    if message.get('is_error') or message.get('subtype') != 'success':
        raise failure(plain(message.get('result') or message.get('subtype') or ''))
    if not isinstance(message.get('structured_output'), dict):
        raise AgentError('output', 'No structured_output')
    return message['structured_output']

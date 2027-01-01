"""Drive the official Claude Code program through its documented print mode."""
from datetime import datetime
import json
import math
import os
import subprocess

from . import jail
from .agent import AgentError, NoUsage, failure, plain, schema

SCHEMA = '/tmp/schema.json'
# Aliases the program resolves to its latest model of each family.
MODELS = ('opus', 'sonnet', 'haiku', 'fable')
WINDOWS = {'session': 'session', 'weekly_all': 'week'}
ATTACHES = False  # It opens the pictures it needs, so the others cost nothing.
CLOSES = False  # Its commands see what it sees, so this host closes them in. See jail.CLOSED.
SIGN_IN_FROM_OFFICE = False  # Its terms do not let other applications relay the sign-in.


OWN = {'Bash', 'Edit', 'Glob', 'Grep', 'Read', 'StructuredOutput', 'Write'}


def environment():
    return jail.environment(CLAUDE_CONFIG_DIR=jail.ACCOUNT, DISABLE_AUTOUPDATER='1',
                            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')


def working(tools):
    """For an agent that works. Git is switched off for the program itself: the copy it stands in was written by a model."""
    return {'SHELL': '/usr/bin/bash', 'GIT_DIR': '/dev/null', 'CLAUDE_CODE_DISABLE_BACKGROUND_TASKS': '1'}


def signed_in(config, account):
    """Ask the program itself. It answers without spending usage."""
    result = jail.ask(config, account.program, ['auth', 'status', '--json'], account.home, environment())
    try:
        return json.loads(result.stdout).get('loggedIn') is True
    except (AttributeError, ValueError):
        return False


def usage(config, account):
    """Ask the program how much of the plan is used. It answers by itself, without calling a model."""
    env = environment()
    # This switch also blocks the question, so turn off only what it does not need.
    del env['CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC']
    env.update(DISABLE_TELEMETRY='1', DISABLE_ERROR_REPORTING='1')
    result = jail.ask(config, account.program, [
        '-p', '/usage', '--output-format', 'stream-json', '--verbose', '--restricted', '--tools', '',
        '--strict-mcp-config', '--permission-prompts', 'none', '--no-session-persistence', '--max-turns', '1'],
        account.home, env)
    found = None
    for line in result.stdout.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        if message.get('type') == 'result' and message.get('num_turns'):
            raise NoUsage  # A version that sends the words to a model would spend what it measures.
        if message.get('usage_report'):
            found = windows(message['usage_report'])
    return found


def windows(report):
    """Keep the five hours and the week. None means the program did not say."""
    limits = report.get('rate_limits') if isinstance(report, dict) else None
    rows = limits.get('limits') if isinstance(limits, dict) else None
    found = []
    for row in rows if isinstance(rows, list) else ():
        kind, used = (WINDOWS.get(row.get('kind')), row.get('percent')) if isinstance(row, dict) else (None, None)
        if not kind or type(used) not in (int, float) or not 0 <= used < 1000:
            continue
        try:
            resets = int(datetime.fromisoformat(row['resets_at']).timestamp())
        except (KeyError, TypeError, ValueError):
            resets = None
        found.append({'kind': kind, 'used': min(100, math.ceil(used)), 'resets': resets})
    return found or None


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
            # Restricted mode keeps its file tools inside the copy and ignores the settings that the copy may bring.
            '--restricted', '--tools', '' if job.kind == 'manage' else 'Read,Glob,Grep,Edit,Write,Bash' if job.works else 'Read,Glob,Grep', '--strict-mcp-config',
            '--disable-slash-commands', '--permission-prompts', 'none',
            '--no-session-persistence', '--max-turns', '120' if job.works else '60', '--json-schema', json.dumps(schema(job))]
    if job.works:
        args += ['--permission-mode', 'acceptEdits', '--allowedTools', 'Bash']
    if folders := [*([jail.PICTURES] if job.pictures and job.kind != 'manage' else []), *([jail.SHOWN] if job.works else [])]:
        args += ['--add-dir', *folders]
    if model := job.model or account.model:
        args += ['--model', model]
    if job.effort:
        args += ['--effort', job.effort]
    return args


def progress(message):
    """Turn a stream message into short lines for the owner."""
    if message.get('type') == 'system' and message.get('subtype') == 'init':
        # It says what it was given. The connections of the owner's account live outside the sandbox, so no agent may have one.
        listed = [message.get(name) if isinstance(message.get(name), list) else [] for name in ('tools', 'mcp_servers')]
        if extra := [name for name in listed[0] if name not in OWN] + [row.get('name') if isinstance(row, dict) else row for row in listed[1]]:
            raise AgentError('agent', f'It was stopped because it had tools that agents may not have: {plain(", ".join(map(str, extra)))}')
    if message.get('type') != 'assistant':
        return
    content = (message.get('message') or {}).get('content')
    for block in content if isinstance(content, list) else ():
        if block.get('type') == 'text' and block.get('text', '').strip():
            yield plain(block['text'])
        elif block.get('type') == 'tool_use':
            target = block.get('input') or {}
            if block.get('name') == 'Read':
                name = str(target.get('file_path', ''))
                yield plain('Looks at a picture' if name.startswith(jail.PICTURES + '/') else 'Reads ' + name.removeprefix(jail.WORK + '/'))
            elif block.get('name') in ('Edit', 'Write'):
                yield plain('Changes ' + str(target.get('file_path', '')).removeprefix(jail.WORK + '/'))
            elif block.get('name') == 'Bash':
                yield plain('Runs ' + str(target.get('command', '')))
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


def tokens(message):
    """What the run used, added up over the models that took part. The main one gives its name."""
    models = message.get('modelUsage') if message.get('type') == 'result' else None
    rows = {name: row for name, row in models.items() if isinstance(row, dict)} if isinstance(models, dict) else {}
    if not rows:
        return None

    def total(*names):
        return sum(row[name] for row in rows.values() for name in names if type(row.get(name)) is int)
    return {'input': total('inputTokens', 'cacheCreationInputTokens'), 'cached': total('cacheReadInputTokens'),
            'output': total('outputTokens'),
            'model': plain(max(rows, key=lambda name: rows[name].get('outputTokens') or 0), 80), **cost(rows.values())}


def live(message):
    """What one answer of the model has used, while it works. What it read is exact. What it wrote is only said at the end, so its length is used."""
    body = message.get('message') if message.get('type') == 'assistant' else None
    row = body.get('usage') if isinstance(body, dict) else None
    if not isinstance(row, dict):
        return None
    new, written, cached = (row.get(name) if type(row.get(name)) is int else 0 for name in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
    return {'id': str(body.get('id')), 'input': new + written, 'cached': cached, 'output': len(json.dumps(body.get('content'))) // 4, 'model': plain(body.get('model') or '', 80)}


def cost(rows):
    """What the program says it would cost at public prices, in millionths of a dollar. Nothing if it does not know them all."""
    said = [row.get('costUSD') for row in rows if row.get('costBasis') != 'unknown']
    if len(said) != len(rows) or any(type(value) not in (int, float) or not 0 <= value < 10**5 for value in said):
        return {}
    return {'cost': round(sum(said) * 1_000_000)}

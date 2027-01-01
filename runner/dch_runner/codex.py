"""Drive the official Codex program through its documented non-interactive mode.

Codex reads files by running commands, so its own sandbox matters here. The
allow-list below lets those commands see the project copy and the system tools.
The account's session, writing and the network stay out of their reach.
"""
import json
import math
import os
import re
import subprocess
import threading

from . import jail
from .agent import AgentError, failure, plain, stop
from .config import toml_text

SCHEMA = '/tmp/schema.json'
ATTACHES = True  # It sees the pictures from the start, so only the new ones go.
SIGN_IN_FROM_OFFICE = True
CLOSES = True  # Its own sandbox keeps commands away from the network and from the session, as said below.


# What its program turns on by itself and no agent may have: the apps connected to the owner's ChatGPT account, which live
# outside the sandbox, and what opens programs or spends on something else.
OFF = ('apps', 'plugins', 'remote_plugin', 'browser_use', 'browser_use_external', 'computer_use', 'in_app_browser', 'image_generation',
       'goals', 'hooks', 'memories', 'multi_agent', 'skill_mcp_dependency_install', 'tool_suggest')
# Everything else it says it does is a tool from outside, and the agent is stopped. See progress().
CELLS = {'exec', 'wait'}  # How the newer models group their commands. Each command is also told apart.
OWN = {'agent_message', 'command_execution', 'error', 'file_change', 'reasoning', 'todo_list'}


def permissions(works):
    """What its commands may reach. An agent that works may also write in its copy."""
    filesystem = {':minimal': 'read', jail.WORK: 'write' if works else 'read', '/opt/agent': 'read', jail.ACCOUNT + '/tmp': 'read', **({'/tmp': 'write'} if works else {})}
    return ('permissions.office.filesystem={' + ','.join(f'"{path}"="{value}"' for path, value in filesystem.items()) + '}',
            'permissions.office.network.enabled=false', 'default_permissions="office"', 'approval_policy="never"')


# The minutes of each counter, as the program names them.
WINDOWS = {300: 'session', 10_080: 'week'}
USAGE_SECONDS = 30
USAGE = ({'id': 0, 'method': 'initialize', 'params': {'clientInfo': {'name': 'dch-runner', 'version': '1'}}},
         {'method': 'initialized'}, {'id': 1, 'method': 'account/rateLimits/read'})
ANSI = re.compile(r'\x1b\[[0-9;]*m')
LINK = re.compile(r'https://auth\.openai\.com/[A-Za-z0-9/_-]{1,80}')
CODE = re.compile(r'[A-Z0-9]{4}-[A-Z0-9]{4,6}')


def environment():
    return jail.environment(CODEX_HOME=jail.ACCOUNT)


def working(tools):
    """For an agent that works: its commands find what is installed for the project."""
    return jail.inside(tools)


def signed_in(config, account):
    return jail.ask(config, account.program, ['login', 'status'], account.home, environment()).returncode == 0


def usage(config, account):
    """Ask the program's own server how much of the plan is used. No model takes part."""
    line = jail.command(config, account.program, ['app-server'], account_home=account.home)
    try:
        process = subprocess.Popen(line, env=environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True, text=True, errors='replace')
    except OSError as error:
        raise jail.JailError(str(error)) from None
    timer = threading.Timer(USAGE_SECONDS, stop, [process])
    timer.start()
    try:
        # It stops when its input closes, so keep it open until the answer arrives.
        process.stdin.write(''.join(json.dumps(row) + '\n' for row in USAGE))
        process.stdin.flush()
        for text in process.stdout:
            try:
                message = json.loads(text)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get('id') == USAGE[-1]['id']:
                return windows(message.get('result'))
    except OSError:
        pass
    finally:
        timer.cancel()
        stop(process)
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
    return None


def windows(result):
    """Keep the five hours and the week. None means the program did not say."""
    limits = result.get('rateLimits') if isinstance(result, dict) else None
    found = []
    for name in ('primary', 'secondary') if isinstance(limits, dict) else ():
        row = limits.get(name)
        kind, used = (WINDOWS.get(row.get('windowDurationMins')), row.get('usedPercent')) if isinstance(row, dict) else (None, None)
        if not kind or type(used) not in (int, float) or not 0 <= used < 1000:
            continue
        resets = row.get('resetsAt')
        found.append({'kind': kind, 'used': min(100, math.ceil(used)),
                      'resets': resets if type(resets) is int and 0 < resets < 1 << 40 else None})
    return found or None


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
    given = job.work.get('given') if job.works else None  # For its commands and not for the program, which could take one for a setting of its own.
    told = ['shell_environment_policy.set={' + ','.join(f'{name}={toml_text(value)}' for name, value in given.items()) + '}'] if given else []
    for setting in (*permissions(job.works), *(f'features.{name}=false' for name in OFF), 'mcp_servers={}', *told):
        args += ['-c', setting]
    if job.kind != 'manage':
        args += [f'--image={jail.PICTURES}/{number}.jpg' for number, (_, new) in enumerate(job.pictures, 1) if new]
    if model := job.model or account.model:
        args += ['--model', model]
    if job.effort:
        args += ['--effort', job.effort]
    return [*args, '-']


def progress(message):
    item = message.get('item')
    if isinstance(item, dict) and item.get('type') not in OWN and not (item.get('type') == 'tool_call' and item.get('tool') in CELLS):
        raise AgentError('agent', f'It was stopped because it used a tool that agents may not have: {plain(str(item.get("type")))} {plain(str(item.get("tool") or ""))}'.strip())
    if message.get('type') != 'item.started' or not isinstance(item, dict):
        return
    if item.get('type') == 'command_execution':
        yield plain('Runs ' + str(item.get('command', '')))
    elif item.get('type') == 'file_change':
        for row in item.get('changes') if isinstance(item.get('changes'), list) else ():
            if isinstance(row, dict):
                yield plain('Changes ' + str(row.get('path', '')).removeprefix(jail.WORK + '/'))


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
        raise AgentError('output', 'The answer is not a JSON object')
    return result


def live(message):
    return None  # It only says what it used at the end. The maximum of its account is still looked at while it works.


def tokens(message):
    """What the turn used. Its input count includes what came from the cache."""
    row = message.get('usage') if message.get('type') == 'turn.completed' else None
    if not isinstance(row, dict):
        return None
    read, cached, written = (row.get(name) if type(row.get(name)) is int else 0
                             for name in ('input_tokens', 'cached_input_tokens', 'output_tokens'))
    return {'input': max(0, read - cached), 'cached': cached, 'output': written, 'model': ''}

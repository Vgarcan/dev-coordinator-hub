#!/usr/bin/env python3
"""Stands in for the official Claude program when an agent works. It does what the next line of the file "plan" in its account says.

Each line is an object: files to write or delete, commands to run as the real one does, and what to answer. Commands go through
a shell, so they show what an agent could reach. Nothing here thinks or spends anything.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

ACCOUNT = Path(os.environ['CLAUDE_CONFIG_DIR'])


def say(message):
    print(json.dumps(message), flush=True)


def tool(name, **given):
    say({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': given}]}})


if '--version' in sys.argv:
    print('2.0.0 (Claude Code)')
elif sys.argv[1] == 'auth':
    print('{"loggedIn": true}')
elif sys.argv[2] == '/usage':
    say({'type': 'result', 'subtype': 'success', 'num_turns': 0})
else:
    prompt, left = sys.stdin.read(), (ACCOUNT / 'plan').read_text().splitlines()
    (ACCOUNT / 'plan').write_text('\n'.join(left[1:]))
    (ACCOUNT / 'prompts').open('a').write(json.dumps({'prompt': prompt, 'options': sys.argv[1:]}) + '\n')
    step, said = json.loads(left[0]), []
    for name, text in step.get('write', {}).items():
        tool('Edit', file_path='/work/' + name)
        path = Path('/work', name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    for name in step.get('delete', []):
        Path('/work', name).unlink()
    for command in step.get('run', []):
        tool('Bash', command=command)
        done = subprocess.run(['/usr/bin/bash', '-c', command], capture_output=True, text=True, cwd='/work')
        said.append((done.stdout + done.stderr).strip())
    for number, used in enumerate(step.get('uses', [])):
        say({'type': 'assistant', 'message': {'id': f'answer-{number}', 'model': 'claude-main', 'content': [], 'usage': {'input_tokens': used, 'cache_read_input_tokens': 5}}})
    if step.get('fails'):
        say({'type': 'result', 'subtype': 'success', 'is_error': True, 'result': step['fails']})
        sys.exit(1)
    shape = json.loads(Path('/tmp/schema.json').read_text())['properties']
    answer = {'answer': step.get('answer', 'Done.') + ''.join('\n' + text for text in said), 'learned': step.get('learned', []), 'title': step.get('title', ''),
              'action': step.get('action', 'answer'), 'department': step.get('department', ''), 'hires': [], 'question': '', 'options': [], 'suggestion': ''}
    say({'type': 'result', 'subtype': 'success', 'is_error': False, 'modelUsage': {'claude-main': {'inputTokens': 1000, 'outputTokens': 200}},
         'structured_output': {name: answer[name] for name in shape}})

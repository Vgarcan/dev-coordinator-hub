"""Create separate, ignored server and worker environment files without printing secrets."""
import hashlib
import json
import os
from pathlib import Path
import secrets

from local_llm.lab_contract import PROJECT


def provision(directory):
    server = directory / '.lab-server.env'
    worker = directory / '.lab-worker.env'
    if server.exists() or worker.exists():
        raise FileExistsError('Lab environment file exists; rotate manually, never overwrite.')
    token = secrets.token_urlsafe(32)
    grants = [{'actor': 'ollama-lab', 'sha256': hashlib.sha256(token.encode()).hexdigest(),
               'projects': [PROJECT], 'scopes': ['jobs:read', 'jobs:write']}]
    created = []
    try:
        for path, content in (
            (server, "DCH_LAB_ENABLED=1\nDCH_AGENT_GRANTS='" + json.dumps(grants) + "'\n"),
            (worker, "DCH_LAB_URL=http://127.0.0.1:8000\nDCH_LAB_TOKEN=" + token + "\n"),
        ):
            # Exclusive create with owner-only permissions; no credential in stdout.
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
                created.append(path)
                stream.write(content)
    except OSError:
        for path in created:
            path.unlink()
        raise
    return server, worker


if __name__ == '__main__':
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        raise SystemExit('Run as an unprivileged lab user.')
    try:
        provision(Path(__file__).resolve().parent.parent)
    except OSError:
        raise SystemExit('Cannot create lab files; check existing files and permissions.')
    print('Created backend/.lab-server.env and backend/.lab-worker.env (owner-only).')

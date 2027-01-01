"""Copies of Office's own database: goals, questions, notebooks, teams and history. The code of the projects is in Git."""
from datetime import timedelta
import os
from pathlib import Path
import re
import sqlite3
import subprocess

from django.conf import settings
from django.db import connection
from django.utils import timezone

NAME = re.compile(r'office-\d{8}-\d{6}\.(dump|sqlite3)')
KEEP = 14
LATE = timedelta(days=2)


class CopyError(Exception):
    pass


def saved():
    """The copies in the folder, newest first. Other files there are never touched."""
    try:
        return sorted((item for item in Path(settings.BACKUP_DIR).iterdir() if NAME.fullmatch(item.name)), key=lambda item: item.name, reverse=True)
    except OSError:
        return []


def latest():
    """When the last good copy was made, or nothing."""
    found = saved()
    try:
        return timezone.datetime.fromtimestamp(found[0].stat().st_mtime, timezone.get_default_timezone()) if found else None
    except OSError:
        return None


def late(moment):
    return bool(moment and timezone.now() - moment > LATE)


def _run(line, **extra):
    try:
        result = subprocess.run(line, env={**os.environ, **extra}, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CopyError(str(error)) from None
    if result.returncode:
        raise CopyError(result.stderr.strip()[-300:] or f'{line[0]} failed')
    return result.stdout


PRIVATE = ('runners_reading', 'runners_trial')  # What was read of the projects, or said with real keys.


def _postgres(path):
    data = connection.settings_dict
    line = ['pg_dump', '--format=custom', '--file', str(path), *(f'--exclude-table-data=public.{table}' for table in PRIVATE)]
    # The password travels in the environment, so it does not appear in the list of processes.
    _run(line, PGDATABASE=str(data['NAME']), PGUSER=data['USER'], PGPASSWORD=data['PASSWORD'], PGHOST=data['HOST'], PGPORT=str(data['PORT']))
    if 'TABLE DATA public runners_project ' not in _run(['pg_restore', '--list', str(path)]):
        raise CopyError('The copy does not hold the projects.')


def _sqlite(path):
    connection.ensure_connection()
    copy = sqlite3.connect(path)
    try:
        connection.connection.backup(copy)
        for table in PRIVATE:
            copy.execute(f'DELETE FROM {table}')
        copy.commit()
        copy.execute('VACUUM')  # Deleted rows stay in the file until then.
        if copy.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise CopyError('The copy is damaged.')
    finally:
        copy.close()


def make(keep=KEEP):
    """Write a copy, check that it can be read and only then remove the oldest ones."""
    folder = Path(settings.BACKUP_DIR)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    postgres = connection.vendor == 'postgresql'
    path = folder / f'office-{timezone.now():%Y%m%d-%H%M%S}.{"dump" if postgres else "sqlite3"}'
    draft = path.with_name(path.name + '.part')
    draft.unlink(missing_ok=True)
    os.close(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        (_postgres if postgres else _sqlite)(draft)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    for old in saved()[keep:]:
        old.unlink()
    return path

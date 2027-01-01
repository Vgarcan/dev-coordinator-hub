from pathlib import Path
import os
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from runners import copies

SERVICE = '''[Unit]
Description=Copy of the Dev Office database

[Service]
Type=oneshot
ExecStart="{python}" "{manage}" backup
'''
TIMER = '''[Unit]
Description=Daily copy of the Dev Office database

[Timer]
OnCalendar=*-*-* 04:30
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
'''


class Command(BaseCommand):
    help = 'Copy the database, check the copy and keep the newest ones. With --daily, do it every day.'

    def add_arguments(self, parser):
        parser.add_argument('--keep', type=int, default=copies.KEEP, help='how many copies to keep')
        parser.add_argument('--daily', action='store_true', help='create a systemd timer of this user')

    def handle(self, keep, daily, **options):
        if keep < 1:
            raise CommandError('Keep at least one copy.')
        try:
            path = copies.make(keep)
        except copies.CopyError as error:
            raise CommandError(f'No copy was made: {error}') from None
        self.stdout.write(f'Copy ready: {path} ({path.stat().st_size // 1024} KB)')
        if daily:
            self.install()

    def install(self):
        folder = Path(os.environ.get('XDG_CONFIG_HOME') or '~/.config').expanduser() / 'systemd/user'
        folder.mkdir(parents=True, exist_ok=True)
        clean = {'python': sys.executable.replace('%', '%%'), 'manage': str(settings.BASE_DIR / 'manage.py').replace('%', '%%')}
        (folder / 'dch-backup.service').write_text(SERVICE.format(**clean), encoding='utf-8')
        (folder / 'dch-backup.timer').write_text(TIMER, encoding='utf-8')
        for line in (['systemctl', '--user', 'daemon-reload'], ['systemctl', '--user', 'enable', '--now', 'dch-backup.timer']):
            result = subprocess.run(line, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise CommandError(f'The daily copy could not be scheduled: {result.stderr.strip()[-200:]}')
        self.stdout.write('It will be repeated every day at 04:30.')

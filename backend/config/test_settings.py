"""Check in clean processes how one public address configures an installation."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import TestCase

BACKEND = Path(__file__).resolve().parent.parent
SCRIPT = '''
import json, dotenv
dotenv.load_dotenv = lambda *a, **k: False
from config import settings as s
print(json.dumps([s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, s.TURNSTILE_HOSTNAMES, s.MFA_TOTP_ISSUER,
                  s.TIME_ZONE, str(s.DATABASES["default"]["NAME"])]))
'''


def settings(**values):
    result = subprocess.run([sys.executable, '-c', SCRIPT], cwd=BACKEND, capture_output=True, text=True, check=True,
                            env={'PATH': os.environ['PATH'], 'DJANGO_SECRET_KEY': 'x', **values})
    return json.loads(result.stdout)


class InstallationTests(TestCase):
    def test_public_address_is_enough(self):
        self.assertEqual(
            settings(DCH_PUBLIC_URL='https://lab.example.com/', DCH_SITE_NAME='Lab', DCH_TIME_ZONE='Europe/Madrid',
                     DCH_DATA_DIR='/srv/dch'),
            [['lab.example.com'], ['https://lab.example.com'], ['lab.example.com'], 'Lab', 'Europe/Madrid',
             '/srv/dch/db.sqlite3'])

    def test_existing_variables_still_win(self):
        found = settings(DCH_PUBLIC_URL='https://lab.example.com', DJANGO_ALLOWED_HOSTS='a.example, b.example',
                         DJANGO_CSRF_TRUSTED_ORIGINS='https://a.example', TURNSTILE_HOSTNAMES='a.example')
        self.assertEqual(found[:3], [['a.example', 'b.example'], ['https://a.example'], ['a.example']])

    def test_postgres_is_optional(self):
        found = settings(POSTGRES_DB='office', DCH_DATA_DIR='/srv/dch')
        self.assertEqual(found[5], 'office')

    def test_nothing_is_open_by_default(self):
        found = settings()
        self.assertEqual(found[:3], [[], [], []])
        self.assertEqual(found[5], str(BACKEND / 'db.sqlite3'))

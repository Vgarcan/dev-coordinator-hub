import json
import secrets
import time
from unittest.mock import patch

from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret, hotp_value
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings

PASSWORD = secrets.token_urlsafe(16)


@override_settings(MFA_ENCRYPTION_KEY=Fernet.generate_key().decode(),
                   TURNSTILE_SITE_KEY='sample', TURNSTILE_SECRET_KEY='sample')
class AccessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('owner', password=PASSWORD)
        self.credentials = {'login': 'owner', 'password': PASSWORD,
                            'cf-turnstile-response': 'sample'}

    def test_closed(self):
        for path in ['/', '/admin/', '/admin/login/', '/repositories/', '/agents/']:
            self.assertEqual(self.client.get(path, secure=True).url, '/accounts/login/')
        self.assertEqual(self.client.get('/accounts/signup/', secure=True).status_code, 404)
        # A notice opens one request, so signing in goes back to it.
        self.assertEqual(self.client.get('/runners/settings/?a=1', secure=True).url, '/accounts/login/?next=%2Frunners%2Fsettings%2F%3Fa%3D1')
        self.assertEqual(self.client.post('/runners/settings/confirm/', secure=True).url, '/accounts/login/')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/', secure=True).status_code, 403)

    def test_pages_only_run_what_they_bring(self):
        for path, turnstile in (('/accounts/login/', True), ('/', False)):
            page = self.client.get(path, secure=True)
            policy = dict(part.strip().split(' ', 1) for part in page['Content-Security-Policy'].split(';'))
            nonce = policy['script-src'].split("'nonce-")[1].split("'")[0]
            self.assertEqual((policy['default-src'], policy['base-uri'], policy['frame-ancestors'], 'unsafe' in policy['script-src']), ("'none'", "'none'", "'none'", False))
            self.assertEqual('challenges.cloudflare.com' in policy['script-src'], turnstile)
            self.assertGreater(len(nonce), 20)
            self.assertNotEqual(nonce, self.client.get(path, secure=True)['Content-Security-Policy'].split("'nonce-")[1].split("'")[0])
            if turnstile:
                self.assertEqual((page.content.decode().count(f'nonce="{nonce}"'), page.content.decode().count('<script>')), (3, 0))

    @patch('config.access.verify_turnstile')
    def test_login(self, verify):
        def login():
            return self.client.post('/accounts/login/', self.credentials, secure=True)

        verify.return_value = False
        self.assertEqual(login().status_code, 200)
        verify.return_value = True
        self.assertEqual(login().status_code, 200)
        secret = generate_totp_secret()
        auth = TOTP.activate(self.user, secret)
        self.assertNotEqual(auth.instance.data['secret'], secret)
        self.assertEqual(login().url, '/accounts/code/')
        self.assertEqual(self.client.get('/accounts/code/', secure=True).status_code, 200)
        self.assertEqual(self.client.get('/', secure=True).status_code, 302)
        code = str(hotp_value(secret, int(time.time()) // 30)).zfill(6)
        self.assertEqual(self.client.post('/accounts/code/', {'code': code}, secure=True).url, '/')
        self.assertEqual(self.client.get('/', secure=True).status_code, 200)
        self.assertEqual(self.client.get('/admin/', secure=True).status_code, 200)

    @patch('config.access.verify_turnstile', return_value=True)
    def test_signing_in_returns_to_the_page_asked_for(self, verify):
        secret = generate_totp_secret()
        TOTP.activate(self.user, secret)
        for asked, expected in (('/runners/settings/', '/runners/settings/'), ('https://example.com/', '/')):
            self.client.logout()
            cache.clear()
            page = self.client.post('/accounts/login/?next=' + asked, self.credentials, secure=True)
            self.assertEqual(page.status_code, 302)
            code = str(hotp_value(secret, int(time.time()) // 30)).zfill(6)
            self.assertEqual(self.client.post(page.url, {'code': code}, secure=True).url, expected)

    @patch('config.access.urlopen')
    def test_cloudflare_binding(self, post):
        from config.access import verify_turnstile
        response = post.return_value.__enter__.return_value
        with self.settings(TURNSTILE_HOSTNAMES=['office.example.com']):
            for host, action, success, expected in [
                ('unexpected.example', 'login', True, False),
                ('office.example.com', 'other', True, False),
                ('office.example.com', 'login', False, False),
                ('office.example.com', 'login', True, True),
            ]:
                response.read.return_value = json.dumps({
                    'hostname': host, 'action': action, 'success': success,
                }).encode()
                self.assertEqual(verify_turnstile('token'), expected)
            post.side_effect = TimeoutError()
            self.assertFalse(verify_turnstile('token'))

    @override_settings(TURNSTILE_SECRET_KEY='')
    def test_missing_keys(self):
        page = self.client.get('/accounts/login/', secure=True)
        self.assertNotContains(page, 'type="password"')
        self.assertIn('no-store', page['Cache-Control'])
        self.assertEqual(self.client.post('/accounts/login/', self.credentials, secure=True).status_code, 200)

    def test_transport_and_screens(self):
        self.assertEqual(self.client.get('/').status_code, 301)
        self.assertEqual(self.client.get('/runners/goals/', secure=True).status_code, 302)
        self.assertEqual(self.client.get('/accounts/login/', secure=True, HTTP_HOST='other.example').status_code, 400)

    @patch('dashboard.management.commands.enroll_totp.sys')
    @patch('dashboard.management.commands.enroll_totp.getpass')
    def test_terminal_enrollment(self, prompt, terminal):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError

        def answer(message):
            if 'password' in message.lower():
                return PASSWORD
            secret = output.getvalue().splitlines()[-1]
            return str(hotp_value(secret, int(time.time()) // 30)).zfill(6)

        output = StringIO()
        prompt.side_effect = answer
        call_command('enroll_totp', 'owner', stdout=output)
        self.assertEqual(self.user.authenticator_set.count(), 1)
        with self.assertRaises(CommandError):
            call_command('enroll_totp', 'owner', stdout=output)

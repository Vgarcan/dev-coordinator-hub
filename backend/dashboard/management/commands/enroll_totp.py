from getpass import getpass
import sys

from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret, validate_totp_code
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.contrib.sessions.models import Session
from django.db import transaction


class Command(BaseCommand):
    help = 'Enroll an administrator in a private terminal. Replacing a device ends all sessions.'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--replace', action='store_true')

    def handle(self, username, replace, **options):
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise CommandError('Use a private interactive terminal.')
        user = User.objects.filter(username=username, is_active=True,
                                   is_staff=True, is_superuser=True).first()
        if not user or not user.check_password(getpass('Admin password: ')):
            raise CommandError('Access denied.')
        if user.authenticator_set.exists() and not replace:
            raise CommandError('Already enrolled. Use --replace for device recovery.')
        secret = generate_totp_secret()
        self.stdout.write('Enter this setup key in your authenticator (TOTP, 30 s, 6 digits):')
        self.stdout.write(secret)
        if not validate_totp_code(secret, getpass('Current six-digit code: ').strip()):
            raise CommandError('Invalid code. Nothing changed.')
        with transaction.atomic():
            if replace:
                user.authenticator_set.all().delete()
                Session.objects.all().delete()
            TOTP.activate(user, secret)
        self.stdout.write('Enrolled. Wait for the next code before signing in.')

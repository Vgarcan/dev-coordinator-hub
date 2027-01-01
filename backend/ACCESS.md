# Private access to Django

Run the commands from the root of the repository as the service user. Keep the code, SQLite, Git and
the virtual environment outside the paths served by the file server. The public demo is built on
GitHub and never lives in the checkout.

## Configuration

In a new installation create `backend/.env` with permissions 600 from `.env.example`. Keep the
existing file when you update. Generate `DJANGO_SECRET_KEY` with `secrets.token_urlsafe(64)` and
`MFA_ENCRYPTION_KEY` with `cryptography.fernet.Fernet.generate_key().decode()`. Keep an encrypted
copy of the MFA key apart from the database. Changing it invalidates the TOTP secrets.

In Cloudflare Turnstile create a widget for the exact domain of the site. Put the public key in
`TURNSTILE_SITE_KEY` and the private one in `TURNSTILE_SECRET_KEY`. Set `TURNSTILE_HOSTNAMES` to the
authorised domains. Restart Django after editing the file. If any key is missing, access stays
closed. The widget needs a valid domain. Use the DNS name on the LAN too, with HTTPS and a valid
certificate.

## Registration and recovery

In a private terminal, without recording, run the following. Replace `myuser` with the name chosen
during registration.

```bash
source .venv/bin/activate
python backend/manage.py migrate
python backend/manage.py createsuperuser
python backend/manage.py enroll_totp myuser
```

Enter the password and copy the setup key into the authenticator as a six-digit, 30-second TOTP.
Confirm the current code in the terminal. To sign in at `/accounts/login/`, complete Turnstile, enter
the username and password and confirm the next code at `/accounts/code/`. Each administrator needs
their own registered device. To replace it use
`python backend/manage.py enroll_totp myuser --replace` from the private terminal. Confirming the new
code closes every session.

## Publishing

Send every path to the Django service over HTTPS. If a proxy terminates TLS, set the secure scheme in
the application server and remove proxy headers supplied by clients. Avoid caching pages and the API
in the proxy and in Cloudflare. Serve only the collectstatic files from a separate public folder. Keep
private folders at 700 and secrets and SQLite at 600. Attempt limits and the reuse check for codes are
stored in the database and shared by every process. Run `migrate` before restarting.

Access requires an active superuser with staff permission, a password and TOTP. This policy also blocks
API clients that only present a token. The only exception is the `/runner/v1/` routes, which require a
runner's token. Among them, `/runner/v1/pair/` receives new servers, which have no token yet, and only
answers during the 15 minutes after **Add server** is pressed. The isolated view tests check each
view's own permissions. The access tests check the whole site with the filter active.

"""Talk to Office over outgoing HTTPS. Office never connects to this machine."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__


class OfficeError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _NoRedirects(HTTPRedirectHandler):
    """Following a redirect would send the token somewhere else."""

    def redirect_request(self, *args):
        return None


class Office:
    def __init__(self, url, token):
        self.base = url + '/runner/v1/'
        self.token = token
        self.opener = build_opener(_NoRedirects)

    def post(self, path, body):
        request = Request(self.base + path, data=json.dumps(body).encode(), method='POST', headers={
            'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json',
            'User-Agent': 'dch-runner/' + __version__,
        })
        try:
            with self.opener.open(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            hint = {401: 'the token is not valid or was revoked', 403: 'first open Settings and press "Add server"',
                    409: 'a server with that name already exists. Revoke it in Settings or use another name', 404: 'that address is not an Office with runners'}.get(
                error.code, 'unexpected answer')
            raise OfficeError(f'Office answered {error.code}: {hint}.', error.code) from None
        except (URLError, OSError, ValueError) as error:
            raise OfficeError(f'Could not reach Office: {getattr(error, "reason", error)}.') from None

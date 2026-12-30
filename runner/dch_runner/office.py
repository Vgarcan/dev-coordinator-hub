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
            hint = {401: 'token no válido o revocado', 403: 'abre antes Ajustes y pulsa «Añadir servidor»',
                    409: 'ya hay un servidor con ese nombre. Revócalo en Ajustes o usa otro', 404: 'esa dirección no es un Office con runners'}.get(
                error.code, 'respuesta inesperada')
            raise OfficeError(f'Office respondió {error.code}: {hint}.', error.code) from None
        except (URLError, OSError, ValueError) as error:
            raise OfficeError(f'No se pudo hablar con Office: {getattr(error, "reason", error)}.') from None

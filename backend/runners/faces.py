"""The photo of each agent and the logo of each account. What is kept is a small square made here, never the file sent."""
from hashlib import sha256
from io import BytesIO
import warnings

from PIL import Image, ImageOps

from .models import Logo, Photo

SIDE = 192
MOST_BYTES, MOST_PIXELS = 15_000_000, 60_000_000
FORMATS = ('JPEG', 'PNG', 'WEBP')


class PhotoError(Exception):
    """In the owner's words."""


def opened(upload, side):
    """Open a picture that somebody sent and turn it the right way up. A JPEG is read at a fraction of its size when a small one is enough."""
    if getattr(upload, 'size', 0) > MOST_BYTES:
        raise PhotoError('That picture is too big. Choose one under 15 MB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            picture = Image.open(upload, formats=FORMATS)
            if picture.width * picture.height > MOST_PIXELS:
                raise PhotoError('That picture has too many pixels. Choose a smaller one.')
            picture.draft('RGB', (side, side))
            return ImageOps.exif_transpose(picture).convert('RGBA')
    except PhotoError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise PhotoError('That file is not a picture this site can read. Use a JPEG, PNG or WebP.') from None


def flat(picture):
    """On white, without transparency and without anything else that the file carried."""
    found = Image.new('RGB', picture.size, 'white')
    found.paste(picture, mask=picture.getchannel('A'))
    return found


def square(upload, whole=False):
    """Cut a small square. A logo is kept whole, on white. A photo is cut around the face."""
    picture = opened(upload, SIDE * 2)
    picture = ImageOps.pad(picture, (SIDE, SIDE), color=(255, 255, 255, 0)) if whole else ImageOps.fit(picture, (SIDE, SIDE), centering=(.5, .4))
    out = BytesIO()
    flat(picture).save(out, 'JPEG', quality=84, optimize=True)
    return out.getvalue()


def save(agent, upload):
    data = square(upload)
    Photo.objects.update_or_create(agent=agent, defaults={'image': data, 'mark': sha256(data).hexdigest()[:12]})


def save_logo(account, upload):
    data = square(upload, whole=True)
    Logo.objects.update_or_create(account=account, defaults={'image': data, 'mark': sha256(data).hexdigest()[:12]})


def known():
    """Where each photo is, by project and name. An agent that helps everywhere has no project."""
    rows = Photo.objects.values_list('agent__project_id', 'agent__name', 'agent_id', 'mark')
    return {(project, name): (agent, mark) for project, name, agent, mark in rows}


def find(photos, project, name):
    """Work keeps the name of who did it, so the photo is found by name: first in that project, then among the shared agents."""
    return photos.get((project, name)) or photos.get((None, name))

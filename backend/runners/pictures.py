"""The pictures that the owner sends in a thread, such as a screenshot of an error. What is kept is made here, never the file sent."""
from io import BytesIO

from . import faces
from .models import Picture

MOST = 4  # With one message.
SIDE = 1568  # Providers make larger ones smaller, and a larger one costs more.
SENT = 6  # The newest ones of a thread are within reach of its agents. They only pay for the ones they open.


def clean(upload):
    """Read the picture, turn it the right way up and make it no larger than needed. Its place, date and other data are left behind."""
    picture = faces.opened(upload, SIDE)
    picture.thumbnail((SIDE, SIDE))
    out = BytesIO()
    faces.flat(picture).save(out, 'JPEG', quality=88, subsampling=0, optimize=True)
    return {'data': out.getvalue(), 'width': picture.width, 'height': picture.height}


def read(files):
    """Every picture of a message, or the reason why not."""
    files = [item for item in files if item]
    if len(files) > MOST:
        raise faces.PhotoError(f'Send {MOST} pictures at most with each message.')
    return [clean(item) for item in files]


def save(relay, rows, entry=None):
    for row in rows:  # One by one, so that their order is kept.
        Picture.objects.create(relay=relay, entry=entry, **row)


def take(job, name, data):
    """Keep a picture that an agent took. One with the same name takes its place."""
    if job.pictures.exclude(name=name).count() >= MOST:
        raise faces.PhotoError('It already sent enough pictures.')
    Picture.objects.update_or_create(relay=job.relay, job=job, name=name, defaults=clean(BytesIO(data)))


def within_reach(relay):
    """What its agents can open: the newest ones that the owner sent, oldest first, and whether each one came with the message they are working on."""
    last = relay.opening
    rows = list(relay.pictures.filter(job=None).order_by('-pk').values_list('pk', 'entry')[:SENT])
    return [{'id': key, 'new': not last or bool(entry and entry >= last.pk)} for key, entry in reversed(rows)]

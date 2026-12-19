"""Validated raster evidence for private Django installations."""
from io import BytesIO
from uuid import UUID, uuid4

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, RequestDataTooBig, TooManyFilesSent
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods
from PIL import Image, ImageOps

from .agent_api import _identity
from .catalogue import DATA, STORIES
from .models import AgentMessage, Evidence, EvidenceUsage

MAX_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 12_000_000
MAX_PROJECT_IMAGES = 1000
MAX_PROJECT_BYTES = 128 * 1024 * 1024


def _story(project, story):
    record = STORIES.get(story)
    if not record or record['project'] != project:
        raise Http404
    return record


def _save(request, project, story, actor, reply=None):
    """Re-encode one bounded still image. Discard metadata and the original filename."""
    if request.content_type != 'multipart/form-data':
        return None, 'Expected a multipart image upload.', 415
    try:
        size = int(request.META.get('CONTENT_LENGTH') or 0)
        if not 0 < size <= MAX_BYTES + 16384:
            return None, 'The request exceeds the 4 MiB image limit or has no length.', 413
        files = request.FILES.getlist('image')
        if len(files) != 1 or len(request.FILES) != 1 or files[0].size > MAX_BYTES:
            return None, 'Choose one PNG or JPEG up to 4 MiB.', 400
        caption = request.POST.get('caption', '').strip()
        if not 1 <= len(caption) <= 240 or '\x00' in caption:
            return None, 'Describe what the screenshot shows in 1–240 characters.', 400
        key = UUID(request.POST['evidence_id'])
        with Image.open(files[0], formats=('PNG', 'JPEG')) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, 'n_frames', 1) != 1:
                return None, 'Choose a still image up to 12 megapixels.', 400
            pixels = ImageOps.exif_transpose(source).convert('RGB')
            pixels.info.clear()
            normalized = BytesIO()
            pixels.save(normalized, 'JPEG', quality=90)
    except (KeyError, ValueError, OSError, SyntaxError, Image.DecompressionBombError,
            TooManyFilesSent, RequestDataTooBig):
        return None, 'Invalid image, caption or evidence ID.', 400
    image = normalized.getvalue()
    row = Evidence.objects.filter(pk=key).first()
    created = False
    if row is None:
        with transaction.atomic():
            EvidenceUsage.objects.get_or_create(project=project)
            reserved = EvidenceUsage.objects.filter(
                project=project, count__lt=MAX_PROJECT_IMAGES,
                total_bytes__lte=MAX_PROJECT_BYTES - len(image),
            ).update(count=F('count') + 1, total_bytes=F('total_bytes') + len(image))
            if not reserved:
                return None, 'Project evidence storage quota reached.', 413
            row, created = Evidence.objects.get_or_create(pk=key, defaults={
                'project': project, 'story': story, 'reply': reply, 'actor': actor,
                'caption': caption, 'image': image,
            })
            if not created:
                transaction.set_rollback(True)  # Release a concurrent duplicate's reservation.
    if not created and (row.project, row.story, row.reply_id, row.actor, row.caption, bytes(row.image)) != (
        project, story, getattr(reply, 'pk', None), actor, caption, image
    ):
        return None, 'Evidence ID already used.', 409
    return row, None, 201 if created else 200


@csrf_exempt
@never_cache
@require_http_methods(['GET', 'POST'])
def collection(request, project, story=None, thread=None, reply_id=None):
    """Resolve a reply's story on the server using its task relationship."""
    write = request.method == 'POST'
    actor = _identity(request, project, 'evidence:write' if write else 'evidence:read')
    if not isinstance(actor, str):
        return actor
    reply = None
    if reply_id is not None:
        reply = get_object_or_404(AgentMessage, pk=reply_id, project=project, thread=thread)
        if write and reply.actor != actor:
            return JsonResponse({'error': 'Reply belongs to another actor'}, status=403)
        target = next((t for t in DATA['threads'] if t['id'] == thread and t['project'] == project), None)
        task = next((t for t in DATA['tasks'] if target and t['id'] == target['task'] and t['project'] == project), None)
        if not task:
            raise Http404
        story = task['story']
    _story(project, story)
    if write:
        row, error, status = _save(request, project, story, actor, reply)
        return JsonResponse({'error': error} if error else {'id': row.pk}, status=status)

    rows = Evidence.objects.filter(project=project, story=story)
    if reply:
        rows = rows.filter(reply=reply)
    values = list(rows.order_by('-created').values('id', 'caption', 'actor', 'story', 'reply_id', 'created')[:100])
    for item in values:
        item['url'] = reverse('dashboard:evidence-image', args=[project, item['id']])
    return JsonResponse({'evidence': values})


def _image(project, key):
    row = get_object_or_404(Evidence, project=project, pk=key)
    response = HttpResponse(bytes(row.image), content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@never_cache
@require_GET
def image(request, project, key):
    actor = _identity(request, project, 'evidence:read')
    return _image(project, key) if isinstance(actor, str) else actor


@never_cache
@staff_member_required
@require_GET
def staff_image(request, project, key):
    if not request.user.has_perm('dashboard.view_evidence'):
        raise PermissionDenied
    return _image(project, key)


@never_cache
@staff_member_required
@require_http_methods(['GET', 'POST'])
def staff_gallery(request, project, story):
    record = _story(project, story)
    if not request.user.has_perm('dashboard.view_evidence'):
        raise PermissionDenied
    error, status = None, 200
    if request.method == 'POST':
        if not request.user.has_perm('dashboard.add_evidence'):
            raise PermissionDenied
        _, error, status = _save(request, project, story, 'staff-' + str(request.user.pk))
        if not error:
            return redirect(request.path)
    return render(request, 'dashboard/evidence.html', {
        'story': record, 'error': error, 'key': uuid4(),
        'items': Evidence.objects.filter(project=project, story=story).defer('image').select_related('reply').order_by('-created')[:100],
    }, status=status)

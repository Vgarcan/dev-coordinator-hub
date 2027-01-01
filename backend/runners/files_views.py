"""The files of a project: folders, a search by name and what is inside each one. Nothing here changes them."""
from urllib.parse import unquote, urlencode

from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from . import desk, files, lists, tabs
from .models import Project, Reading
from .templatetags.office import markdown


def document(project, path, text, known):
    """A Markdown file as a page. Its links to other files of the project open them here."""
    def lead(link):
        found = files.target(path, unquote(link))
        return found in known and f'{reverse("runners:files", args=[project.pk])}?{urlencode({"at": found})}'
    return markdown(text, lead)


@staff_member_required
def index(request, pk):
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    at, words = request.GET.get('at', '').strip('/')[:files.NAME], lists.words(request)
    found = {'project': project, 'tabs': tabs.of_project(project, 'files'), 'at': at, 'search': words, 'trail': files.trail(at), 'name': at.rpartition('/')[2]}
    if not (project.usable and project.runner.knows_files):
        return render(request, 'runners/files.html', found)
    listing = files.ask(project)
    rows = listing.data['files'] if listing.data else []
    kinds = {path: kind for path, _, kind in rows}
    one = at in kinds and not words
    item = files.ask(project, at) if one and kinds[at] not in ('kept', 'repo') else None
    if one:
        found['trail'] = found['trail'][:-1]  # Its name is the title below.
    inside = files.search(rows, words) if words else files.folder(rows, at.rpartition('/')[0] if one else at)
    data = item.data if item else {'kind': kinds.get(at, '')} if one else None
    page = at.lower().endswith(('.md', '.markdown')) and data and data['kind'] == 'text'
    return render(request, 'runners/files.html', {
        **found, 'listing': listing, 'left': listing.data['left'] if listing.data else 0, 'one': one, 'item': item, 'data': data,
        'waiting': listing.waiting or bool(item and item.waiting), 'page': lists.page(request, inside, 200 if one else 60),
        'document': document(project, at, data['text'], kinds) if page and not request.GET.get('source') else '', 'written': page,
        'lines': data['text'].removesuffix('\n').split('\n') if data and data.get('text') else [], 'manager': desk.manager_of(project) if one else None})


@staff_member_required
def picture(request, pk):
    """A picture of a project, as it was made again here."""
    found = get_object_or_404(Reading, pk=pk, project__enabled=True)
    if not found.picture:
        raise Http404
    return HttpResponse(bytes(found.picture), content_type='image/jpeg', headers={
        'Cache-Control': 'private, max-age=600', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'"})

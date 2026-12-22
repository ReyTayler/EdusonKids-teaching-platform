from urllib.parse import urlencode

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseNotModified, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils.http import parse_etags
from django.views.decorators.http import require_safe
from rest_framework.exceptions import AuthenticationFailed

from apps.core.authentication import CookieJWTAuthentication
from apps.knowledge.storage import absolute_path

from .models import MethodFile, MethodLesson
from .permissions import READ_ROLES

HTML_CSP = (
    "sandbox allow-scripts allow-modals; default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
)


@require_safe
def material(request, course_slug, lesson_slug, field):
    try:
        auth = CookieJWTAuthentication().authenticate(request)
    except AuthenticationFailed:
        auth = None
    if auth is None:
        response = HttpResponseRedirect('/login?' + urlencode({'next': request.path}))
        response['Cache-Control'] = 'private, no-store'
        return response
    if auth[0].role not in READ_ROLES:
        raise Http404

    lesson = get_object_or_404(
        MethodLesson.objects.select_related(field), course__slug=course_slug, slug=lesson_slug,
    )
    file = getattr(lesson, field)
    if file is None:
        raise Http404
    return _file_response(request, file)


def _file_response(request, file):
    html = file.kind == MethodFile.Kind.HTML
    mime = 'text/html; charset=utf-8' if html else 'application/pdf'
    etag = f'"{file.sha256}"'
    path = absolute_path(file.path)
    if not path.is_file():
        raise Http404

    conditional = parse_etags(request.headers.get('If-None-Match', ''))
    if conditional == ['*'] or any(item.removeprefix('W/') == etag for item in conditional):
        response = HttpResponseNotModified()
    elif settings.METHODICS_X_ACCEL:
        response = HttpResponse(content_type=mime)
        response['X-Accel-Redirect'] = f'/internal-methodics-{file.kind}/{file.path}'
        # nginx owns the file response, including ETag and Content-Length.
        return response
    else:
        try:
            response = FileResponse(path.open('rb'), content_type=mime)
        except FileNotFoundError as exc:
            raise Http404 from exc

    response['X-Methodics-Kind'] = file.kind
    response['ETag'] = etag
    response['Cache-Control'] = 'private, no-cache'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Referrer-Policy'] = 'no-referrer'
    if html:
        response['Content-Security-Policy'] = HTML_CSP
    else:
        response['Content-Disposition'] = 'inline'
    return response

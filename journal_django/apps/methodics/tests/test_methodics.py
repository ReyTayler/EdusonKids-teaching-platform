from hashlib import sha256
from pathlib import Path

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from apps.accounts.models import Account
from apps.methodics.delivery import HTML_CSP
from apps.methodics.models import MethodFile
from conftest import make_auth_client

API = '/api/admin/methodics'
COURSES = API + '/courses'
LESSONS = API + '/lessons'
FILES = API + '/files'
HTML = '<!doctype html><script>document.title = "Урок";</script>'.encode()
PDF = b'%PDF-1.4\n'


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.KNOWLEDGE_MEDIA_ROOT = str(tmp_path)
    settings.METHODICS_X_ACCEL = False
    cache.clear()


@pytest.fixture
def superadmin_client(db):
    # Rollback owns account and attachment cleanup together.
    account = Account.objects.create_user(email='methodics-test@example.test', role='superadmin')
    return make_auth_client(account)


def create_course(client, title='Нейросети'):
    response = client.post(COURSES, {'title': title}, format='json')
    assert response.status_code == 201, response.content
    return response.json()


def create_lesson(client, course, **kwargs):
    fields = {'title': 'Введение в нейросети', 'course_id': course['id'], **kwargs}
    response = client.post(LESSONS, fields, format='json')
    assert response.status_code == 201, response.content
    return response.json()


def upload(client, name='lesson.html', body=HTML):
    return client.post(FILES, {'file': SimpleUploadedFile(name, body)}, format='multipart')


def material_url(course, lesson, kind='presentation'):
    return f'/materials/{kind}/{course["slug"]}/{lesson["slug"]}'


@pytest.mark.django_db
@pytest.mark.parametrize('role', ['teacher', 'manager', 'admin'])
def test_viewer_role_can_read_but_cannot_mutate(role, request, superadmin_client):
    viewer = request.getfixturevalue(role + '_client')
    course = create_course(superadmin_client)
    lesson = create_lesson(superadmin_client, course, presentation_file_id=upload(superadmin_client).json()['id'])
    assert viewer.get(COURSES).status_code == 200
    detail = viewer.get(COURSES + '/' + course['slug']).json()['lessons'][0]
    assert detail['has_presentation'] is True
    assert 'presentation_name' not in detail
    assert viewer.get(material_url(course, lesson)).status_code == 200

    for path in [COURSES, COURSES + '/reorder', LESSONS, LESSONS + '/reorder', FILES]:
        assert viewer.post(path, {}, format='json').status_code == 403
    for path in [f'{COURSES}/{course["id"]}', f'{LESSONS}/{lesson["id"]}']:
        assert viewer.patch(path, {}, format='json').status_code == 403
        assert viewer.delete(path).status_code == 403


@pytest.mark.django_db
def test_course_and_lesson_slug_order_and_protection(superadmin_client):
    client = superadmin_client
    course = create_course(client, '101')
    reorder_course = create_course(client, 'Reorder')
    assert client.get(COURSES + '/101').json()['slug'] == '101'
    assert client.get(COURSES + '/reorder').json()['id'] == reorder_course['id']
    assert client.post(COURSES + '/reorder', {'ids': [reorder_course['id'], course['id']]}, format='json').status_code == 204
    assert client.get(COURSES).json()[0]['id'] == reorder_course['id']

    first = create_lesson(client, course)
    second = create_lesson(client, course)
    other = create_lesson(client, reorder_course)
    assert first['slug'] == 'vvedenie-v-neiroseti'
    assert second['slug'] == first['slug'] + '-2'
    assert other['slug'] == first['slug']
    assert client.post(LESSONS, {'course_id': course['id'], 'title': '---'}, format='json').status_code == 400

    ids = [second['id'], first['id']]
    order_url = LESSONS + '/reorder'
    assert client.post(order_url, {'course_id': course['id'], 'ids': ids}, format='json').status_code == 204
    assert client.post(order_url, {'course_id': course['id'], 'ids': ids[:1] + [other['id']]}, format='json').status_code == 409
    assert client.post(order_url, {'course_id': course['id'], 'ids': ids[:1] * 2}, format='json').status_code == 400
    assert [lesson['id'] for lesson in client.get(COURSES + '/101').json()['lessons']] == ids
    assert client.delete(f'{COURSES}/{course["id"]}').status_code == 409

    renamed = client.patch(f'{LESSONS}/{first["id"]}', {'title': 'Первый урок'}, format='json')
    assert renamed.json()['slug'] == 'pervyi-urok'
    renamed = client.patch(f'{COURSES}/{course["id"]}', {'title': 'Курс 101'}, format='json')
    assert renamed.json()['slug'] == 'kurs-101'
    assert client.get(COURSES + '/101').status_code == 404


@pytest.mark.django_db
def test_upload_validation_dedup_and_limits(superadmin_client):
    client = superadmin_client
    assert upload(client, 'bad.pdf', HTML).status_code == 415
    assert upload(client, 'bad.htm', b'\xff').status_code == 415
    assert upload(client, 'bad.txt', HTML).status_code == 415
    assert upload(client, 'renamed.html', PDF).status_code == 415
    with override_settings(METHODICS_MAX_FILE_BYTES=len(HTML)):
        assert upload(client, 'large.html', HTML + b' ').status_code == 413
        a = upload(client, 'a.html')
    b = upload(client, 'b.htm')
    assert a.status_code == b.status_code == 201
    assert a.json() == b.json()
    assert a.json()['kind'] == 'html'
    assert MethodFile.objects.get(pk=a.json()['id']).path.startswith('methodics-files/')


@pytest.mark.django_db
def test_delivery_authentication_etag_and_types(superadmin_client, anon_client):
    client = superadmin_client
    course = create_course(client)
    html_file, pdf_file = upload(client).json(), upload(client, 'guide.pdf', PDF).json()
    lesson = create_lesson(client, course, presentation_file_id=html_file['id'], guide_file_id=pdf_file['id'])
    html_url, pdf_url = material_url(course, lesson), material_url(course, lesson, 'guide')
    etag = '"' + sha256(HTML).hexdigest() + '"'
    denied = anon_client.get(html_url, HTTP_IF_NONE_MATCH=etag)
    assert denied.status_code == 302 and denied.url.startswith('/login?next=')
    expired = Client()
    expired.cookies['access'] = 'invalid'
    assert expired.get(html_url).status_code == 302
    assert anon_client.get(COURSES).status_code == 401

    html = client.get(html_url)
    assert html.status_code == 200 and html.headers['ETag'] == etag
    assert html.headers['Content-Type'] == 'text/html; charset=utf-8'
    assert html.headers['Content-Security-Policy'] == HTML_CSP
    assert html.headers['X-Content-Type-Options'] == 'nosniff'
    assert html.headers['Cache-Control'] == 'private, no-cache'
    assert b''.join(html.streaming_content) == HTML
    conditional = client.head(html_url, HTTP_IF_NONE_MATCH='W/' + etag)
    assert conditional.status_code == 304 and conditional.headers['Content-Security-Policy'] == HTML_CSP

    pdf = client.get(pdf_url)
    assert pdf.headers['Content-Type'] == 'application/pdf'
    assert pdf.headers['Content-Disposition'] == 'inline'
    assert 'Content-Security-Policy' not in pdf.headers
    assert b''.join(pdf.streaming_content) == PDF
    assert client.get(html_url + '-missing').status_code == 404

    with override_settings(METHODICS_X_ACCEL=True):
        response = client.get(html_url)
        assert response.headers['X-Accel-Redirect'].startswith('/internal-methodics-html/methodics-files/')
        assert client.get(html_url, HTTP_IF_NONE_MATCH=etag).status_code == 304


@pytest.mark.django_db
def test_file_cleanup_only_after_last_attachment(
    superadmin_client, django_capture_on_commit_callbacks, settings,
):
    client = superadmin_client
    course = create_course(client)
    file_id = upload(client).json()['id']
    stored = MethodFile.objects.get(pk=file_id)
    path = Path(settings.KNOWLEDGE_MEDIA_ROOT) / stored.path
    first = create_lesson(client, course, presentation_file_id=file_id)
    second = create_lesson(client, course, guide_file_id=file_id)

    with django_capture_on_commit_callbacks(execute=True):
        assert client.patch(f'{LESSONS}/{first["id"]}', {'presentation_file_id': None}, format='json').status_code == 200
    assert path.is_file()
    with django_capture_on_commit_callbacks(execute=True):
        assert client.delete(f'{LESSONS}/{second["id"]}').status_code == 204
        assert path.is_file()
    assert not MethodFile.objects.filter(pk=file_id).exists()
    assert not path.exists()


def test_nginx_policy_matches_django():
    root = Path(__file__).resolve().parents[4]
    policy = (root / 'deploy/nginx/snippets/methodics-headers.conf').read_text()
    assert HTML_CSP in policy
    configs = [
        root / 'deploy/nginx/local/nginx.conf',
        root / 'deploy/docker/nginx/server.conf',
        root / 'deploy/docker/nginx/staging.conf',
    ]
    for config in configs:
        source = config.read_text(encoding='utf-8')
        assert 'methodics-headers.conf' in source
        assert 'location /materials/' in source
        assert 'location /internal-methodics-html/ {\n' in source
        assert 'location /internal-methodics-pdf/ {\n' in source
        assert 'location = /api/admin/methodics/files {' in source
        assert 'client_max_body_size 51m;' in source

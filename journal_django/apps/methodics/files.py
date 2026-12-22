import logging
from functools import partial

from django.conf import settings
from django.db import transaction

from apps.knowledge import file_types, storage

from .catalog import lock_catalog
from .models import MethodFile

logger = logging.getLogger(__name__)
PREFIX = 'methodics-files'


def probe_html(path):
    try:
        with open(path, encoding='utf-8') as source:
            if source.read(5) == '%PDF-':
                raise storage.UploadRejected('Загрузите PDF с расширением .pdf.')
            while source.read(64 * 1024):
                pass
    except UnicodeDecodeError as exc:
        raise storage.UploadRejected('Сохраните HTML в кодировке UTF-8.') from exc
    return 'text/html', 'html', {}


@transaction.atomic
def save_upload(upload, user):
    name = file_types.check_name(upload.name)
    extension = file_types.extension_of(name)
    if extension == 'pdf':
        kind = MethodFile.Kind.PDF
        probe = file_types.probe_by_name(name)
    elif extension in ('html', 'htm'):
        kind = MethodFile.Kind.HTML
        probe = probe_html
    else:
        raise storage.UploadRejected('Допустимы файлы HTML и PDF.')

    lock_catalog()
    blob = storage.store_upload(
        upload, prefix=PREFIX, max_bytes=settings.METHODICS_MAX_FILE_BYTES,
        probe=probe, original_name=name,
    )
    file, _ = MethodFile.objects.get_or_create(
        sha256=blob.sha256,
        defaults={
            'kind': kind, 'original_name': name, 'path': blob.relative_path,
            'byte_size': blob.byte_size, 'uploaded_by': user,
        },
    )
    return file


def unreferenced_files():
    return MethodFile.objects.filter(presentation_lessons__isnull=True, guide_lessons__isnull=True)


@transaction.atomic
def remove_unreferenced(file_id, *, older_than=None):
    lock_catalog()
    candidates = unreferenced_files().filter(pk=file_id)
    if older_than is not None:
        candidates = candidates.filter(created_at__lt=older_than)
    file = candidates.first()
    if file is None:
        return False

    path = storage.absolute_path(file.path)
    try:
        if older_than is not None and path.exists() and path.stat().st_mtime >= older_than.timestamp():
            return False
        # The lesson change has already committed. Keep the row available for a
        # retry if unlink fails, while the catalog lock prevents reattachment.
        path.unlink(missing_ok=True)
    except OSError:
        logger.exception('Could not remove unreferenced methodics file %s', file_id)
        return False
    file.delete()
    return True


def schedule_cleanup(file_ids):
    for file_id in set(file_ids) - {None}:
        transaction.on_commit(partial(remove_unreferenced, file_id), robust=True)

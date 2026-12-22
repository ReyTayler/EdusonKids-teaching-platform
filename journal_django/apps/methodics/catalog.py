from django.db import connection
from django.db.models import Max
from rest_framework.exceptions import APIException, ValidationError
from slugify import slugify


class CatalogConflict(APIException):
    status_code = 409
    default_detail = 'Список изменился. Обновите страницу и повторите действие.'


def lock_catalog():
    # All catalog writes and file cleanup use one lock. Reads never acquire it.
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [0x4D4554484F444943])


def make_slug(rows, title, current=None):
    base = slugify(title)
    if not base:
        raise ValidationError({'title': 'Название должно содержать буквы или цифры.'})
    if current is not None:
        rows = rows.exclude(pk=current.pk)
    limit = rows.model._meta.get_field('slug').max_length
    candidate = base[:limit].rstrip('-')
    index = 2
    while rows.filter(slug=candidate).exists():
        suffix = f'-{index}'
        candidate = base[:limit - len(suffix)].rstrip('-') + suffix
        index += 1
    return candidate


def next_position(rows):
    maximum = rows.aggregate(maximum=Max('position'))['maximum']
    return 0 if maximum is None else maximum + 1


def reorder(rows, ids):
    current = rows.in_bulk()
    if set(current) != set(ids):
        raise CatalogConflict()
    changed = []
    for position, pk in enumerate(ids):
        row = current[pk]
        if row.position != position:
            row.position = position
            changed.append(row)
    rows.bulk_update(changed, ['position'])

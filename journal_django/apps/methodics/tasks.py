from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .files import remove_unreferenced, unreferenced_files


@shared_task
def cleanup_orphan_files():
    cutoff = timezone.now() - timedelta(days=1)
    ids = unreferenced_files().filter(created_at__lt=cutoff).values_list('pk', flat=True)
    return sum(remove_unreferenced(pk, older_than=cutoff) for pk in ids.iterator())

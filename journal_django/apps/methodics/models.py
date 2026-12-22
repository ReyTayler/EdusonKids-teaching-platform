from django.conf import settings
from django.db import models


class MethodCourse(models.Model):
    title = models.CharField(max_length=200, unique=True)
    description = models.TextField(blank=True)
    slug = models.SlugField(max_length=200, unique=True)
    position = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'methodics_courses'
        ordering = ['position', 'id']


class MethodFile(models.Model):
    class Kind(models.TextChoices):
        HTML = 'html'
        PDF = 'pdf'

    sha256 = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=4, choices=Kind.choices)
    original_name = models.CharField(max_length=255)
    byte_size = models.PositiveIntegerField()
    path = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'methodics_files'
        constraints = [
            models.CheckConstraint(condition=models.Q(kind__in=['html', 'pdf']), name='methodics_file_kind'),
        ]


class MethodLesson(models.Model):
    course = models.ForeignKey(MethodCourse, models.PROTECT, related_name='lessons')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    slug = models.SlugField(max_length=200)
    position = models.PositiveIntegerField()
    presentation_file = models.ForeignKey(
        MethodFile, models.PROTECT, null=True, related_name='presentation_lessons',
    )
    guide_file = models.ForeignKey(
        MethodFile, models.PROTECT, null=True, related_name='guide_lessons',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'methodics_lessons'
        ordering = ['position', 'id']
        constraints = [
            models.UniqueConstraint(fields=['course', 'slug'], name='methodics_lesson_course_slug'),
        ]
        indexes = [models.Index(fields=['course', 'position'], name='methodics_lesson_position')]

from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import IsSuperAdmin
from apps.knowledge.storage import UploadRejected, UploadTooLarge

from . import catalog, files
from .models import MethodCourse, MethodLesson
from .permissions import MethodicsReadAllWriteSuperadmin
from .serializers import (
    CourseInput, LessonInput, LessonReorderInput, ReorderInput, UploadInput, course_data, lesson_data,
)


class CoursesView(APIView):
    permission_classes = [MethodicsReadAllWriteSuperadmin]

    def get(self, request):
        courses = MethodCourse.objects.annotate(
            lessons_count=Count('lessons'),
            ready_count=Count('lessons', filter=Q(lessons__presentation_file__isnull=False)),
        ).order_by('position', 'id')
        return Response([
            {**course_data(course), 'lessons_count': course.lessons_count, 'ready_count': course.ready_count}
            for course in courses
        ])

    @transaction.atomic
    def post(self, request):
        catalog.lock_catalog()
        form = CourseInput(data=request.data)
        form.is_valid(raise_exception=True)
        rows = MethodCourse.objects.all()
        course = form.save(
            slug=catalog.make_slug(rows, form.validated_data['title']), position=catalog.next_position(rows),
        )
        return Response(course_data(course), status=status.HTTP_201_CREATED)


class CourseReadView(APIView):
    permission_classes = [MethodicsReadAllWriteSuperadmin]

    def get(self, request, slug):
        course = get_object_or_404(MethodCourse, slug=slug)
        lessons = course.lessons.select_related('presentation_file', 'guide_file')
        can_edit = request.user.role == 'superadmin'
        return Response({**course_data(course), 'lessons': [
            lesson_data(lesson, can_edit=can_edit) for lesson in lessons
        ]})


class CourseDetailView(CourseReadView):
    @staticmethod
    def _by_id(key):
        if not key.isdecimal() or len(key) > 19:
            raise Http404
        return get_object_or_404(MethodCourse, pk=int(key))

    @transaction.atomic
    def patch(self, request, slug):
        catalog.lock_catalog()
        course = self._by_id(slug)
        form = CourseInput(course, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        title = form.validated_data.get('title', course.title)
        if title != course.title:
            form.save(slug=catalog.make_slug(MethodCourse.objects.all(), title, course))
        else:
            form.save()
        return Response(course_data(course))

    @transaction.atomic
    def delete(self, request, slug):
        catalog.lock_catalog()
        course = self._by_id(slug)
        try:
            course.delete()
        except ProtectedError:
            return Response({'detail': 'Сначала удалите уроки.'}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


class LessonsView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request):
        catalog.lock_catalog()
        form = LessonInput(data=request.data)
        form.is_valid(raise_exception=True)
        rows = form.validated_data['course'].lessons.all()
        lesson = form.save(
            slug=catalog.make_slug(rows, form.validated_data['title']), position=catalog.next_position(rows),
        )
        return Response(lesson_data(lesson, can_edit=True), status=status.HTTP_201_CREATED)


class LessonWriteView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def patch(self, request, pk):
        catalog.lock_catalog()
        lesson = get_object_or_404(MethodLesson, pk=pk)
        old_files = {lesson.presentation_file_id, lesson.guide_file_id}
        form = LessonInput(lesson, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        title = form.validated_data.get('title', lesson.title)
        if title != lesson.title:
            form.save(slug=catalog.make_slug(lesson.course.lessons.all(), title, lesson))
        else:
            form.save()
        files.schedule_cleanup(old_files - {lesson.presentation_file_id, lesson.guide_file_id})
        return Response(lesson_data(lesson, can_edit=True))

    @transaction.atomic
    def delete(self, request, pk):
        catalog.lock_catalog()
        lesson = get_object_or_404(MethodLesson, pk=pk)
        files.schedule_cleanup([lesson.presentation_file_id, lesson.guide_file_id])
        lesson.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CourseReorderView(CourseReadView):
    def get(self, request, slug='reorder'):
        return super().get(request, slug)

    @transaction.atomic
    def post(self, request):
        form = ReorderInput(data=request.data)
        form.is_valid(raise_exception=True)
        catalog.lock_catalog()
        catalog.reorder(MethodCourse.objects.all(), form.validated_data['ids'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class LessonReorderView(APIView):
    permission_classes = [IsSuperAdmin]

    @transaction.atomic
    def post(self, request):
        form = LessonReorderInput(data=request.data)
        form.is_valid(raise_exception=True)
        catalog.lock_catalog()
        course = get_object_or_404(MethodCourse, pk=form.validated_data['course_id'])
        catalog.reorder(course.lessons.all(), form.validated_data['ids'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class FileUploadView(APIView):
    permission_classes = [IsSuperAdmin]
    parser_classes = [MultiPartParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'methodics_upload'

    def post(self, request):
        form = UploadInput(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            file = files.save_upload(form.validated_data['file'], request.user)
        except UploadTooLarge as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        except UploadRejected as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE)
        return Response({
            'id': file.pk, 'kind': file.kind, 'name': file.original_name, 'byte_size': file.byte_size,
        }, status=status.HTTP_201_CREATED)

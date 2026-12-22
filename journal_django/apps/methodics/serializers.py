from rest_framework import serializers

from .models import MethodCourse, MethodFile, MethodLesson


class CourseInput(serializers.ModelSerializer):
    class Meta:
        model = MethodCourse
        fields = ('title', 'description')


class LessonInput(serializers.ModelSerializer):
    course_id = serializers.PrimaryKeyRelatedField(source='course', queryset=MethodCourse.objects.all())
    presentation_file_id = serializers.PrimaryKeyRelatedField(
        source='presentation_file', queryset=MethodFile.objects.all(), allow_null=True, required=False,
    )
    guide_file_id = serializers.PrimaryKeyRelatedField(
        source='guide_file', queryset=MethodFile.objects.all(), allow_null=True, required=False,
    )

    class Meta:
        model = MethodLesson
        fields = ('course_id', 'title', 'description', 'presentation_file_id', 'guide_file_id')

    def validate_course_id(self, course):
        if self.instance is not None and self.instance.course_id != course.pk:
            raise serializers.ValidationError('Урок нельзя перенести в другой курс.')
        return course


class ReorderInput(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1))

    def validate_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError('Идентификаторы не должны повторяться.')
        return ids


class LessonReorderInput(ReorderInput):
    course_id = serializers.IntegerField(min_value=1)


class UploadInput(serializers.Serializer):
    file = serializers.FileField(max_length=255)


def course_data(course):
    return {
        'id': course.pk, 'title': course.title, 'description': course.description,
        'slug': course.slug, 'position': course.position,
    }


def lesson_data(lesson, *, can_edit=False):
    data = {
        'id': lesson.pk, 'title': lesson.title, 'description': lesson.description,
        'slug': lesson.slug, 'position': lesson.position,
    }
    for field in ('presentation', 'guide'):
        file = getattr(lesson, f'{field}_file')
        data[f'has_{field}'] = file is not None
        data[f'{field}_kind'] = file.kind if file else None
        if can_edit:
            data[f'{field}_name'] = file.original_name if file else None
    return data

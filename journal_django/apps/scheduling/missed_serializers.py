from rest_framework import serializers

from apps.cancellations.models import CancellationSide
from apps.cancellations.serializers import drop_format_chars
from apps.core.fields import DateStringField
from apps.core.utils.dates import msk_now


class ExpectedLessonSerializer(serializers.Serializer):
    date = DateStringField()
    time = serializers.TimeField(input_formats=['%H:%M'], format='%H:%M')
    seq = serializers.IntegerField(min_value=1)
    number = serializers.FloatField(min_value=0)
    teacherId = serializers.IntegerField(min_value=1)

    def validate_time(self, value):
        return value.strftime('%H:%M')


def clean_note(value):
    value = drop_format_chars(value).strip()
    if not value:
        raise serializers.ValidationError('Введите пояснение.')
    return value


class MissedLessonInputSerializer(serializers.Serializer):
    expected = ExpectedLessonSerializer()
    side = serializers.ChoiceField(choices=CancellationSide.values)
    agreement = serializers.ChoiceField(choices=['yes', 'no', 'discussing'])
    comment = serializers.CharField(max_length=1000)
    proposed_date = serializers.DateField(required=False, allow_null=True)
    proposed_time = serializers.TimeField(required=False, allow_null=True)

    validate_comment = staticmethod(clean_note)

    def validate(self, attrs):
        day, at = attrs.get('proposed_date'), attrs.get('proposed_time')
        if day or at:
            if not day or not at or attrs['agreement'] != 'yes':
                raise serializers.ValidationError('Для согласованного переноса укажите дату и время.')
            now = msk_now()
            if (day, at) <= (now.date(), now.time()):
                raise serializers.ValidationError('Согласованный слот должен быть в будущем.')
        return attrs


class MissedLessonDecisionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=['cancel', 'move', 'withdraw'])
    reason_id = serializers.IntegerField(required=False, min_value=1)
    notified_on = DateStringField(required=False, allow_null=True)
    new_date = DateStringField(required=False)
    new_time = serializers.RegexField(r'^(?:[01]\d|2[0-3]):[0-5]\d$', required=False)
    note = serializers.CharField(max_length=1000, required=False)

    validate_note = staticmethod(clean_note)

    def validate(self, attrs):
        action = attrs['action']
        required = ['note'] if action == 'withdraw' else ['reason_id']
        if action == 'move':
            required += ['new_date', 'new_time']
        errors = {field: 'Заполните поле.' for field in required if field not in attrs}
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class ExpectedAssignmentSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    teacherId = serializers.IntegerField(min_value=1)
    studentId = serializers.IntegerField(min_value=1)
    groupId = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=['makeup', 'extra'])
    sourceLessonId = serializers.IntegerField(min_value=1, allow_null=True)
    date = DateStringField()
    time = serializers.TimeField(input_formats=['%H:%M'])

    def validate_time(self, value):
        return value.strftime('%H:%M')


class ExtraReportInputSerializer(MissedLessonInputSerializer):
    expected = ExpectedAssignmentSerializer()


class ExtraDecisionSerializer(MissedLessonDecisionSerializer):
    action = serializers.ChoiceField(choices=['cancel', 'move', 'withdraw', 'burn'])

    def validate(self, attrs):
        if not attrs.get('note'):
            raise serializers.ValidationError({'note': 'Укажите причину решения.'})
        if attrs['action'] == 'move' and not (attrs.get('new_date') and attrs.get('new_time')):
            raise serializers.ValidationError('Укажите дату и время переноса.')
        return attrs

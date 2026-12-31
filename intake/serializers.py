from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

MIN_CHARS = 10
MAX_CHARS = 1000


class IntakeRequestSerializer(serializers.Serializer):
    text = serializers.CharField(min_length=MIN_CHARS, max_length=MAX_CHARS, trim_whitespace=True)


class AIQualityQuerySerializer(serializers.Serializer):
    """
    The days of the panel (Colombian dates, both included) and, optionally, one prompt version.
    By default, the last 30 days up to today.
    """

    DEFAULT_DAYS = 30
    # Every log of the range is read: a year at most.
    MAX_DAYS = 366

    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    prompt_version = serializers.CharField(required=False, allow_blank=True, max_length=20, default='')

    def validate(self, attrs):
        date_to = attrs.get('date_to') or timezone.localdate()
        date_from = attrs.get('date_from') or date_to - timedelta(days=self.DEFAULT_DAYS - 1)
        if date_from > date_to:
            raise serializers.ValidationError({'date_from': _('It must not be after date_to.')})
        if (date_to - date_from).days + 1 > self.MAX_DAYS:
            raise serializers.ValidationError({
                'date_from': _('The range can have %(days)d days at most.') % {'days': self.MAX_DAYS},
            })
        return {**attrs, 'date_from': date_from, 'date_to': date_to}

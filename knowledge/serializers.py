from rest_framework import serializers

from .models import Passage

MIN_CHARS = 5
MAX_CHARS = 500


class QuestionSerializer(serializers.Serializer):
    question = serializers.CharField(min_length=MIN_CHARS, max_length=MAX_CHARS, trim_whitespace=True)


class PassageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Passage
        fields = ('key', 'kind', 'title', 'section', 'text', 'url', 'read_on')

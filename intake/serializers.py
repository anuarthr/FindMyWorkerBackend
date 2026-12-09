from rest_framework import serializers

MIN_CHARS = 10
MAX_CHARS = 1000


class IntakeRequestSerializer(serializers.Serializer):
    text = serializers.CharField(min_length=MIN_CHARS, max_length=MAX_CHARS, trim_whitespace=True)

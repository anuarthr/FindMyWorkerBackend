from rest_framework import serializers


class GatewayPanelQuerySerializer(serializers.Serializer):
    """The days of the panel, up to today. Every call of the range is read: 90 days at most."""

    days = serializers.IntegerField(required=False, min_value=1, max_value=90, default=7)

from rest_framework import serializers

from .findings import findings
from .models import Trace


class TraceSerializer(serializers.ModelSerializer):
    """A line of the list."""

    class Meta:
        model = Trace
        fields = (
            'id', 'started_at', 'duration_ms', 'feature', 'source', 'outcome', 'reason', 'model_calls',
            'input_tokens', 'output_tokens',
        )


class TraceDetailSerializer(TraceSerializer):
    findings = serializers.SerializerMethodField()

    class Meta(TraceSerializer.Meta):
        fields = (*TraceSerializer.Meta.fields, 'findings', 'spans')

    def get_findings(self, trace):
        return findings(trace.spans)

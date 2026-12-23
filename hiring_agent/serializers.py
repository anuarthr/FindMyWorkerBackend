from rest_framework import serializers

MAX_CHARS = 1000


class MessageSerializer(serializers.Serializer):
    # No minimum: «sí» is an answer.
    text = serializers.CharField(max_length=MAX_CHARS, trim_whitespace=True)


class WorkerSerializer(serializers.Serializer):
    """A worker of a proposal (tools.Worker), with the names that the rest of the API gives these fields."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    profession = serializers.CharField()
    average_rating = serializers.FloatField(source='rating')
    hourly_rate = serializers.FloatField()
    years_experience = serializers.IntegerField(source='years')
    distance_km = serializers.FloatField()


class OptionSerializer(serializers.Serializer):
    worker = WorkerSerializer()
    reason = serializers.CharField()
    # False: it is not the model's but the worker's data in a sentence, which the web already shows apart.
    reason_kept = serializers.BooleanField()
    # In a new proposal, always. In an old one, the worker may have lost the verification or the rate.
    available = serializers.BooleanField(source='worker.can_take_orders')


class ProposalSerializer(serializers.Serializer):
    description = serializers.CharField()
    options = OptionSerializer(many=True)


class AnswerSerializer(serializers.Serializer):
    """What the agent answered to a message (service.Answer)."""

    kind = serializers.CharField()
    text = serializers.CharField()
    proposal = ProposalSerializer()
    source = serializers.CharField()
    fallback_reason = serializers.CharField()


class EntrySerializer(serializers.Serializer):
    """One line of a conversation (transcript.Entry)."""

    role = serializers.CharField()
    kind = serializers.CharField()
    text = serializers.CharField()
    proposal = ProposalSerializer()


class ConversationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    busy = serializers.BooleanField()
    messages = EntrySerializer(many=True)

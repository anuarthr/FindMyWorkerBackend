from rest_framework import serializers

MAX_CHARS = 1000
# What only the reviews tell (asked.py) and what they say of it (tools.MEETS), as the API names them.
QUALITIES = {'puntualidad': 'punctuality', 'limpieza': 'cleanliness', 'buen trato': 'manners', 'honradez': 'honesty'}
MEETS = {'si': True, 'no': False}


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
    is_demo = serializers.BooleanField()


class OptionSerializer(serializers.Serializer):
    worker = WorkerSerializer()
    reason = serializers.CharField()
    # False: it is not the model's but the worker's data in a sentence, which the web already shows apart.
    reason_kept = serializers.BooleanField()
    # In a new proposal, always. In an old one, the worker may have lost the verification or the rate.
    available = serializers.BooleanField(source='worker.can_take_orders')
    # Whether they have the `quality` of the proposal. None: their reviews do not say, or nobody asked for one.
    meets = serializers.SerializerMethodField()
    # The review that shows it, as the model read it (up to 300 characters): the person can judge it.
    review = serializers.CharField()

    def get_meets(self, option):
        return MEETS.get(option.meets)


class ProposalSerializer(serializers.Serializer):
    description = serializers.CharField()
    options = OptionSerializer(many=True)
    # What the person asked for that only the reviews tell; empty if nothing. The options go in that order.
    quality = serializers.SerializerMethodField()
    # What they asked for and nobody meets, in a sentence for them. Empty if there is nothing to warn of.
    notice = serializers.CharField()

    def get_quality(self, proposal):
        return QUALITIES.get(proposal.quality, '')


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

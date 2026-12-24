from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_traces import attributes as names
from ai_traces.spans import root

from .eval.dataset import demo_examples
from .models import IntakeLog
from .monitoring import build_panel
from .prompts import PROMPT_VERSION
from .serializers import MAX_CHARS, MIN_CHARS, AIQualityQuerySerializer, IntakeRequestSerializer
from .service import interpret
from .throttles import AIQualityThrottle, IntakeThrottle


class ProblemIntakeView(APIView):
    """
    POST /api/intake/

    Body: {"text": "Se me tapó el lavaplatos y el agua no baja"} (10 to 1000 characters).

    200: {"intake_id": "uuid", "source": "model" | "cache" | "rules" | "guard",
          "fallback_reason": "", "request": {"in_scope", "profession",
          "urgency", "summary", "search_query", "questions"}}

    The answer never depends on the model being up: without it the keyword
    rules answer and fallback_reason says why. "guard": the text only gave
    orders to the assistant, so it is out of scope and nobody was asked.
    Each call is logged in IntakeLog, without the text. To find workers, send request.search_query
    (and request.profession, unless it is OTHER) to
    POST /api/users/workers/recommend/.

    GET /api/intake/ returns the example descriptions to offer in the form:
    the ones of the evaluation set marked as demo, whose answers are measured.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        # Only the interpretation spends quota; reading the examples does not.
        return [IntakeThrottle()] if self.request.method == 'POST' else []

    def get(self, request):
        return Response({'examples': demo_examples(), 'min_chars': MIN_CHARS, 'max_chars': MAX_CHARS})

    def post(self, request):
        serializer = IntakeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        text = serializer.validated_data['text']
        about = {
            names.OPERATION: 'invoke_workflow', names.AGENT: 'problem_intake',
            names.PROMPT: 'problem_intake', names.PROMPT_VERSION: PROMPT_VERSION,
        }
        with root('intake', 'invoke_workflow problem_intake', about) as trace:
            result = interpret(text)
            trace.set_attributes({
                names.SOURCE: result.source,
                names.REASON: result.fallback_reason,
                names.OUTCOME: 'request' if result.request['in_scope'] else 'out_of_scope',
                names.IN_SCOPE: result.request['in_scope'],
                names.TRADE: result.request['profession'],
                names.URGENCY: result.request['urgency'],
                names.REDACTIONS: sum(result.redactions.values()),
                names.BLOCKED: sum(result.blocked.values()),
            })
        log = IntakeLog.objects.create(
            user=request.user,
            source=result.source,
            fallback_reason=result.fallback_reason,
            provider=result.provider,
            model=result.model,
            prompt_version=PROMPT_VERSION,
            latency_ms=result.latency_ms,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            input_chars=len(text),
            redactions=sum(result.redactions.values()),
            blocked_sentences=sum(result.blocked.values()),
            in_scope=result.request['in_scope'],
            profession=result.request['profession'],
            urgency=result.request['urgency'],
        )
        return Response(
            {
                'intake_id': str(log.id),
                'source': result.source,
                'fallback_reason': result.fallback_reason,
                'request': result.request,
            },
            status=status.HTTP_200_OK,
        )


class AIQualityView(APIView):
    """
    GET /api/admin/ai-quality/?date_from=2026-11-16&date_to=2026-12-15&prompt_version=v2

    The AI quality panel (IA-11), for administrators (is_staff): how
    «Cuéntame qué pasa» and the search behaved in production, from IntakeLog
    and RecommendationLog. Only reads; no model is called.

    date_from and date_to are Colombian dates, both included (by default the
    last 30 days, 366 at most). prompt_version filters the intake figures; the
    search ones do not depend on the prompt. What each figure means:
    «Panel de calidad» in docs/PROBLEM_INTAKE.md; how it is worked out:
    intake/monitoring.py.
    """

    permission_classes = [permissions.IsAdminUser]
    throttle_classes = [AIQualityThrottle]

    def get(self, request):
        query = AIQualityQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        panel = build_panel(
            query.validated_data['date_from'],
            query.validated_data['date_to'],
            query.validated_data['prompt_version'],
        )
        return Response(panel, status=status.HTTP_200_OK)

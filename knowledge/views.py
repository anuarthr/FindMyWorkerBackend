from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .answers import FAILED, NOT_IN_SOURCES, UNAVAILABLE, WRITTEN, answer, available
from .retrieval import retrieve
from .serializers import PassageSerializer, QuestionSerializer
from .throttles import KnowledgeAnswerThrottle, KnowledgeThrottle

NOT_FOUND = _('No lo encuentro en las fuentes.')
NOTICE = _(
    'Son textos copiados de sus fuentes, con el enlace para comprobarlos. '
    'Es información general y no asesoría legal.'
)

ANSWER_NOTICES = {
    WRITTEN: _(
        'Lo redactó un modelo de inteligencia artificial con los pasajes que cita y puede equivocarse: '
        'comprueba lo importante en ellos. Es información general y no asesoría legal.'
    ),
    NOT_IN_SOURCES: NOT_FOUND,
    UNAVAILABLE: format_lazy('{} {}', _('Ahora no puedo redactar una respuesta.'), NOTICE),
}
FAILED_NOTICE = format_lazy(
    '{} {}', _('Redacté una respuesta, pero al revisarla no todo estaba en las fuentes y no la muestro.'), NOTICE,
)


class KnowledgeView(APIView):
    """
    POST /api/knowledge/

    Body: {"question": "¿Cuánto dura la garantía de una reparación?"} (5 to 500 characters).

    200: {"answered": true, "message": "", "mode": "words" | "hybrid",
          "passages": [{"key", "kind": "app" | "ley", "title", "section", "text",
          "url", "read_on"}], "notice": "..."}

    The passages are literal and come best first; nothing is written by a model. When
    the sources do not answer, answered is false, passages is empty and message says it.
    It only reads; it is a POST so that the question stays out of the URL and, with it,
    of the access logs. The question is not stored anywhere.
    """

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [KnowledgeThrottle]

    def post(self, request):
        serializer = QuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        found = retrieve(serializer.validated_data['question'])
        return Response({
            'answered': found.answered,
            'message': '' if found.answered else NOT_FOUND,
            'mode': found.mode,
            'passages': PassageSerializer(found.passages, many=True).data,
            'notice': NOTICE,
        })


class KnowledgeAnswerView(APIView):
    """
    GET /api/knowledge/answer/

    200: {"available": true} if the answers are switched on and have a key. The web asks
    when it opens the page, to say beforehand that the question goes to a model. A spent
    quota does not count: it passes, and the POST says it.

    POST /api/knowledge/answer/

    Body: the one of /api/knowledge/.

    200: {"status": "written" | "not_in_sources" | "unavailable",
          "sentences": [{"text": "...", "passages": ["ley-1480/articulo-08#3"]}],
          "review": "passed" | "failed" | null,
          "passages": [as in /api/knowledge/], "notice": "..."}

    sentences comes only with "written": each one cites, by key, passages of the list. The
    code has checked that its figures are in them (writing.py), and another model that they
    say what it says (review.py). "not_in_sources": the model read the passages and they do
    not answer the question, or there are none. "unavailable": switched off, without key or
    quota, or with an answer that did not pass; passages is then what /api/knowledge/ gives,
    which can be nothing. review: what the other model said, null if it read nothing: "passed"
    comes with "written", and "failed" with "unavailable".
    The question is not stored: only a hash of it, with the answer, for a week.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        # Opening the page spends no quota: only the POST has a limit of its own.
        return [KnowledgeAnswerThrottle()] if self.request.method == 'POST' else super().get_throttles()

    def get(self, request):
        return Response({'available': available()})

    def post(self, request):
        serializer = QuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = answer(serializer.validated_data['question'])
        body = {'status': result.status}
        if result.status == WRITTEN:
            body['sentences'] = list(result.sentences)
        return Response({
            **body,
            'review': result.review,
            'passages': PassageSerializer(result.passages, many=True).data,
            'notice': FAILED_NOTICE if result.review == FAILED else ANSWER_NOTICES[result.status],
        })

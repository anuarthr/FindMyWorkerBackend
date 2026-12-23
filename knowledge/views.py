from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .retrieval import retrieve
from .serializers import PassageSerializer, QuestionSerializer
from .throttles import KnowledgeThrottle

NOT_FOUND = 'No lo encuentro en las fuentes.'
NOTICE = (
    'Son textos copiados de sus fuentes, con el enlace para comprobarlos. '
    'Es información general y no asesoría legal.'
)


class KnowledgeView(APIView):
    """
    POST /api/knowledge/

    Body: {"question": "¿Cuánto dura la garantía de un arreglo?"} (5 to 500 characters).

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

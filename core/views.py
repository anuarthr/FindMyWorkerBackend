from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .ai_evaluations import evaluations


class AIEvaluationsView(APIView):
    """
    GET /api/admin/metrics/ai-evaluations/

    What was measured of each AI feature, next to its baseline (ai_evaluations.py). Administrators
    only, read only. It answers from memory, so the general limit of requests is enough.
    """

    permission_classes = [permissions.IsAdminUser]

    def get(self, request):
        return Response({'evaluations': evaluations()})

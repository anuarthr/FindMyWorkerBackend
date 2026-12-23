from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .monitoring import build_panel
from .serializers import GatewayPanelQuerySerializer
from .throttles import GatewayPanelThrottle


class GatewayPanelView(APIView):
    """
    GET /api/admin/ai-gateway/?days=7

    The model gateway panel (IA-12), for administrators (is_staff): the state
    and the quota of each model right now, and what the requests of the last
    days (1 to 90, today included) found: answered at the first try, by a
    fallback or by none. Only reads; no model is called.

    What each figure means: «El panel» in docs/AI_GATEWAY.md.
    """

    permission_classes = [permissions.IsAdminUser]
    throttle_classes = [GatewayPanelThrottle]

    def get(self, request):
        query = GatewayPanelQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(build_panel(query.validated_data['days']))

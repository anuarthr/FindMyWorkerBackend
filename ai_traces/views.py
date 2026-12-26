from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import generics, permissions

from .models import Trace
from .serializers import TraceDetailSerializer, TraceSerializer
from .throttles import TracesThrottle


class TracesView(generics.ListAPIView):
    """
    GET /api/admin/ai-traces/?feature=agent&source=rules&outcome=proposal&page=2

    The last answers of the AI (IA-15), newest first and ten to a page, for administrators
    (is_staff). Only reads. Each filter is optional: feature, source and outcome, with the values
    of docs/AI_TRACES.md.
    """

    permission_classes = [permissions.IsAdminUser]
    throttle_classes = [TracesThrottle]
    queryset = Trace.objects.defer('spans')
    serializer_class = TraceSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ('feature', 'source', 'outcome')


class TraceView(generics.RetrieveAPIView):
    """
    GET /api/admin/ai-traces/<id>/

    One answer step by step: the same fields, what stands out (findings) and its spans, in the
    order they started: [{"id", "parent", "name", "kind", "start_ms", "duration_ms", "attributes"}].
    The first one is the whole answer. What each name means: docs/AI_TRACES.md.
    """

    permission_classes = [permissions.IsAdminUser]
    throttle_classes = [TracesThrottle]
    queryset = Trace.objects.all()
    serializer_class = TraceDetailSerializer

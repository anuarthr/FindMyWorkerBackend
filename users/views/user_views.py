"""
User and Worker Profile views.

Handles user profile management and worker profile CRUD operations.
"""
from django.utils.translation import gettext_lazy as _
from rest_framework import generics, permissions, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.response import Response

from ..models import WorkerProfile
from ..serializers import (
    CurrentUserSerializer,
    WorkerProfileUpdateSerializer,
    WorkerProfileWithContactSerializer,
)


class ManageUserView(generics.RetrieveUpdateAPIView):
    """
    GET/PATCH /api/users/me/

    Retrieve or update the authenticated user's profile.
    Accepts multipart/form-data so the avatar image can be uploaded
    (the project-wide default parser is JSON only).
    The response includes ``is_staff`` (read-only) for the admin UI.
    """
    serializer_class = CurrentUserSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_object(self):
        return self.request.user


class IsWorkerAccount(permissions.BasePermission):
    """Only accounts registered as WORKER have a worker profile."""
    message = _("Solo las cuentas de trabajador tienen perfil profesional.")

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'WORKER')


class ManageWorkerProfileView(generics.RetrieveUpdateAPIView):
    """
    GET/PATCH /api/workers/me/

    Retrieve or update the authenticated worker's profile.
    Creates the profile automatically if a worker does not have one yet.
    Other roles get 403: before, opening this endpoint created a worker
    profile for any account, and a client then appeared in the catalog.
    """
    permission_classes = [permissions.IsAuthenticated, IsWorkerAccount]

    def get_object(self):
        profile, created = WorkerProfile.objects.get_or_create(user=self.request.user)
        return profile
    
    def get_serializer_class(self):
        if self.request.method == 'GET':
            return WorkerProfileWithContactSerializer
        return WorkerProfileUpdateSerializer


class WorkerAdminViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Admin-only viewset for managing worker profiles.
    
    Endpoints:
        GET /api/admin/workers/ - List all workers
        GET /api/admin/workers/{id}/ - Worker detail
        GET /api/admin/workers/pending/ - List unverified workers
        POST /api/admin/workers/{id}/approve/ - Approve a worker
    """
    # Only WORKER accounts: profiles created by mistake for other roles must
    # not show up as workers waiting for approval.
    queryset = WorkerProfile.objects.filter(user__role='WORKER').select_related('user')
    serializer_class = WorkerProfileWithContactSerializer
    permission_classes = [permissions.IsAdminUser]

    @action(detail=False, methods=['get'])
    def pending(self, request):
        """Get list of workers pending verification."""
        pending_workers = self.get_queryset().filter(is_verified=False)
        serializer = self.get_serializer(pending_workers, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Approve a worker for platform use."""
        worker = self.get_object()
        worker.is_verified = True
        worker.save()
        return Response({'status': 'approved', 'id': worker.id})

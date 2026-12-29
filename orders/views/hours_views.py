"""
Work Hours views.

Handles work hours logging, approval, and payment calculations.
"""
import logging
from rest_framework import permissions, viewsets, status
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.response import Response
from rest_framework.exceptions import APIException, PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _

from ..models import ServiceOrder, WorkHoursLog
from ..serializers import (
    WorkHoursLogSerializer,
    WorkHoursLogUpdateSerializer,
    WorkHoursApprovalSerializer,
)
from ..permissions import IsOrderParticipant

logger = logging.getLogger(__name__)

# Las horas solo se registran, editan o aprueban mientras la orden está en curso.
OPEN_ORDER_STATUSES = ('ACCEPTED', 'IN_ESCROW')


class HoursLocked(APIException):
    """400 when the hours (or their order) can no longer change."""
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = _("Estas horas ya no se pueden modificar.")
    default_code = 'hours_locked'


class WorkHoursLogViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing work hours logs.

    Endpoints:
    - list/create: GET/POST /api/orders/{order_id}/work-hours/
    - retrieve/update/destroy: GET/PATCH/DELETE /api/orders/{order_id}/work-hours/{id}/
    - approve: POST /api/orders/{order_id}/work-hours/{id}/approve/

    Only order participants can access.
    Only the worker can create, edit or delete hours, and only while they are
    not approved and the order is ACCEPTED or IN_ESCROW.
    Only the client can approve or revoke hours; both recalculate the price.
    """
    permission_classes = [permissions.IsAuthenticated, IsOrderParticipant]
    serializer_class = WorkHoursLogSerializer

    def initial(self, request, *args, **kwargs):
        """
        Checks the order in the URL, whatever the action: IsOrderParticipant
        looks at one record at a time.
        """
        super().initial(request, *args, **kwargs)
        order = get_object_or_404(
            ServiceOrder.objects.select_related('worker'), pk=self.kwargs['order_pk']
        )
        if request.user.pk not in (order.client_id, order.worker.user_id):
            logger.warning(
                f"User {request.user.pk} attempted to access the hours "
                f"of order {order.pk} without permissions"
            )
            raise PermissionDenied(IsOrderParticipant.message)

    def get_queryset(self):
        """Get work hours logs for a specific order."""
        order_id = self.kwargs.get('order_pk')
        return WorkHoursLog.objects.filter(
            service_order_id=order_id
        ).select_related(
            'service_order', 'service_order__worker', 'service_order__worker__user'
        ).order_by('-date', '-created_at')

    def get_serializer_class(self):
        """Use appropriate serializer based on action."""
        if self.action in ['update', 'partial_update']:
            return WorkHoursLogUpdateSerializer
        return WorkHoursLogSerializer

    def perform_create(self, serializer):
        """Create a new work hours log. Only the worker can do this."""
        order_id = self.kwargs.get('order_pk')
        order = get_object_or_404(ServiceOrder, pk=order_id)
        
        # Validate only the worker can log hours
        if order.worker.user != self.request.user:
            logger.warning(
                f"User {self.request.user.pk} attempted to log hours "
                f"on order {order_id} without being the worker"
            )
            raise PermissionDenied(_("Only the worker can log hours."))
        
        work_log = serializer.save(service_order=order)
        logger.info(
            f"Work log #{work_log.id} created for order {order_id} "
            f"by user {self.request.user.pk}: {work_log.hours}h on {work_log.date}"
        )

    def _check_worker_can_change(self, work_log):
        """
        Only the order's worker edits or deletes hours, only before the client
        approves them and only while the order is in progress. Before, any
        participant could do it, so approved hours could be raised right
        before completing the order (the price is recalculated from them).
        """
        order = work_log.service_order
        if order.worker.user != self.request.user:
            raise PermissionDenied(_("Solo el trabajador de la orden puede modificar sus horas."))
        if order.status not in OPEN_ORDER_STATUSES:
            raise HoursLocked(_("La orden ya no está en curso: sus horas no se pueden modificar."))
        if work_log.approved_by_client:
            raise HoursLocked(
                _("Estas horas ya fueron aprobadas. Pide al cliente que revoque la aprobación para corregirlas.")
            )

    def perform_update(self, serializer):
        self._check_worker_can_change(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._check_worker_can_change(instance)
        instance.delete()

    @action(detail=True, methods=['post'])
    def approve(self, request, order_pk=None, pk=None):
        """
        POST /api/orders/{order_id}/work-hours/{id}/approve/
        
        Client approves or rejects the work hours log.

        Body: {"approved": true}

        Approving or revoking recalculates the order's agreed price.
        Only while the order is ACCEPTED or IN_ESCROW (400 otherwise).
        """
        work_log = self.get_object()
        order = work_log.service_order

        # Validate only the client can approve
        if order.client != request.user:
            logger.warning(
                f"User {request.user.pk} attempted to approve hours "
                f"on order {order_pk} without being the client"
            )
            return Response(
                {'detail': _('Only the client can approve hours.')},
                status=status.HTTP_403_FORBIDDEN
            )

        if order.status not in OPEN_ORDER_STATUSES:
            raise HoursLocked(_("La orden ya no está en curso: sus horas no se pueden aprobar ni revocar."))

        # Validate input data
        serializer = WorkHoursApprovalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        approved = serializer.validated_data['approved']

        # Update approval status
        work_log.approved_by_client = approved
        work_log.save(update_fields=['approved_by_client', 'updated_at'])

        # The price follows the approved hours both ways: revoking used to
        # leave the revoked hours inside the agreed price.
        order.update_agreed_price()
        logger.info(
            f"Hours #{work_log.id} {'approved' if approved else 'revoked'} by user {request.user.pk}. "
            f"Order price updated to ${order.agreed_price}"
        )
        
        return Response({
            'id': work_log.id,
            'approved_by_client': work_log.approved_by_client,
            'calculated_payment': float(work_log.calculated_payment),
            'order_agreed_price': float(order.agreed_price) if order.agreed_price else 0,
            'message': _('Hours approved successfully') if approved else _('Approval revoked')
        })


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def order_price_summary(request, pk):
    """
    GET /api/orders/{id}/price-summary/
    
    Returns detailed price summary for the order:
    - Total hours (approved and pending)
    - Calculated payments (approved and pending)
    - Current agreed price
    - Indicator if order can be completed
    
    Only accessible by the client or worker of the order.
    """
    order = get_object_or_404(
        ServiceOrder.objects.select_related('worker'),
        pk=pk
    )
    
    # Validate permissions
    if order.client != request.user and order.worker.user != request.user:
        logger.warning(
            f"User {request.user.pk} attempted to access price summary "
            f"for order {pk} without permissions"
        )
        return Response(
            {'detail': _('Not authorized.')},
            status=status.HTTP_403_FORBIDDEN
        )
    
    # Get work hours optimized
    work_hours = order.work_hours.all()
    
    # Calculate totals
    total_hours_approved = sum(
        log.hours for log in work_hours if log.approved_by_client
    )
    total_hours_pending = sum(
        log.hours for log in work_hours if not log.approved_by_client
    )
    
    payment_approved = sum(
        log.calculated_payment for log in work_hours if log.approved_by_client
    )
    payment_pending = sum(
        log.calculated_payment for log in work_hours if not log.approved_by_client
    )
    
    summary = {
        'order_id': order.id,
        'worker_hourly_rate': float(order.effective_hourly_rate or 0),
        'total_hours_approved': float(total_hours_approved),
        'total_hours_pending': float(total_hours_pending),
        'payment_approved': float(payment_approved),
        'payment_pending': float(payment_pending),
        'agreed_price': float(order.agreed_price) if order.agreed_price else 0,
        'can_complete_order': order.can_transition_to_completed()
    }
    
    logger.debug(f"Price summary generated for order {pk}")
    return Response(summary)

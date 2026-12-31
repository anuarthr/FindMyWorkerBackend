"""
Review views.

Handles review creation and listing for completed orders.
"""
import logging
from rest_framework import generics, permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _

from users.models import WorkerProfile
from ..models import ServiceOrder, Review
from ..serializers import (
    ReviewSerializer,
    ReviewCreateSerializer,
    ReviewListSerializer,
)
from ..permissions import IsOrderClient, IsOrderParticipantReadOnly
from ..pagination import ReviewPagination
from ..throttles import ReviewCreateThrottle

logger = logging.getLogger(__name__)


def _order_review_payload(review):
    """Body of GET /api/orders/{order_id}/review/ (same shape as before)."""
    return {
        'id': review.id,
        'reviewer': {
            'id': review.reviewer.id,
            'first_name': review.reviewer.first_name,
            'last_name': review.reviewer.last_name
        },
        'rating': review.rating,
        'comment': review.comment,
        'image_url': review.image.url if review.image else None,
        'created_at': review.created_at.isoformat(),
        'service_order_id': review.service_order.id
    }


class OrderReviewView(generics.GenericAPIView):
    """
    GET  /api/orders/{order_id}/review/
    POST /api/orders/{order_id}/review/

    One view for the order's review. GET and POST used to be two views
    registered on the same path: Django always matched the GET-only one,
    so creating a review answered 403.

    **GET**: the review of the order, for the order's client or worker.
    404 when the order has no review yet.

    **POST**: create the review of a completed order. Accepts
    multipart/form-data (with an optional image) or application/json.

    **Restrictions (POST)**:
    - Only the order's client can create the review (403)
    - Order must be in COMPLETED status (400)
    - Only one review per order allowed (400)
    - Rating must be between 1 and 5 stars (400)
    - Comment must be at least 10 characters (400)
    - Throttling: 10 reviews/hour per user (429)
    """
    serializer_class = ReviewCreateSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        if self.request.method == 'POST':
            return [permissions.IsAuthenticated(), IsOrderClient()]
        return [permissions.IsAuthenticated(), IsOrderParticipantReadOnly()]

    def get_throttles(self):
        if self.request.method == 'POST':
            return [ReviewCreateThrottle()]
        return super().get_throttles()

    def get_object(self):
        """The order from the URL, once the object permissions pass."""
        order = get_object_or_404(
            ServiceOrder.objects.select_related('client', 'worker', 'worker__user'),
            pk=self.kwargs.get('order_id')
        )
        self.check_object_permissions(self.request, order)
        return order

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['service_order'] = getattr(self, '_service_order', None)
        return context

    def get(self, request, *args, **kwargs):
        order = self.get_object()
        review = (
            Review.objects.select_related('service_order__client')
            .filter(service_order=order)
            .first()
        )
        if review is None:
            return Response(
                {'detail': _('No review found for this order.')},
                status=status.HTTP_404_NOT_FOUND
            )
        return Response(_order_review_payload(review), status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        self._service_order = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = serializer.save()

        logger.info(
            "Review created: order #%s, rating %s, client user #%s",
            self._service_order.id, review.rating, request.user.id
        )

        # Return full serializer with all information
        return Response(ReviewSerializer(review).data, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def worker_reviews(request, worker_id):
    """
    GET /api/workers/{worker_id}/reviews/?page=1&page_size=10
    
    Paginated list of reviews for a worker.
    
    **Permissions**: Public for any authenticated user.
    
    **Query Parameters**:
    - page: Page number (default: 1)
    - page_size: Reviews per page (default: 10, max: 100)
    
    **Errors**:
    - 404: Worker not found
    """
    # Get the worker
    worker = get_object_or_404(
        WorkerProfile.objects.select_related('user'),
        pk=worker_id
    )
    
    # Optimized queryset
    queryset = Review.objects.filter(
        service_order__worker=worker
    ).select_related('service_order__client').order_by('-created_at')
    
    # Apply pagination
    paginator = ReviewPagination()
    page = paginator.paginate_queryset(queryset, request)
    
    # Serialize reviews
    serializer = ReviewListSerializer(page, many=True)
    
    # Prepare worker data for response
    worker_data = {
        'id': str(worker.id),
        'name': f"{worker.user.first_name} {worker.user.last_name}".strip(),
        'profession': worker.get_profession_display(),
        'average_rating': str(worker.average_rating),
        'total_reviews': queryset.count()
    }
    
    # Pass worker_data to paginator via context
    request.parser_context = {'worker_data': worker_data}
    
    logger.debug(
        f"Retrieved {queryset.count()} reviews for worker {worker_id} "
        f"by user {request.user.pk}"
    )
    
    # Return paginated response
    return paginator.get_paginated_response(serializer.data)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def list_reviews(request):
    """
    GET /api/reviews/?worker={worker_id}&page={page}&page_size={page_size}
    
    Paginated list of reviews filtered by worker.
    
    **Query Parameters** (required):
    - worker (int): WorkerProfile ID (not User ID)
    - page (int, optional): Page number (default: 1)
    - page_size (int, optional): Items per page (default: 10, max: 100)
    
    **Errors**:
    - 400: 'worker' parameter required
    - 404: Worker not found
    """
    # Validate worker parameter is present
    worker_id = request.query_params.get('worker')
    
    if not worker_id:
        return Response(
            {'error': _("The 'worker' parameter is required")},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Get the worker
    worker = get_object_or_404(
        WorkerProfile.objects.select_related('user'),
        pk=worker_id
    )
    
    # Optimized queryset - only reviews for completed orders
    queryset = Review.objects.filter(
        service_order__worker=worker,
        service_order__status='COMPLETED'
    ).select_related('service_order__client').order_by('-created_at')
    
    # Apply pagination
    paginator = ReviewPagination()
    page = paginator.paginate_queryset(queryset, request)
    
    # Serialize reviews with reviewer ID
    reviews_data = []
    for review in page:
        reviews_data.append({
            'id': review.id,
            'reviewer': {
                'id': review.reviewer.id,
                'first_name': review.reviewer.first_name,
                'last_name': review.reviewer.last_name
            },
            'rating': review.rating,
            'comment': review.comment,
            'image_url': review.image.url if review.image else None,
            'created_at': review.created_at.isoformat(),
            'service_order_id': review.service_order.id
        })

    # Prepare worker data
    worker_data = {
        'id': worker.id,
        'average_rating': str(worker.average_rating),
        'total_reviews': queryset.count()
    }
    
    # Pass worker_data to paginator via context
    request.parser_context = {'worker_data': worker_data}
    
    logger.info(
        f"Retrieved {len(reviews_data)} reviews for worker {worker_id} "
        f"(total: {queryset.count()}) by user {request.user.pk}"
    )
    
    # Return custom paginated response
    return Response({
        'count': paginator.page.paginator.count,
        'next': paginator.get_next_link(),
        'previous': paginator.get_previous_link(),
        'results': reviews_data,
        'worker': worker_data
    }, status=status.HTTP_200_OK)

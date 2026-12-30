from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView
from rest_framework.routers import DefaultRouter
from users.views import (
    RegisterView,
    ManageWorkerProfileView,
    WorkerAdminViewSet,
    CustomTokenObtainPairView,
    ChangePasswordView,
    PasswordResetRequestView,
    PasswordResetConfirmView,
)
from users.views_public import WorkerDiscoveryViewSet
from ai_gateway.views import GatewayPanelView
from ai_traces.views import TracesView, TraceView
from intake.views import AIQualityView
from orders.views import list_reviews
from core.health import health
from core.views import AIEvaluationsView

router = DefaultRouter()
router.register(r'api/workers', WorkerDiscoveryViewSet, basename='worker-discovery')
admin_router = DefaultRouter()
admin_router.register(r'api/admin/workers', WorkerAdminViewSet, basename='worker-admin')

urlpatterns = [
    path('admin/', admin.site.urls),
    # Public health check (process + database); used by the keep-alive ping
    path('api/health/', health, name='health'),
    # Authentication
    path('api/auth/register/', RegisterView.as_view(), name='register'),
    path('api/auth/login/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    # Logout: body {"refresh": "<token>"}; the refresh token goes to the blacklist
    path('api/auth/logout/', TokenBlacklistView.as_view(), name='token_blacklist'),
    # Password Management
    path('api/auth/change-password/', ChangePasswordView.as_view(), name='change_password'),
    path('api/auth/password-reset/', PasswordResetRequestView.as_view(), name='password_reset'),
    path('api/auth/password-reset-confirm/', PasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    # Users & Orders
    path('api/users/', include('users.urls')),
    path('api/workers/me/', ManageWorkerProfileView.as_view(), name='worker_profile'),
    path('api/orders/', include('orders.urls')),
    path('api/orders/', include('agreements.urls')),
    # «Cuéntame qué pasa» (IA-02): a description in, a structured request out
    path('api/intake/', include('intake.urls')),
    # El agente de contratación (IA-04): conversa y propone, y nunca crea una orden
    path('api/agent/', include('hiring_agent.urls')),
    # Preguntas contestadas con pasajes literales de las fuentes (IA-13)
    path('api/knowledge/', include('knowledge.urls')),
    # Panel de calidad de la IA (IA-11): solo administradores, solo lectura
    path('api/admin/ai-quality/', AIQualityView.as_view(), name='ai-quality'),
    # Panel de la pasarela de modelos (IA-12): solo administradores, solo lectura
    path('api/admin/ai-gateway/', GatewayPanelView.as_view(), name='ai-gateway'),
    # Trazas de cada respuesta de la IA (IA-15): solo administradores, solo lectura
    path('api/admin/ai-traces/', TracesView.as_view(), name='ai-traces'),
    path('api/admin/ai-traces/<str:pk>/', TraceView.as_view(), name='ai-trace'),
    # Lo que se midió de cada función de IA, con su línea base: solo administradores, solo lectura
    path('api/admin/metrics/ai-evaluations/', AIEvaluationsView.as_view(), name='ai-evaluations'),
    path('api/reviews/', list_reviews, name='list-reviews'),
    path('', include(router.urls)),
    path('', include(admin_router.urls)),
]

# Serve media files in development (local storage only)
if settings.DEBUG and not settings.USE_S3:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

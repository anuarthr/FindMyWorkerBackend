from math import ceil

from django.contrib import admin
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import Throttled
from .account_limits import login_failures
from .models import User, WorkerProfile, RecommendationLog, PortfolioItem


# Las cuentas demo publican su contraseña en el login del frontend. Aunque la
# cuenta de admin demo sea staff (lo exige el panel de métricas del API), el
# admin de Django queda cerrado para cualquier cuenta demo.
_default_has_permission = admin.site.has_permission


def _has_permission_without_demo(request):
    return _default_has_permission(request) and not getattr(request.user, 'is_demo', False)


admin.site.has_permission = _has_permission_without_demo


class WrongPassword(ValidationError):
    """El correo o la contraseña no valen: lo único que cuenta para el límite."""


class AdminLoginForm(AdminAuthenticationForm):
    """
    La entrada del admin, con el mismo límite de contraseñas equivocadas que la de la API.

    Es también el mismo contador, así que los intentos de las dos puertas se suman. Las
    cuentas demo cuentan aquí como las demás: al admin no entran de todos modos.
    """

    def clean(self):
        if self.errors:  # Falta un campo: no hay contraseña que comprobar.
            return super().clean()
        try:
            with login_failures.counting(self.cleaned_data['username'], failure=WrongPassword):
                return super().clean()
        except Throttled as exc:
            raise ValidationError(
                _('Hubo demasiados intentos seguidos. Vuelve a intentarlo en %(minutes)d min.'),
                code='too_many_attempts',
                params={'minutes': ceil(exc.wait / 60)},
            )

    def get_invalid_login_error(self):
        # Quien no es staff ve el mismo aviso aunque acierte su contraseña, pero ese lo da
        # confirm_login_allowed() y no cuenta.
        return WrongPassword(super().get_invalid_login_error())


admin.site.login_form = AdminLoginForm


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Admin interface for User model."""

    list_display = ['id', 'email', 'role', 'is_active', 'is_staff', 'is_demo', 'date_joined']
    list_filter = ['role', 'is_active', 'is_staff', 'is_demo', 'date_joined']
    search_fields = ['email', 'first_name', 'last_name']
    readonly_fields = ['date_joined']
    ordering = ['-date_joined']

    fieldsets = (
        ('Account Info', {
            'fields': ('email', 'password', 'role')
        }),
        ('Personal Info', {
            'fields': ('first_name', 'last_name', 'avatar')
        }),
        ('Permissions', {
            'fields': ('is_active', 'is_staff', 'is_superuser', 'is_demo')
        }),
        ('Timestamps', {
            'fields': ('date_joined',)
        }),
    )


@admin.register(WorkerProfile)
class WorkerProfileAdmin(admin.ModelAdmin):
    """Admin interface for WorkerProfile model."""
    
    list_display = [
        'id', 'user', 'profession', 'years_experience',
        'hourly_rate', 'is_verified', 'average_rating'
    ]
    list_filter = ['profession', 'is_verified', 'years_experience']
    search_fields = ['user__email', 'user__first_name', 'user__last_name', 'bio']
    readonly_fields = ['average_rating']
    
    fieldsets = (
        ('Worker Info', {
            'fields': ('user', 'profession', 'bio')
        }),
        ('Experience & Rates', {
            'fields': ('years_experience', 'hourly_rate')
        }),
        ('Location', {
            'fields': ('location',)
        }),
        ('Verification & Rating', {
            'fields': ('is_verified', 'average_rating')
        }),
    )


@admin.register(RecommendationLog)
class RecommendationLogAdmin(admin.ModelAdmin):
    """Admin interface for RecommendationLog model."""
    
    list_display = [
        'id', 'user', 'strategy_used', 'results_count',
        'response_time_ms', 'cache_hit', 'created_at'
    ]
    list_filter = ['strategy_used', 'cache_hit', 'created_at']
    search_fields = ['query', 'user__email']
    readonly_fields = ['id', 'created_at']
    ordering = ['-created_at']


@admin.register(PortfolioItem)
class PortfolioItemAdmin(admin.ModelAdmin):
    """Interfaz administrativa para PortfolioItem."""
    
    list_display = [
        'id', 'worker', 'title', 'image_thumbnail', 'created_at'
    ]
    list_filter = ['created_at', 'worker__profession']
    search_fields = [
        'title', 'description',
        'worker__user__email',
        'worker__user__first_name',
        'worker__user__last_name'
    ]
    readonly_fields = ['created_at', 'image_preview']
    ordering = ['-created_at']
    
    fieldsets = (
        (_('Item de Portfolio'), {
            'fields': ('worker', 'title', 'description')
        }),
        (_('Imagen'), {
            'fields': ('image', 'image_preview')
        }),
        (_('Metadatos'), {
            'fields': ('created_at',)
        }),
    )
    
    def image_thumbnail(self, obj):
        """Muestra miniatura pequeña en vista de lista."""
        if obj.image:
            return format_html(
                '<img src="{}" style="max-height: 50px; max-width: 50px; border-radius: 4px;" />',
                obj.image.url
            )
        return '-'
    image_thumbnail.short_description = _('Imagen')
    
    def image_preview(self, obj):
        """Muestra preview más grande en vista de detalle."""
        if obj.image:
            return format_html(
                '<img src="{}" style="max-width: 400px; border-radius: 8px;" />',
                obj.image.url
            )
        return '-'
    image_preview.short_description = _('Vista Previa')

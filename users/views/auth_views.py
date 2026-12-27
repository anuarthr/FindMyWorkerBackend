"""
Authentication views.

Handles user registration, JWT token generation, and password management.
"""
import logging

from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.http import urlsafe_base64_decode
from django.utils.encoding import force_str
from django.utils.translation import gettext_lazy as _

from ..account_limits import login_failures, password_reset_requests
from ..emails import send_password_reset_email
from ..serializers import (
    UserRegistrationSerializer,
    CustomTokenObtainPairSerializer,
    ChangePasswordSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
)
from ..throttles import RegisterThrottle

User = get_user_model()
logger = logging.getLogger(__name__)

PASSWORD_RESET_REQUESTED_MESSAGE = _(
    "Si el email existe, recibirás instrucciones para resetear tu contraseña."
)
PASSWORD_RESET_INVALID_LINK_MESSAGE = _("Token inválido o expirado.")


class RegisterView(generics.CreateAPIView):
    """
    POST /api/auth/register/
    
    Public endpoint for user registration.
    Creates a new user account (CLIENT or WORKER).
    """
    queryset = User.objects.all()
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegisterThrottle]
    serializer_class = UserRegistrationSerializer

    def perform_create(self, serializer):
        user = serializer.save()
        # The login comes next, also for whoever tried it before having an account.
        login_failures.clear(user.email)


class CustomTokenObtainPairView(TokenObtainPairView):
    """
    POST /api/auth/login/
    
    Public endpoint for obtaining JWT access/refresh tokens.
    Extends simple-jwt's default view with custom error messages.
    The serializer limits the wrong passwords of each account.
    """
    serializer_class = CustomTokenObtainPairSerializer


class ChangePasswordView(generics.GenericAPIView):
    """
    POST /api/auth/change-password/
    
    Authenticated endpoint for changing user password.
    Requires current password for security validation.
    Demo accounts (is_demo) get 403: their shared password is public and
    changing it would lock every other visitor out of the demo.
    """
    serializer_class = ChangePasswordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        if request.user.is_demo:
            return Response(
                {"detail": _("Las cuentas de demostración no pueden cambiar la contraseña.")},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        
        return Response({
            "detail": _("Contraseña actualizada exitosamente.")
        }, status=status.HTTP_200_OK)


class PasswordResetRequestView(generics.GenericAPIView):
    """
    POST /api/auth/password-reset/

    Public endpoint. When the email belongs to an active account, emails a
    single-use link: {FRONTEND_URL}/reset-password?uid=...&token=...

    The response is identical whether or not the email exists, and never
    contains the token: only the owner of the inbox can reset the password.
    So is the 429: the email is counted before looking for the account.
    Demo accounts (is_demo) get no email: their password is shared.
    """
    serializer_class = PasswordResetRequestSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_reset'

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        password_reset_requests.take(email)

        for user in User.objects.filter(email__iexact=email, is_active=True, is_demo=False):
            if not user.has_usable_password():
                continue
            try:
                send_password_reset_email(user)
            except Exception:  # noqa: BLE001 - delivery problems must not leak to the requester
                logger.exception("Password reset email could not be sent (user id %s)", user.pk)

        return Response({"detail": PASSWORD_RESET_REQUESTED_MESSAGE}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(generics.GenericAPIView):
    """
    POST /api/auth/password-reset-confirm/

    Public endpoint. Body: uid and token (both from the emailed link),
    new_password and confirm_password.

    The token is checked against the single user the uid points to. It stops
    working once the password changes and expires after
    settings.PASSWORD_RESET_TIMEOUT seconds.
    """
    serializer_class = PasswordResetConfirmSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_reset_confirm'

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = self._get_user(serializer.validated_data['uid'])
        token = serializer.validated_data['token']
        if user is None or not default_token_generator.check_token(user, token):
            return Response(
                {"detail": PASSWORD_RESET_INVALID_LINK_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )

        new_password = serializer.validated_data['new_password']
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as exc:
            return Response({"new_password": list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new_password)
        user.save(update_fields=['password'])
        # Whoever got here after too many wrong passwords can log in with the new one.
        login_failures.clear(user.email)

        return Response({
            "detail": _("Contraseña restablecida exitosamente.")
        }, status=status.HTTP_200_OK)

    @staticmethod
    def _get_user(uid):
        """Return the active user encoded in ``uid``. None if it is not valid or is a demo account."""
        try:
            user_id = force_str(urlsafe_base64_decode(uid))
            return User.objects.get(pk=user_id, is_active=True, is_demo=False)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return None

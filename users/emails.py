"""
Transactional emails for the users app.

Each email is rendered from per-language templates in
users/templates/users/emails/. The language comes from the request
(LocaleMiddleware reads the Accept-Language header the frontend sends);
anything other than English falls back to Spanish.
"""
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

SUPPORTED_LANGUAGES = ('es', 'en')
DEFAULT_LANGUAGE = 'es'

PASSWORD_RESET_SUBJECTS = {
    'es': 'Restablece tu contraseña de FindMyWorker',
    'en': 'Reset your FindMyWorker password',
}


def _current_language() -> str:
    language = (translation.get_language() or DEFAULT_LANGUAGE)[:2].lower()
    return language if language in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def build_password_reset_link(user) -> str:
    """Return the frontend link that lets ``user`` choose a new password."""
    query = urlencode({
        'uid': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': default_token_generator.make_token(user),
    })
    return f"{settings.FRONTEND_URL}/reset-password?{query}"


def send_password_reset_email(user) -> None:
    """
    Send the password reset link to ``user``.

    Raises whatever the email backend raises: the caller decides how to
    handle delivery errors without telling the requester whether the
    account exists.
    """
    language = _current_language()
    context = {
        'first_name': user.first_name,
        'reset_link': build_password_reset_link(user),
        'valid_minutes': max(1, settings.PASSWORD_RESET_TIMEOUT // 60),
    }
    text_body = render_to_string(f'users/emails/password_reset.{language}.txt', context)
    html_body = render_to_string(f'users/emails/password_reset.{language}.html', context)

    message = EmailMultiAlternatives(
        subject=PASSWORD_RESET_SUBJECTS[language],
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    message.attach_alternative(html_body, 'text/html')
    message.send(fail_silently=False)

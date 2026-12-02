from django.contrib.auth.base_user import BaseUserManager
from django.utils.translation import gettext_lazy as _

class CustomUserManager(BaseUserManager):
    @classmethod
    def normalize_email(cls, email):
        """
        Guarda el email entero en minúsculas.

        BaseUserManager solo normaliza el dominio, así que «Ana@x.com» y
        «ana@x.com» acababan siendo dos cuentas distintas.
        """
        return super().normalize_email(email).lower()

    def get_by_natural_key(self, username):
        """
        Busca por email sin distinguir mayúsculas (login, admin, createsuperuser).

        Primero intenta la coincidencia exacta, así las cuentas antiguas que
        guardaron mayúsculas siguen entrando igual. Si hay varias cuentas que
        solo se diferencian en mayúsculas, exige la coincidencia exacta.
        """
        field = self.model.USERNAME_FIELD
        try:
            return self.get(**{field: username})
        except self.model.DoesNotExist:
            matches = list(self.filter(**{f"{field}__iexact": username})[:2])
            if len(matches) == 1:
                return matches[0]
            raise

    def create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError(_('Email is required'))
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save()
        return user

    def create_superuser(self, email, password, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('role', 'ADMIN')

        if extra_fields.get('is_staff') is not True:
            raise ValueError(_('Superuser debe tener is_staff=True.'))
        return self.create_user(email, password, **extra_fields)

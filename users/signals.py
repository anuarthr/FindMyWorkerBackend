from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from .models import WorkerProfile
# Solo la clave del modelo: importar el motor cargaría scikit-learn en todos los procesos.
from .services.recommendation_cache import MODEL_CACHE_KEY
from .services.dashboard_service import DashboardService
from django.core.cache import cache
import logging

User = get_user_model()
logger = logging.getLogger(__name__)


@receiver(post_save, sender=User)
def create_worker_profile(sender, instance, created, **kwargs):
    """
    Crea automáticamente un WorkerProfile cuando se registra un usuario con rol WORKER.
    """
    if created and instance.role == 'WORKER':
        WorkerProfile.objects.create(user=instance)
        logger.info(f"WorkerProfile creado automáticamente para usuario {instance.pk}")


@receiver(post_save, sender=User)
def invalidate_dashboard_cache_on_user_change(sender, instance, created, **kwargs):
    """
    Invalida el caché del dashboard administrativo cuando se crea o actualiza un usuario.
    
    Esto garantiza que las métricas de usuarios (total, por rol, crecimiento)
    se mantengan actualizadas en el dashboard.
    """
    DashboardService.invalidate_cache()
    if created:
        logger.info(f"Dashboard cache invalidated: new user {instance.pk} created")


@receiver(post_save, sender=WorkerProfile)
def invalidate_recommendation_cache(sender, instance, **kwargs):
    """
    Invalida el cache del modelo de recomendación cuando se actualiza un WorkerProfile.
    
    Esto fuerza el reentrenamiento del modelo TF-IDF en la próxima query,
    asegurando que los cambios en biografías y skills se reflejen en las recomendaciones.
    
    El cache se invalida siempre que se actualiza un perfil de trabajador
    (enfoque conservador para garantizar datos frescos).
    """
    # Solo invalidar en updates, no en creación
    if not kwargs.get('created', False):
        try:
            cache.delete(MODEL_CACHE_KEY)
            cache.delete('recommendation_model_metadata')
            logger.info(
                f"Cache de recomendación invalidado por actualización del usuario {instance.user_id}"
            )
        except Exception as e:
            # Redis might not be running, log but don't fail
            logger.warning(
                f"No se pudo invalidar cache (Redis no disponible): {e}"
            )
        
        # Nota: El modelo se reentrenará automáticamente en la próxima query o cuando la
        # web pregunte por la salud del buscador, que es lo que hace al abrirlo.
        # También puede reentrenarse a mano con: python manage.py train_recommendation_model


@receiver(post_save, sender=WorkerProfile)
def invalidate_dashboard_cache_on_worker_change(sender, instance, **kwargs):
    """
    Invalida el caché del dashboard cuando se crea o actualiza un WorkerProfile.
    
    Esto garantiza que las estadísticas de profesiones más demandadas
    se mantengan actualizadas en el dashboard.
    """
    DashboardService.invalidate_cache()
    if kwargs.get('created', False):
        logger.info(f"Dashboard cache invalidated: new worker profile for user {instance.user_id}")


@receiver(pre_save, sender=User)
def remember_password_change(sender, instance, update_fields=None, **kwargs):
    """Marca el usuario si este guardado cambia el hash de su contraseña."""
    instance._password_changed = False
    if not instance.pk:
        return
    if update_fields is not None and 'password' not in update_fields:
        return
    previous = sender.objects.filter(pk=instance.pk).values_list('password', flat=True).first()
    instance._password_changed = previous is not None and previous != instance.password


@receiver(post_save, sender=User)
def revoke_sessions_on_password_change(sender, instance, created, **kwargs):
    """
    Al cambiar la contraseña (cambio, recuperación o desde el admin), los refresh
    tokens emitidos antes van a la lista negra: ninguna sesión abierta puede
    renovarse, incluida la de quien robó un token. Los access tokens ya emitidos
    siguen valiendo hasta que caducan (60 minutos).
    """
    if created or not getattr(instance, '_password_changed', False):
        return
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    pending = OutstandingToken.objects.filter(user=instance, blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=token) for token in pending],
        ignore_conflicts=True,
    )
    instance._password_changed = False

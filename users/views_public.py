from rest_framework import viewsets, filters
from django_filters.rest_framework import DjangoFilterBackend
from django.contrib.gis.geos import Point
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.measure import D

from .models import WorkerProfile
from .serializers import WorkerProfileSerializer
from .filters import WorkerFilter, WorkerSearchFilter

class WorkerDiscoveryViewSet(viewsets.ReadOnlyModelViewSet):
    # Catálogo público: todos los trabajadores de cuentas activas.
    # Regla de negocio: los NO verificados no se excluyen, aparecen al final
    # (ordenamiento por defecto -is_verified). select_related evita N+1 al
    # serializar el usuario anidado. Solo cuentas con rol WORKER: un perfil
    # creado por error para otro rol no debe aparecer como trabajador.
    #
    # Con ?search= tampoco manda porcentaje de coincidencia: el único es el de la
    # búsqueda (WorkerRecommendationView). Ese número suma la cercanía, y las dos
    # pantallas no conocen la misma ubicación: el inicio del cliente manda una por su
    # cuenta (la guardada, la del GPS o la de Santa Marta) y el buscador, solo la que el
    # cliente elige. Con un porcentaje también aquí, la misma persona saldría con dos
    # números (tests/test_match_percentage.py).
    queryset = (
        WorkerProfile.objects
        .filter(user__is_active=True, user__role='WORKER')
        .select_related('user')
    )
    serializer_class = WorkerProfileSerializer

    filter_backends = [
        DjangoFilterBackend,    # Maneja min_price, max_price, min_rating
        WorkerSearchFilter,     # Maneja ?search= (Nombre, oficio y biografía)
        filters.OrderingFilter  # Maneja ?ordering= (Precio/Rating)
    ]

    # Conectamos tu clase de filtros personalizada
    filterset_class = WorkerFilter

    # Campos para búsqueda de texto (?search=). El oficio no está aquí porque la base
    # guarda su código en inglés (PLUMBER): WorkerSearchFilter lo busca por sus nombres.
    search_fields = ['user__first_name', 'user__last_name', 'bio']

    # Campos permitidos para ordenamiento (?ordering=)
    ordering_fields = ['hourly_rate', 'average_rating']

    def get_queryset(self):
        """
        Combina filtrado geoespacial manual con los filtros automáticos de DRF.

        Orden por defecto: verificados primero (-is_verified), luego el criterio
        secundario (cercanía o rating). Si el cliente pide ?ordering= explícito,
        el OrderingFilter de DRF tiene prioridad.
        """
        qs = super().get_queryset()

        lat = self.request.query_params.get('lat')
        lng = self.request.query_params.get('lng')
        radius = self.request.query_params.get('radius', 10)

        # Detectamos si el usuario pidió un orden específico (ej: precio)
        user_ordering = self.request.query_params.get('ordering')

        if lat and lng:
            try:
                user_location = Point(float(lng), float(lat), srid=4326)

                # Anotamos la distancia y filtramos el radio
                qs = qs.annotate(
                    distance=Distance('public_location', user_location)
                ).filter(distance__lte=D(km=float(radius)))

                # Solo ordenamos manualmente si el usuario NO pidió otro orden,
                # para no anular al OrderingFilter.
                if not user_ordering:
                    qs = qs.order_by('-is_verified', 'distance')

            except (ValueError, TypeError):
                # Si las coordenadas son basura, ignoramos la parte geoespacial
                pass

        # Sin coordenadas ni orden explícito: verificados primero, luego rating
        elif not user_ordering:
            qs = qs.order_by('-is_verified', '-average_rating')

        return qs

    def filter_queryset(self, queryset):
        """
        Quienes empatan salen siempre en el mismo orden. Sin un desempate la base los puede
        devolver distinto en cada consulta, y la página 2 repetiría a alguien de la 1 y se
        saltaría a otro.
        """
        queryset = super().filter_queryset(queryset)
        return queryset.order_by(*queryset.query.order_by, 'pk')

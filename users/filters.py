import django_filters
from django.db.models import CharField, Q, TextField, Transform
from rest_framework.filters import SearchFilter

from .models import WorkerProfile
from .services.trade_detection import CONNECTORS
from .services.trade_names import trades_named


@CharField.register_lookup
@TextField.register_lookup
class Unaccented(Transform):
    """
    Un texto sin tildes, diéresis ni eñes: last_name__unaccented__icontains='penaranda'
    encuentra a «Peñaranda». Lo que se busca pasa por el mismo cambio (bilateral), así que
    con la eñe también.

    TRANSLATE viene con PostgreSQL y cambia letra por letra. La extensión unaccent haría lo
    mismo, pero hay que instalarla en la base.
    """
    lookup_name = 'unaccented'
    function = 'TRANSLATE'
    template = "%(function)s(%(expressions)s, 'áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN')"
    bilateral = True


class WorkerSearchFilter(SearchFilter):
    """
    ?search= de la lista de trabajadores. Cada palabra tiene que nombrar el oficio de la
    persona (services/trade_names.py) o estar en uno de los search_fields de la vista, con
    tildes o sin ellas.
    """

    def get_search_terms(self, request):
        # En «un plomero», «un» no tiene por qué salir en la biografía.
        terms = super().get_search_terms(request)
        return [term for term in terms if term.lower() not in CONNECTORS] or terms

    def filter_queryset(self, request, queryset, view):
        conditions = []
        for term in self.get_search_terms(request):
            matches = Q(profession__in=trades_named(term))
            for field in self.get_search_fields(view, request):
                matches |= Q(**{f'{field}__unaccented__icontains': term})
            conditions.append(matches)
        return queryset.filter(*conditions)


class WorkerFilter(django_filters.FilterSet):
    min_price = django_filters.NumberFilter(field_name='hourly_rate', lookup_expr='gte') #>=
    max_price = django_filters.NumberFilter(field_name='hourly_rate', lookup_expr='lte') #<=
    
    min_rating = django_filters.NumberFilter(field_name='average_rating', lookup_expr='gte')
    
    profession = django_filters.CharFilter(field_name='profession', lookup_expr='icontains')

    class Meta:
        model = WorkerProfile
        fields = ['profession', 'is_verified']

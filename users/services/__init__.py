"""
Services Module for FindMyWorker Backend

Este módulo contiene la lógica de negocio relacionada con:
- Sistema de recomendación semántica (TF-IDF)
- Procesamiento de lenguaje natural (NLP)
- Estrategias de matching (A/B/C testing)
"""

"""
Business logic services for users app.

Services handle complex business logic separate from views:
    - RecommendationEngine: ML-powered worker search
    - RecommendationPresenter: Response formatting
"""

from .recommendation_presenter import RecommendationPresenter

__all__ = [
    'RecommendationEngine',
    'RecommendationPresenter',
]


def __getattr__(name):
    # El motor importa scikit-learn, que casi duplica lo que tarda en arrancar un
    # proceso de Django. Este paquete se carga en todos (users.signals lo importa),
    # así que el motor se importa la primera vez que alguien lo pide.
    if name == 'RecommendationEngine':
        from .recommendation_engine import RecommendationEngine

        globals()['RecommendationEngine'] = RecommendationEngine
        return RecommendationEngine
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')

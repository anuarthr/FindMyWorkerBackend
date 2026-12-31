import re
import logging
import time
from typing import List, Dict, Tuple, Optional
from decimal import Decimal

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from django.core.cache import cache
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db.models import Q
from django.utils.translation import gettext
import joblib

from users.models import WorkerProfile
from users.services import recommendation_cache, trade_detection
from users.services.spelling import SpellingCorrector
from users.services.text_normalization import index_tokens, readable, singularize, words_by_root

logger = logging.getLogger(__name__)


class RecommendationEngine:
    """
    Motor de recomendación semántica con TF-IDF y estrategias híbridas.
    Soporta búsquedas en INGLÉS y ESPAÑOL automáticamente.
    
    Attributes:
        cache_ttl (int): Tiempo de vida del cache en segundos (default: 24h)
        vectorizer (TfidfVectorizer): Vectorizador TF-IDF entrenado
        tfidf_matrix (np.ndarray): Matriz TF-IDF de todos los trabajadores
        worker_ids (List[str]): Lista de IDs de trabajadores en orden de la matriz
    
    Examples:
        >>> engine = RecommendationEngine()
        
        # Búsqueda en español
        >>> results = engine.get_recommendations(
        ...     query="Plomero urgente para reparar fuga",
        ...     strategy='hybrid',
        ...     top_n=5
        ... )
        
        # Búsqueda en inglés
        >>> results = engine.get_recommendations(
        ...     query="Need electrician to install solar panels",
        ...     strategy='hybrid',
        ...     top_n=5
        ... )
    """
    
    # Stopwords personalizadas del dominio (además de las NLTK estándar)
    # ESPAÑOL
    DOMAIN_STOPWORDS_ES = {
        # Genéricas del dominio
        'trabajo', 'servicio', 'experiencia', 'años', 'profesional',
        'atención', 'calidad', 'garantía', 'cliente', 'ofrezco',
        'brindo', 'realizo', 'hacer', 'ofrecer', 'brindar',
        
        # Verbos ultra-comunes
        'tengo', 'soy', 'estoy', 'puedo', 'hago',
        
        # Pronombres y artículos
        'mi', 'mis', 'yo', 'nosotros', 'nuestro', 'nuestra',
        
        # Términos de relleno
        'cuenta', 'dispone', 'además', 'también'
    }
    
    # INGLÉS
    DOMAIN_STOPWORDS_EN = {
        # Genéricas del dominio
        'work', 'service', 'experience', 'years', 'professional',
        'attention', 'quality', 'warranty', 'customer', 'client',
        'offer', 'provide', 'perform', 'doing', 'making',
        
        # Verbos ultra-comunes
        'have', 'has', 'had', 'am', 'is', 'are', 'can', 'could',
        'will', 'would', 'do', 'does', 'did', 'make', 'makes',
        
        # Pronombres y artículos
        'my', 'mine', 'our', 'ours', 'we', 'us',
        
        # Términos de relleno
        'also', 'available', 'additionally', 'furthermore'
    }
    
    # Palabras de petición ultra-comunes en queries (no aportan a la relevancia).
    REQUEST_STOPWORDS = {
        'necesito', 'necesitamos', 'busco', 'buscamos', 'buscando', 'quiero',
        'queremos', 'requiero', 'requerimos', 'solicito', 'ocupo', 'ando',
        'trabajador', 'trabajadora', 'persona', 'alguien', 'casa', 'hogar',
        'need', 'want', 'looking', 'searching', 'someone', 'person', 'worker',
    }

    # Stopwords gramaticales estándar (español). Sin ellas, términos vacíos como
    # "que", "lo", "por", "un", "muy" dejan de inflar la similitud TF-IDF.
    STANDARD_STOPWORDS_ES = {
        'de', 'la', 'que', 'el', 'en', 'y', 'a', 'los', 'del', 'se', 'las',
        'por', 'un', 'para', 'con', 'una', 'su', 'al', 'lo', 'como', 'más',
        'pero', 'sus', 'le', 'ya', 'o', 'porque', 'esta', 'entre', 'cuando',
        'sin', 'sobre', 'me', 'hasta', 'donde', 'quien', 'desde', 'nos',
        'uno', 'les', 'ni', 'ese', 'eso', 'ante', 'ellos', 'esto', 'mí',
        'antes', 'unos', 'yo', 'otro', 'otra', 'él', 'esa', 'esos', 'esas',
        'ella', 'estas', 'algo', 'mi', 'mis', 'tú', 'te', 'ti', 'tu', 'tus',
        'muy', 'sea', 'si', 'sí', 'ha', 'han', 'he', 'fue', 'era', 'este',
        'estos', 'es', 'un', 'una', 'del', 'que',
    }

    # Stopwords gramaticales estándar (inglés).
    STANDARD_STOPWORDS_EN = {
        'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'by', 'from', 'as', 'this', 'that', 'these', 'those',
        'it', 'its', 'be', 'been', 'being', 'who', 'whom', 'which', 'what',
        'so', 'than', 'too', 'very', 'just', 'about', 'into', 'over', 'i',
        'you', 'he', 'she', 'they', 'we', 'me', 'him', 'her', 'them',
    }

    # Combinar todas las stopwords (dominio + petición + gramaticales)
    DOMAIN_STOPWORDS = (
        DOMAIN_STOPWORDS_ES | DOMAIN_STOPWORDS_EN
        | REQUEST_STOPWORDS | STANDARD_STOPWORDS_ES | STANDARD_STOPWORDS_EN
    )
    
    # Sinónimos para expansión de queries (mejora recall)
    # ESPAÑOL
    SYNONYMS_ES = {
        'plomero': ['fontanero', 'gasfiter', 'tubero', 'plomería', 'tuberías'],
        'electricista': ['eléctrico', 'luz', 'cableado', 'instalación eléctrica'],
        'albañil': ['construcción', 'mampostería', 'obra', 'maestro de obra'],
        'pintor': ['pintura', 'barnizado', 'decoración'],
        'carpintero': ['carpintería', 'madera', 'muebles'],
        'jardinero': ['jardinería', 'plantas', 'jardines', 'paisajismo'],
        'mecánico': ['mecánica', 'motor', 'auto', 'coche', 'vehículo'],

        # Verbos de acción que implican una profesión (el usuario suele escribir
        # el verbo, no el oficio: "pintar mi casa" -> pintor).
        'pintar': ['pintor', 'pintura'],
        'construir': ['albañil', 'construcción'],
        'cablear': ['electricista', 'cableado'],

        # Tipos de problemas
        'fuga': ['goteo', 'filtración', 'derrame', 'pérdida'],
        'roto': ['quebrado', 'dañado', 'averiado', 'rompió'],
        'urgente': ['emergencia', 'rápido', 'inmediato', 'ya'],
        'reparar': ['arreglar', 'componer', 'solucionar', 'reparación'],
        
        # Lugares
        'baño': ['sanitario', 'wc', 'toilet', 'inodoro'],
        'cocina': ['cocineta', 'estufa'],
        'techo': ['tejado', 'azotea', 'cubierta'],
    }
    
    # INGLÉS
    SYNONYMS_EN = {
        'plumber': ['plumbing', 'pipes', 'pipework', 'drainage', 'waterworks'],
        'electrician': ['electrical', 'electric', 'wiring', 'power', 'electricity'],
        'mason': ['masonry', 'bricklayer', 'construction', 'builder'],
        'painter': ['painting', 'decorator', 'decoration'],
        'carpenter': ['carpentry', 'woodwork', 'joinery', 'furniture'],
        'gardener': ['gardening', 'landscaping', 'plants', 'lawn'],
        'mechanic': ['mechanical', 'auto', 'car', 'vehicle', 'engine'],
        
        # Tipos de problemas
        'leak': ['leaking', 'drip', 'seepage', 'water damage'],
        'broken': ['damaged', 'faulty', 'malfunctioning', 'not working'],
        'urgent': ['emergency', 'asap', 'immediate', 'quick', 'fast'],
        'repair': ['fix', 'fixing', 'mend', 'restore', 'service'],
        'install': ['installation', 'setup', 'mount', 'fit'],
        
        # Lugares
        'bathroom': ['toilet', 'wc', 'restroom', 'lavatory'],
        'kitchen': ['cooking area', 'galley'],
        'roof': ['roofing', 'ceiling', 'overhead'],
        'wall': ['walls', 'partition'],
        'floor': ['flooring', 'ground'],
    }
    
    # Combinar sinónimos de ambos idiomas
    SYNONYMS = {**SYNONYMS_ES, **SYNONYMS_EN}

    # Pesos para estrategia híbrida (deben sumar 1.0).
    # Cuando la query menciona un oficio, la coincidencia de categoría pesa fuerte
    # para que un pintor gane una búsqueda de pintura por encima de la semántica.
    HYBRID_WEIGHTS = {
        'tfidf_score': 0.4,        # 40% similitud semántica
        'profession_match': 0.3,   # 30% coincidencia de oficio/categoría
        'rating_boost': 0.2,       # 20% rating del trabajador
        'proximity_boost': 0.1,    # 10% cercanía geográfica
    }
    # Si la query no menciona un oficio, el peso de categoría se reparte de vuelta
    # al esquema original (semántica/rating/proximidad) para no bajar los scores.
    HYBRID_WEIGHTS_NO_PROFESSION = {
        'tfidf_score': 0.5,
        'profession_match': 0.0,
        'rating_boost': 0.3,
        'proximity_boost': 0.2,
    }
    
    # Configuración de TF-IDF
    TFIDF_CONFIG = {
        'ngram_range': (1, 2),      # Unigramas y bigramas
        'max_features': 1000,        # Límite de features para eficiencia
        'min_df': 1,                 # Frecuencia mínima en documentos
        'max_df': 0.8,               # Máximo 80% de documentos (evita términos ultra-comunes)
        'sublinear_tf': True,        # Escala logarítmica para TF
        # Cada palabra cuenta por su raíz: «neveras» y «nevera» -> «never»,
        # «instalar» e «instalación» -> «instal». Las tildes no las quita el
        # vectorizador sino root(), en users/services/text_normalization.py.
        'tokenizer': index_tokens,
        'token_pattern': None,
        'strip_accents': None,
        'lowercase': True,
    }

    # Clave del modelo en la caché. Vive en recommendation_cache.py (allí está cuándo
    # cambiarla) para que las señales la usen sin importar el motor.
    MODEL_CACHE_KEY = recommendation_cache.MODEL_CACHE_KEY
    
    def __init__(self, cache_ttl: int = 86400):
        """
        Inicializa el motor de recomendación.
        
        Args:
            cache_ttl: Tiempo de vida del cache en segundos (default: 24h)
        """
        self.cache_ttl = cache_ttl
        self.vectorizer = None
        self.tfidf_matrix = None
        self.worker_ids = []
        self.spelling = None  # SpellingCorrector con el vocabulario del corpus
        
        # Intentar cargar modelo desde cache
        self._load_from_cache()
    
    def _load_from_cache(self) -> bool:
        """
        Carga el modelo TF-IDF desde Redis cache.
        
        Returns:
            True si se cargó exitosamente, False si no existe en cache
        """
        try:
            cached_data = cache.get(self.MODEL_CACHE_KEY)
            if cached_data:
                self.vectorizer = cached_data['vectorizer']
                self.tfidf_matrix = cached_data['tfidf_matrix']
                self.worker_ids = cached_data['worker_ids']
                self.spelling = cached_data.get('spelling')
                logger.info("Modelo TF-IDF cargado desde cache exitosamente")
                return True
        except Exception as e:
            logger.warning(f"No se pudo cargar modelo desde cache: {e}")
        return False
    
    def _save_to_cache(self) -> None:
        """Guarda el modelo TF-IDF en Redis cache."""
        try:
            cache_data = {
                'vectorizer': self.vectorizer,
                'tfidf_matrix': self.tfidf_matrix,
                'worker_ids': self.worker_ids,
                'spelling': self.spelling,
            }
            cache.set(self.MODEL_CACHE_KEY, cache_data, self.cache_ttl)
            logger.info(f"Modelo TF-IDF guardado en cache (TTL: {self.cache_ttl}s)")
        except Exception as e:
            logger.error(f"Error al guardar modelo en cache: {e}")
    
    def expand_synonyms(self, text: str) -> str:
        """
        Expande la query con sinónimos para mejorar recall.
        
        Args:
            text: Texto original
            
        Returns:
            Texto con sinónimos agregados
            
        Examples:
            >>> engine.expand_synonyms("plomero urgente")
            "plomero urgente fontanero gasfiter emergencia rápido"
        """
        words = text.lower().split()
        expanded = [text]  # Mantener texto original
        
        for word in words:
            if word in self.SYNONYMS:
                expanded.extend(self.SYNONYMS[word])
        
        return ' '.join(expanded)
    
    def preprocess_text(self, text: str) -> str:
        """
        Preprocesa texto: limpieza, normalización y expansión de sinónimos.
        Soporta INGLÉS y ESPAÑOL.
        
        Steps:
            1. Convertir a minúsculas
            2. Remover caracteres especiales (mantiene letras en inglés y español)
            3. Expandir sinónimos (ambos idiomas)
            4. Remover stopwords personalizadas (ambos idiomas)
            5. Pasar cada palabra a singular («neveras» -> «nevera») y volver a
               quitar las stopwords que salen de ahí («servicios» -> «servicio»)
            6. Remover espacios múltiples

        Las palabras siguen enteras: el vectorizador saca después su raíz
        (TFIDF_CONFIG['tokenizer']).
        
        Args:
            text: Texto a preprocesar (inglés o español)
            
        Returns:
            Texto limpio y normalizado
            
        Examples:
            >>> engine.preprocess_text("Need plumber ASAP")
            "need plumber asap plumbing pipes emergency quick fast"
            >>> engine.preprocess_text("Necesito plomero urgente")
            "necesito plomero urgente fontanero gasfiter emergencia rápido"
        """
        if not text:
            return ""
        
        # Convertir a minúsculas
        text = text.lower()
        
        # Remover caracteres especiales, mantener letras (inglés + español), números y espacios
        text = re.sub(r'[^a-záéíóúñü\s]', ' ', text)
        
        # Expandir sinónimos ANTES de remover stopwords (soporta ambos idiomas)
        text = self.expand_synonyms(text)
        
        # Remover stopwords personalizadas (español e inglés)
        words = text.split()
        words = [w for w in words if w not in self.DOMAIN_STOPWORDS]

        # Plural -> singular, para que «nevera» case con «neveras». Antes se quitan las
        # stopwords en plural («ellos» no es el plural de una palabra) y después las
        # que el singular deja a la vista («servicios» -> «servicio»).
        words = [singularize(w) for w in words]
        words = [w for w in words if w not in self.DOMAIN_STOPWORDS]
        text = ' '.join(words)
        
        # Remover espacios múltiples
        text = re.sub(r'\s+', ' ', text).strip()
        
        return text

    def correct_spelling(self, query: str) -> Tuple[str, Dict[str, str]]:
        """
        La consulta con sus faltas de ortografía corregidas con el vocabulario del
        corpus (users/services/spelling.py), en minúsculas y solo con letras. Sin
        modelo entrenado la devuelve como está.

        Returns:
            (consulta corregida, {palabra escrita: corrección})
        """
        if self.spelling is None:
            return query, {}
        return self.spelling.correct(query)

    def preprocess_query(self, query: str) -> Tuple[str, Dict[str, str]]:
        """
        Prepara una consulta para buscar: corrige sus faltas de ortografía
        (correct_spelling) y la pasa por preprocess_text.

        Returns:
            (consulta preprocesada, {palabra escrita: corrección})

        Examples:
            >>> engine.preprocess_query("Electrisista urgente")
            ("electricista urgente eléctrico luz cableado instalación eléctrica "
             "emergencia rápido inmediato", {"electrisista": "electricista"})
        """
        corrected, corrections = self.correct_spelling(query)
        return self.preprocess_text(corrected), corrections

    def _spelling_vocabulary(self) -> set:
        """Palabras del motor que el corrector conoce aunque no salgan en el corpus."""
        words = set()
        for word, synonyms in self.SYNONYMS.items():
            words.add(word)
            for synonym in synonyms:
                words.update(synonym.split())
        words.update(trade_detection.vocabulary())
        return words
    
    def train_model(self, force_retrain: bool = False) -> Dict[str, any]:
        """
        Entrena el modelo TF-IDF con todos los trabajadores activos.
        
        Args:
            force_retrain: Si True, reentrenar aunque exista en cache
            
        Returns:
            Diccionario con métricas del entrenamiento
        """
        start_time = time.time()
        
        # Verificar si ya existe modelo en cache
        if not force_retrain and self.vectorizer is not None:
            logger.info("Modelo ya entrenado, usando cache")
            return {
                'status': 'cached',
                'workers_count': len(self.worker_ids),
                'training_time_ms': 0
            }
        
        # Hard filter (regla de negocio HU2 §4): solo trabajadores activos y
        # verificados entran al corpus. Además requieren bio no vacía para TF-IDF.
        workers = WorkerProfile.objects.filter(
            user__is_active=True,
            user__role='WORKER',
            is_verified=True,
        ).exclude(
            Q(bio='') | Q(bio__isnull=True)
        ).select_related('user')
        
        if workers.count() == 0:
            raise ValueError(gettext("No hay trabajadores con biografía para entrenar el modelo"))
        
        # Preparar corpus
        corpus = []
        worker_ids = []
        
        for worker in workers:
            # Combinar bio + profession para contexto más rico
            profession_text = worker.get_profession_display()
            full_text = f"{worker.bio} {profession_text}"
            processed_text = self.preprocess_text(full_text)
            
            if processed_text:  # Solo agregar si quedó texto después de preprocesamiento
                corpus.append(processed_text)
                worker_ids.append(str(worker.id))
        
        if len(corpus) == 0:
            raise ValueError(gettext("Corpus vacío después de preprocesamiento"))
        
        # Entrenar TF-IDF
        tfidf_config = dict(self.TFIDF_CONFIG)
        # En corpus diminutos, un max_df fraccional puede descartar TODOS los
        # términos (1 doc -> max_df=0.8 -> 0 docs permitidos < min_df=1, lo que
        # hace fallar a scikit-learn). Lo relajamos para esos casos.
        if len(corpus) < 3:
            tfidf_config['max_df'] = 1.0
        self.vectorizer = TfidfVectorizer(**tfidf_config)
        self.tfidf_matrix = self.vectorizer.fit_transform(corpus)
        self.worker_ids = worker_ids
        self.spelling = SpellingCorrector(
            corpus,
            extra_words=self._spelling_vocabulary(),
            stopwords=self.DOMAIN_STOPWORDS,
        )
        
        # Guardar en cache
        self._save_to_cache()
        
        training_time = (time.time() - start_time) * 1000  # ms
        
        metrics = {
            'status': 'trained',
            'workers_count': len(worker_ids),
            'vocabulary_size': len(self.vectorizer.vocabulary_),
            'matrix_shape': self.tfidf_matrix.shape,
            'training_time_ms': round(training_time, 2)
        }
        
        logger.info(f"Modelo TF-IDF entrenado: {metrics}")
        return metrics
    
    def get_recommendations(
        self,
        query: str,
        strategy: str = 'tfidf',
        top_n: int = 5,
        filters: Optional[Dict] = None
    ) -> List[Dict]:
        """
        Obtiene recomendaciones de trabajadores basadas en la query.
        
        Args:
            query: Texto de búsqueda del usuario
            strategy: Estrategia de ranking ('tfidf', 'fallback', 'hybrid')
            top_n: Número de recomendaciones a retornar
            filters: Filtros adicionales:
                - min_rating: Rating mínimo (Decimal)
                - max_distance_km: Distancia máxima en km (float)
                - latitude: Latitud del usuario (float)
                - longitude: Longitud del usuario (float)
                - profession: Filtrar por profesión específica (str)
        
        Returns:
            Lista de diccionarios con trabajadores recomendados y scores
        """
        start_time = time.time()
        filters = filters or {}
        
        # Validar que el modelo esté entrenado
        if self.vectorizer is None:
            logger.warning("Modelo no entrenado, entrenando ahora...")
            self.train_model()
        
        # Corregir faltas y preprocesar query
        corrected_query, _ = self.correct_spelling(query)
        processed_query = self.preprocess_text(corrected_query)
        if not processed_query:
            logger.warning(f"Query vacía después de preprocesamiento: '{query}'")
            return []
        
        # Ejecutar estrategia correspondiente. El oficio se busca en lo que escribió
        # la persona, ya corregido: los sinónimos de la consulta preprocesada son
        # para TF-IDF («baño» trae «sanitario», que es de plomero).
        if strategy == 'tfidf':
            results = self._strategy_tfidf(processed_query, top_n, filters)
        elif strategy == 'fallback':
            results = self._strategy_fallback(
                processed_query, top_n, filters, self._detect_profession(corrected_query)
            )
        elif strategy == 'hybrid':
            results = self._strategy_hybrid(
                processed_query, top_n, filters, self._detect_profession(corrected_query)
            )
        else:
            raise ValueError(f"Estrategia no válida: {strategy}")
        
        # Agregar timing
        elapsed_ms = (time.time() - start_time) * 1000
        for result in results:
            result['query_time_ms'] = round(elapsed_ms, 2)
        
        return results
    
    def _similarities(self, processed_query: str) -> np.ndarray:
        """Similitud coseno de la consulta con cada trabajador, en el orden de worker_ids."""
        query_vector = self.vectorizer.transform([processed_query])
        return cosine_similarity(query_vector, self.tfidf_matrix)[0]
    
    def _strategy_tfidf(
        self,
        processed_query: str,
        top_n: int,
        filters: Dict
    ) -> List[Dict]:
        """
        Estrategia A: Ranking puro por similitud TF-IDF.
        """
        similarities = self._similarities(processed_query)
        
        # Obtener top N índices
        top_indices = similarities.argsort()[-top_n*3:][::-1]  # 3x para filtrado posterior
        
        # Obtener trabajadores
        candidate_ids = [self.worker_ids[i] for i in top_indices if similarities[i] > 0]
        workers = WorkerProfile.objects.filter(
            id__in=candidate_ids
        ).select_related('user')
        
        # Aplicar filtros
        workers = self._apply_filters(workers, filters)

        # La base devuelve los candidatos en cualquier orden: hay que ordenarlos
        # por similitud (candidate_ids ya va de mayor a menor) antes de recortar,
        # o el top_n sería un subconjunto arbitrario y desordenado.
        by_id = {str(worker.id): worker for worker in workers}
        ranked = [by_id[worker_id] for worker_id in candidate_ids if worker_id in by_id]

        # Construir resultados con explicabilidad
        results = []
        for worker in ranked[:top_n]:
            idx = self.worker_ids.index(str(worker.id))
            similarity = float(similarities[idx])
            
            result = {
                'worker': worker,
                'score': similarity,
                'relevance_percentage': round(similarity * 100, 1),
                'strategy': 'tfidf',
                'explanation': self._explain_tfidf(processed_query, worker, similarity)
            }
            results.append(result)
        
        return results
    
    def _strategy_fallback(
        self,
        processed_query: str,
        top_n: int,
        filters: Dict,
        profession_filter: Optional[str] = None,
    ) -> List[Dict]:
        """
        Estrategia B: Geolocalización + Rating (sin ML). Con el oficio que pide la
        consulta (_detect_profession), solo trabajadores de ese oficio.
        """
        workers = WorkerProfile.objects.filter(user__is_active=True)
        
        if profession_filter:
            workers = workers.filter(profession=profession_filter)
        
        # Aplicar filtros
        workers = self._apply_filters(workers, filters)
        
        # Ordenar por rating (descendente)
        workers = workers.order_by('-average_rating', '-years_experience')[:top_n]
        
        results = []
        for worker in workers:
            # Score basado en rating normalizado
            score = float(worker.average_rating) / 5.0  # Normalizar a 0-1
            
            result = {
                'worker': worker,
                'score': score,
                'relevance_percentage': round(score * 100, 1),
                'strategy': 'fallback',
                'explanation': {
                    'method': 'Geolocalización + Rating',
                    'rating': float(worker.average_rating),
                    'years_experience': worker.years_experience,
                }
            }
            results.append(result)
        
        return results
    
    def _strategy_hybrid(
        self,
        processed_query: str,
        top_n: int,
        filters: Dict,
        detected_profession: Optional[str] = None,
    ) -> List[Dict]:
        """
        Estrategia C: Score híbrido combinado (similitud, oficio, rating y proximidad).

        Compiten los trabajadores que encuentra TF-IDF y, si la consulta pide un
        oficio, también los demás de ese oficio. Los pesos son HYBRID_WEIGHTS con
        oficio y HYBRID_WEIGHTS_NO_PROFESSION sin él.
        """
        # Obtener candidatos por TF-IDF
        candidates = self._strategy_tfidf(processed_query, top_n * 2, filters)

        # TF-IDF solo trae a quien comparte alguna palabra con la consulta. Si pide un
        # oficio, los demás de ese oficio entran con su similitud: 0 si no comparten
        # ninguna, y la que tengan si TF-IDF los dejó fuera de su corte.
        by_trade = {}
        if detected_profession:
            found = {result['worker'].pk for result in candidates}
            similarities = dict(zip(self.worker_ids, self._similarities(processed_query)))
            for worker in self._workers_of_profession(detected_profession, filters):
                if worker.pk not in found:
                    by_trade[worker.pk] = float(similarities[str(worker.pk)])
                    candidates.append({
                        'worker': worker, 'score': by_trade[worker.pk], 'explanation': {},
                    })

        # Oficio que pide la consulta (_detect_profession: "pintar mi casa" ->
        # PAINTER). Si pide uno se activa el peso de categoría; si no, se usa el
        # esquema sin oficio para no penalizar búsquedas genéricas.
        weights = (
            self.HYBRID_WEIGHTS if detected_profession
            else self.HYBRID_WEIGHTS_NO_PROFESSION
        )

        # Calcular score híbrido para cada candidato
        hybrid_results = []

        user_location = filters.get('latitude') and filters.get('longitude')

        for result in candidates:
            worker = result['worker']
            tfidf_score = result['score']

            # Componente 1: TF-IDF (ya normalizado 0-1)
            tfidf_component = tfidf_score * weights['tfidf_score']

            # Componente 2: Coincidencia de oficio/categoría
            profession_matches = (
                detected_profession is not None
                and worker.profession == detected_profession
            )
            profession_component = (
                weights['profession_match'] if profession_matches else 0.0
            )

            # Componente 3: Rating normalizado
            rating_normalized = float(worker.average_rating) / 5.0
            rating_component = rating_normalized * weights['rating_boost']

            # Componente 4: Proximidad (si hay geolocalización)
            proximity_component = 0
            distance_km = None

            if user_location and worker.public_location:
                user_point = Point(filters['longitude'], filters['latitude'], srid=4326)
                distance_km = worker.public_location.distance(user_point) * 111  # Convertir a km aprox

                # Normalizar distancia (inversa): cercano = 1, lejano = 0
                max_distance = filters.get('max_distance_km', 50)
                proximity_normalized = max(0, 1 - (distance_km / max_distance))
                proximity_component = proximity_normalized * weights['proximity_boost']

            # Score híbrido final
            hybrid_score = (
                tfidf_component + profession_component
                + rating_component + proximity_component
            )

            hybrid_result = {
                'worker': worker,
                'score': hybrid_score,
                'relevance_percentage': round(hybrid_score * 100, 1),
                'strategy': 'hybrid',
                'explanation': {
                    **result['explanation'],
                    'score_breakdown': {
                        'tfidf_score': round(tfidf_component, 3),
                        'profession_boost': round(profession_component, 3),
                        'rating_boost': round(rating_component, 3),
                        'proximity_boost': round(proximity_component, 3),
                        'total': round(hybrid_score, 3),
                    },
                    'distance_km': None if distance_km is None else round(distance_km, 2),
                }
            }
            hybrid_results.append(hybrid_result)
        
        # Reordenar por score híbrido
        hybrid_results.sort(key=lambda x: x['score'], reverse=True)
        hybrid_results = hybrid_results[:top_n]

        # Los que entraron por el oficio se explican aquí, y solo los que se muestran:
        # pueden ser muchos y cada explicación cuesta casi 1 ms.
        for result in hybrid_results:
            worker = result['worker']
            if worker.pk in by_trade:
                result['explanation'] = {
                    **self._explain_tfidf(processed_query, worker, by_trade[worker.pk]),
                    **result['explanation'],
                }

        return hybrid_results
    
    def _workers_of_profession(self, profession: str, filters: Dict) -> List[WorkerProfile]:
        """
        Los trabajadores de un oficio que conoce el modelo y pasan los filtros, en el
        orden de worker_ids. La lectura de la base va aparte de _strategy_hybrid para
        que la evaluación sin base la sustituya (users/search_eval/offline.py).
        """
        workers = WorkerProfile.objects.filter(
            id__in=self.worker_ids,
            profession=profession,
            user__is_active=True,
        ).select_related('user')
        by_id = {str(worker.id): worker for worker in self._apply_filters(workers, filters)}
        return [by_id[worker_id] for worker_id in self.worker_ids if worker_id in by_id]
    
    def _explain_tfidf(
        self,
        processed_query: str,
        worker: WorkerProfile,
        similarity_score: float
    ) -> Dict:
        """
        Genera explicación de por qué se recomendó un trabajador (XAI).
        
        Returns:
            Diccionario con keywords matched y términos relevantes
        """
        # Obtener términos del vectorizador
        feature_names = self.vectorizer.get_feature_names_out()
        
        # Vectorizar query y bio del trabajador
        query_vector = self.vectorizer.transform([processed_query])
        
        worker_idx = self.worker_ids.index(str(worker.id))
        worker_vector = self.tfidf_matrix[worker_idx]
        
        # Encontrar términos con mayor peso en ambos
        query_terms = query_vector.toarray()[0]
        worker_terms = worker_vector.toarray()[0]
        
        # Keywords matched (términos presentes en ambos)
        matched_keywords = []
        for i, term in enumerate(feature_names):
            if query_terms[i] > 0 and worker_terms[i] > 0:
                matched_keywords.append({
                    'term': term,
                    'query_weight': round(float(query_terms[i]), 3),
                    'worker_weight': round(float(worker_terms[i]), 3),
                })
        
        # Ordenar por peso en query
        matched_keywords.sort(key=lambda x: x['query_weight'], reverse=True)
        
        # Top términos del trabajador (incluso si no matchearon)
        top_worker_terms = []
        worker_term_indices = worker_terms.argsort()[-10:][::-1]
        for i in worker_term_indices:
            if worker_terms[i] > 0:
                top_worker_terms.append(feature_names[i])

        # Los términos del vectorizador son raíces («never», «instal»). Se muestran
        # con la palabra de la consulta o de la biografía de la que salen.
        query_words = words_by_root(processed_query)
        bio_words = words_by_root(
            self.preprocess_text(f"{worker.bio} {worker.get_profession_display()}")
        )

        return {
            'method': 'TF-IDF Cosine Similarity',
            'matched_keywords': [readable(m['term'], query_words) for m in matched_keywords[:5]],
            'top_bio_terms': [readable(term, bio_words) for term in top_worker_terms[:5]],
            'similarity_score': round(similarity_score, 3),
        }
    
    def _apply_filters(
        self,
        queryset,
        filters: Dict
    ):
        """
        Aplica filtros adicionales al queryset de trabajadores.
        """
        # Hard filter (regla de negocio HU2 §4): nunca recomendar trabajadores
        # no verificados ni perfiles de cuentas que no son WORKER. Cubre la
        # estrategia fallback (que no usa el corpus) y protege ante un modelo
        # cacheado entrenado antes de un cambio de estado.
        queryset = queryset.filter(is_verified=True, user__role='WORKER')

        # Filtro por rating mínimo
        if 'min_rating' in filters:
            queryset = queryset.filter(average_rating__gte=filters['min_rating'])
        
        # Filtro por distancia geográfica
        if all(k in filters for k in ['latitude', 'longitude', 'max_distance_km']):
            user_point = Point(filters['longitude'], filters['latitude'], srid=4326)
            queryset = queryset.filter(
                public_location__distance_lte=(user_point, D(km=filters['max_distance_km']))
            )
        
        # Filtro por profesión
        if 'profession' in filters:
            queryset = queryset.filter(profession=filters['profession'])
        
        return queryset
    
    def _detect_profession(self, text: str) -> Optional[str]:
        """
        El oficio que pide el texto, por sus palabras enteras, con tildes o sin ellas
        (users/services/trade_detection.py).
        
        Returns:
            Código de la profesión (ej: 'PLUMBER') o None
        """
        return trade_detection.detect_profession(text)
    
    def invalidate_cache(self) -> None:
        """
        Invalida el cache del modelo (llamar cuando se actualizan perfiles).
        """
        cache.delete(self.MODEL_CACHE_KEY)
        self.vectorizer = None
        self.tfidf_matrix = None
        self.worker_ids = []
        self.spelling = None
        logger.info("Cache del modelo TF-IDF invalidado")

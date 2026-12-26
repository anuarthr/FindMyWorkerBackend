"""
Tests unitarios para el motor de recomendación (RecommendationEngine).

Cubre:
    - Preprocesamiento de texto
    - Expansión de sinónimos
    - Entrenamiento del modelo TF-IDF
    - Estrategias de ranking (tfidf, fallback, hybrid)
    - Detección de profesiones
    - Explicabilidad (XAI)
    - Quién compite en el híbrido cuando la consulta pide un oficio, y sus filtros
    - La señal de los perfiles borra el modelo guardado con la clave que usa el motor
"""

from types import SimpleNamespace

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.urls import reverse
from users.models import WorkerProfile
from users.services import RecommendationEngine
from users.signals import invalidate_recommendation_cache
from decimal import Decimal

User = get_user_model()


class RecommendationEngineTestCase(TestCase):
    """Tests para el motor de recomendación."""
    
    def setUp(self):
        """Configuración inicial para todos los tests."""
        self.engine = RecommendationEngine()
        
        # Crear usuarios y perfiles de trabajadores de prueba
        self.workers = []
        
        # Plomero con buena bio
        user1 = User.objects.create_user(
            email='plomero@test.com',
            password='test123',
            role='WORKER'
        )
        # El perfil ya lo crea la señal post_save al registrar un WORKER;
        # lo actualizamos en vez de crear uno nuevo (evita colisión de unique).
        worker1, _ = WorkerProfile.objects.update_or_create(
            user=user1,
            defaults=dict(
                is_verified=True,
                profession='PLUMBER',
                bio='Plomero profesional con 10 años de experiencia en reparación de fugas, '
                    'instalación de tuberías y mantenimiento de sistemas hidráulicos. '
                    'Atención de emergencias 24/7.',
                years_experience=10,
                average_rating=Decimal('4.8'),
                location=Point(-74.0721, 4.7110, srid=4326),  # Bogotá
            ),
        )
        self.workers.append(worker1)
        
        # Electricista
        user2 = User.objects.create_user(
            email='electricista@test.com',
            password='test123',
            role='WORKER'
        )
        worker2, _ = WorkerProfile.objects.update_or_create(
            user=user2,
            defaults=dict(
                is_verified=True,
                profession='ELECTRICIAN',
                bio='Electricista certificado especializado en instalaciones residenciales y comerciales. '
                    'Reparación de fallas eléctricas, cableado, iluminación y sistemas de seguridad.',
                years_experience=7,
                average_rating=Decimal('4.5'),
                location=Point(-74.0821, 4.7210, srid=4326),
            ),
        )
        self.workers.append(worker2)
        
        # Pintor
        user3 = User.objects.create_user(
            email='pintor@test.com',
            password='test123',
            role='WORKER'
        )
        worker3, _ = WorkerProfile.objects.update_or_create(
            user=user3,
            defaults=dict(
                is_verified=True,
                profession='PAINTER',
                bio='Pintor profesional con experiencia en pintura interior y exterior. '
                    'Trabajos de calidad con garantía. Presupuestos sin compromiso.',
                years_experience=5,
                average_rating=Decimal('4.2'),
                location=Point(-74.0921, 4.7310, srid=4326),
            ),
        )
        self.workers.append(worker3)
    
    def test_preprocess_text(self):
        """Test del preprocesamiento de texto."""
        # Test 1: Limpieza básica
        text = "Necesito un PLOMERO urgente!!!"
        processed = self.engine.preprocess_text(text)
        
        # Debe estar en minúsculas y sin signos
        self.assertNotIn('!!!', processed)
        self.assertIn('plomero', processed.lower())
        
        # Test 2: Expansión de sinónimos
        text = "plomero urgente"
        processed = self.engine.preprocess_text(text)
        
        # Debe incluir sinónimos de plomero
        self.assertTrue(
            any(syn in processed for syn in ['fontanero', 'gasfiter']),
            "Debe expandir sinónimos de 'plomero'"
        )
        
        # Test 3: Remoción de stopwords
        text = "yo necesito hacer un trabajo de plomería"
        processed = self.engine.preprocess_text(text)
        
        # Stopwords del dominio deben removerse
        self.assertNotIn('trabajo', processed)
        self.assertIn('plomería', processed)
    
    def test_expand_synonyms(self):
        """Test de la expansión de sinónimos."""
        # Test con palabra que tiene sinónimos
        text = "fuga de agua"
        expanded = self.engine.expand_synonyms(text)
        
        self.assertIn('fuga', expanded)
        self.assertTrue(
            any(syn in expanded for syn in ['goteo', 'filtración', 'derrame']),
            "Debe expandir sinónimos de 'fuga'"
        )
        
        # Test con palabra sin sinónimos: devuelve el texto original sin cambios
        text = "palabra sin sinónimos definidos"
        expanded = self.engine.expand_synonyms(text)
        self.assertEqual(text, expanded)
    
    def test_unverified_worker_excluded(self):
        """Hard filter (HU2 §4): un trabajador NO verificado no debe recomendarse."""
        user = User.objects.create_user(
            email='noverificado@test.com',
            password='test123',
            role='WORKER'
        )
        WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=False,
                profession='PLUMBER',
                bio='Plomero no verificado con amplia experiencia en fugas y tuberías.',
                years_experience=8,
                average_rating=Decimal('5.0'),
                location=Point(-74.0721, 4.7110, srid=4326),
            ),
        )

        engine = RecommendationEngine()
        engine.train_model(force_retrain=True)

        # tfidf y fallback deben excluir al no verificado en ambos casos
        for strategy in ('tfidf', 'fallback'):
            results = engine.get_recommendations(
                query='plomero fugas tuberías',
                strategy=strategy,
                top_n=10,
            )
            emails = [r['worker'].user.email for r in results]
            self.assertNotIn(
                'noverificado@test.com', emails,
                f"El trabajador no verificado no debe aparecer (estrategia {strategy})"
            )

    def test_train_model(self):
        """Test del entrenamiento del modelo TF-IDF."""
        # Entrenar modelo
        metrics = self.engine.train_model(force_retrain=True)
        
        # Verificar métricas
        self.assertEqual(metrics['status'], 'trained')
        self.assertEqual(metrics['workers_count'], 3)  # 3 trabajadores creados
        self.assertGreater(metrics['vocabulary_size'], 0)
        self.assertGreater(metrics['training_time_ms'], 0)
        
        # Verificar que el modelo está cargado
        self.assertIsNotNone(self.engine.vectorizer)
        self.assertIsNotNone(self.engine.tfidf_matrix)
        self.assertEqual(len(self.engine.worker_ids), 3)
    
    def test_get_recommendations_tfidf(self):
        """Test de la estrategia TF-IDF pura."""
        # Entrenar modelo
        self.engine.train_model(force_retrain=True)
        
        # Query para plomero
        results = self.engine.get_recommendations(
            query="necesito reparar fuga de agua urgente",
            strategy='tfidf',
            top_n=3
        )
        
        # Verificar resultados
        self.assertGreater(len(results), 0)
        
        # El primer resultado debe ser el plomero (mayor similitud)
        top_worker = results[0]['worker']
        self.assertEqual(top_worker.profession, 'PLUMBER')
        
        # Verificar estructura del resultado
        self.assertIn('score', results[0])
        self.assertIn('relevance_percentage', results[0])
        self.assertIn('explanation', results[0])
        
        # Score debe estar entre 0 y 1
        self.assertGreaterEqual(results[0]['score'], 0)
        self.assertLessEqual(results[0]['score'], 1)

    def test_tfidf_results_follow_similarity_order(self):
        """
        TF-IDF devuelve los resultados de mayor a menor similitud. Antes los
        recortaba en el orden en que la base devolvía los candidatos, así que
        un trabajador más parecido a la consulta pero creado después quedaba
        por debajo o fuera del top_n.
        """
        user = User.objects.create_user(
            email='fugas@test.com',
            password='test123',
            role='WORKER'
        )
        WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=True,
                profession='PLUMBER',
                bio='Reparo fugas de agua en tuberías, lavamanos y sanitarios. '
                    'Encuentro la fuga sin romper de más.',
                years_experience=3,
                average_rating=Decimal('4.0'),
                location=Point(-74.0721, 4.7110, srid=4326),
            ),
        )
        self.engine.train_model(force_retrain=True)

        results = self.engine.get_recommendations(
            query='fugas de agua en la tubería',
            strategy='tfidf',
            top_n=2
        )

        scores = [r['score'] for r in results]
        self.assertEqual(len(results), 2)
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(results[0]['worker'].user.email, 'fugas@test.com')

    def test_get_recommendations_fallback(self):
        """Test de la estrategia fallback (geo + rating)."""
        results = self.engine.get_recommendations(
            query="plomero",
            strategy='fallback',
            top_n=3
        )
        
        # Debe retornar resultados sin modelo entrenado
        self.assertGreater(len(results), 0)
        
        # Resultados deben estar ordenados por rating
        if len(results) >= 2:
            self.assertGreaterEqual(
                results[0]['worker'].average_rating,
                results[1]['worker'].average_rating
            )
    
    def test_get_recommendations_hybrid(self):
        """Test de la estrategia híbrida."""
        self.engine.train_model(force_retrain=True)
        
        # Query con filtros geográficos
        results = self.engine.get_recommendations(
            query="plomero para reparar tubería",
            strategy='hybrid',
            top_n=3,
            filters={
                'latitude': 4.7110,
                'longitude': -74.0721,
                'max_distance_km': 20
            }
        )
        
        self.assertGreater(len(results), 0)
        
        # Verificar que tiene score breakdown
        explanation = results[0]['explanation']
        self.assertIn('score_breakdown', explanation)
        self.assertIn('tfidf_score', explanation['score_breakdown'])
        self.assertIn('rating_boost', explanation['score_breakdown'])
        self.assertIn('proximity_boost', explanation['score_breakdown'])
    
    def test_get_recommendations_with_filters(self):
        """Test de filtros aplicados a las recomendaciones."""
        self.engine.train_model(force_retrain=True)
        
        # Filtro por rating mínimo
        results = self.engine.get_recommendations(
            query="trabajador profesional",
            strategy='tfidf',
            top_n=10,
            filters={'min_rating': Decimal('4.5')}
        )
        
        # Todos los resultados deben cumplir el filtro
        for result in results:
            self.assertGreaterEqual(result['worker'].average_rating, Decimal('4.5'))
        
        # Filtro por profesión
        results = self.engine.get_recommendations(
            query="trabajador",
            strategy='tfidf',
            top_n=10,
            filters={'profession': 'ELECTRICIAN'}
        )
        
        # Todos deben ser electricistas
        for result in results:
            self.assertEqual(result['worker'].profession, 'ELECTRICIAN')
    
    def test_detect_profession(self):
        """Test de detección de profesión en el texto."""
        # Test 1: Detectar plomero
        profession = self.engine._detect_profession('necesito un plomero urgente')
        self.assertEqual(profession, 'PLUMBER')
        
        # Test 2: Detectar electricista
        profession = self.engine._detect_profession('problema eléctrico con la luz')
        self.assertEqual(profession, 'ELECTRICIAN')
        
        # Test 3: Detectar pintor
        profession = self.engine._detect_profession('quiero pintar mi casa')
        self.assertEqual(profession, 'PAINTER')
        
        # Test 4: Sin profesión clara
        profession = self.engine._detect_profession('necesito ayuda con algo')
        self.assertIsNone(profession)
    
    def test_explain_tfidf(self):
        """Test de la explicabilidad (XAI) del modelo."""
        self.engine.train_model(force_retrain=True)
        
        query = "reparar fuga de agua"
        processed_query = self.engine.preprocess_text(query)
        
        # Obtener explicación para el plomero
        worker = self.workers[0]  # Plomero
        
        # Necesitamos vectorizar y calcular similitud
        query_vector = self.engine.vectorizer.transform([processed_query])
        worker_idx = self.engine.worker_ids.index(str(worker.id))
        worker_vector = self.engine.tfidf_matrix[worker_idx]
        
        from sklearn.metrics.pairwise import cosine_similarity
        similarity = cosine_similarity(query_vector, worker_vector)[0][0]
        
        explanation = self.engine._explain_tfidf(processed_query, worker, similarity)
        
        # Verificar estructura
        self.assertIn('method', explanation)
        self.assertIn('matched_keywords', explanation)
        self.assertIn('top_bio_terms', explanation)
        self.assertIn('similarity_score', explanation)
        
        # Debe tener keywords matched
        self.assertGreater(len(explanation['matched_keywords']), 0)
    
    def test_empty_query(self):
        """Test con query vacía."""
        self.engine.train_model(force_retrain=True)
        
        # Query vacía debe retornar lista vacía
        results = self.engine.get_recommendations(
            query="",
            strategy='tfidf',
            top_n=5
        )
        
        self.assertEqual(len(results), 0)
    
    def test_query_without_results(self):
        """Test con query que no debería tener resultados relevantes."""
        self.engine.train_model(force_retrain=True)
        
        # Query sobre algo que no existe en el corpus
        results = self.engine.get_recommendations(
            query="médico cirujano especialista en neurocirugía",
            strategy='tfidf',
            top_n=5
        )
        
        # Puede retornar resultados con score muy bajo o ninguno
        # Depende del threshold implícito
        if len(results) > 0:
            self.assertLess(results[0]['score'], 0.3)  # Score muy bajo
    
    def test_invalidate_cache(self):
        """Test de invalidación de cache."""
        # Entrenar y cachear modelo
        self.engine.train_model(force_retrain=True)
        self.assertIsNotNone(self.engine.vectorizer)
        
        # Invalidar cache
        self.engine.invalidate_cache()
        
        # Modelo debe limpiarse
        self.assertIsNone(self.engine.vectorizer)
        self.assertIsNone(self.engine.tfidf_matrix)
        self.assertEqual(len(self.engine.worker_ids), 0)

    def test_word_forms_match(self):
        """
        «nevera» encuentra a quien escribió «neveras», y la explicación muestra la
        palabra, no su raíz («never»). Antes TF-IDF solo casaba palabras idénticas
        y esta consulta no devolvía a nadie.
        """
        user = User.objects.create_user(email='neveras@test.com', password='test123', role='WORKER')
        WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=True,
                profession='OTHER',
                bio='Reparo neveras, lavadoras y aires acondicionados a domicilio.',
                years_experience=6,
                average_rating=Decimal('4.6'),
                location=Point(-74.0721, 4.7110, srid=4326),
            ),
        )
        self.engine.train_model(force_retrain=True)

        results = self.engine.get_recommendations(query='la nevera no enfría', strategy='tfidf', top_n=3)

        self.assertEqual([r['worker'].user.email for r in results], ['neveras@test.com'])
        explanation = results[0]['explanation']
        self.assertIn('nevera', explanation['matched_keywords'])
        self.assertNotIn('never', explanation['matched_keywords'] + explanation['top_bio_terms'])

    def test_trained_model_is_reused_from_the_cache(self):
        """
        El vectorizador lleva su propio tokenizador (index_tokens) y tiene que
        sobrevivir al pickle de la caché: si no, cada búsqueda volvería a entrenar.
        """
        self.engine.train_model(force_retrain=True)
        cached = RecommendationEngine()
        self.assertIsNotNone(cached.vectorizer)

        query = 'reparar fuga de agua'
        self.assertEqual(
            [r['worker'].pk for r in cached.get_recommendations(query=query, strategy='tfidf', top_n=3)],
            [r['worker'].pk for r in self.engine.get_recommendations(query=query, strategy='tfidf', top_n=3)],
        )

    def test_query_with_a_spelling_mistake_finds_the_worker(self):
        """
        «electrisista» encuentra al electricista: la consulta se corrige con el
        vocabulario del corpus antes de buscar, también con el modelo de la caché.
        """
        self.engine.train_model(force_retrain=True)

        processed, corrections = self.engine.preprocess_query('Electrisista para el cableado')
        self.assertEqual(corrections, {'electrisista': 'electricista'})
        self.assertIn('electricista', processed.split())

        results = RecommendationEngine().get_recommendations(
            query='electrisista', strategy='tfidf', top_n=3
        )
        # Sin corregir, «electrisista» no casa con nada. Se mira el de mayor similitud
        # y no el primero de la lista, para no depender del orden en que tfidf
        # devuelve los resultados.
        self.assertTrue(results)
        best = max(results, key=lambda r: r['score'])
        self.assertEqual(best['worker'].profession, 'ELECTRICIAN')


class RecommendationEngineEdgeCasesTestCase(TestCase):
    """Tests de casos extremos y edge cases."""
    
    def test_model_not_trained(self):
        """Test cuando el modelo no está entrenado."""
        engine = RecommendationEngine()
        
        # Sin entrenar, debe lanzar excepción o entrenar automáticamente
        try:
            results = engine.get_recommendations(
                query="test query",
                strategy='tfidf',
                top_n=5
            )
            # Si llegó aquí, entrenó automáticamente (comportamiento esperado)
            self.assertIsNotNone(engine.vectorizer)
        except ValueError:
            # O lanza error si no hay datos (también válido)
            pass
    
    def test_single_worker(self):
        """Test con un solo trabajador en el corpus."""
        # Crear un único trabajador
        user = User.objects.create_user(
            email='solo@test.com',
            password='test123',
            role='WORKER'
        )
        WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=True,
                profession='PLUMBER',
                bio='Único plomero disponible en el sistema para testing.',
                years_experience=5,
                average_rating=Decimal('4.0'),
            ),
        )
        
        engine = RecommendationEngine()
        engine.train_model(force_retrain=True)
        
        results = engine.get_recommendations(
            query="plomero",
            strategy='tfidf',
            top_n=5
        )
        
        # Debe retornar exactamente 1 resultado
        self.assertEqual(len(results), 1)
    
    def test_workers_without_bio(self):
        """Test con trabajadores sin biografía."""
        # Crear trabajador sin bio
        user = User.objects.create_user(
            email='sinbio@test.com',
            password='test123',
            role='WORKER'
        )
        WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=True,
                profession='PLUMBER',
                bio='',  # Sin bio
                years_experience=3,
            ),
        )
        
        engine = RecommendationEngine()
        
        # Entrenar debe fallar o ignorar trabajadores sin bio
        try:
            metrics = engine.train_model(force_retrain=True)
            # Si entrenó, verificar que ignoró el trabajador sin bio
            self.assertEqual(metrics['workers_count'], 0)
        except ValueError as e:
            # Error esperado: no hay trabajadores con bio
            self.assertIn('biografía', str(e).lower())


class HybridTradeCandidatesTests(TestCase):
    """
    Si la consulta pide un oficio, el híbrido puntúa a todos los trabajadores de ese
    oficio, también a los que no comparten ninguna palabra con ella. Aquí se prueba que
    esa lectura de la base respeta los filtros; la lista, sin base de datos, en
    test_search_vectors.py.
    """

    QUERY = 'el breaker se baja a cada rato'  # pide electricista

    def setUp(self):
        self.shares = self.worker('comparte@test.com', 'Cambio breakers y tableros viejos.', '3.0')
        self.near = self.worker('cerca@test.com', 'Cableado y lámparas para apartamentos.', '4.8')
        # Un grado de latitud: a unos 111 km.
        self.far = self.worker('lejos@test.com', 'Instalo reflectores en fincas.', '4.6', latitude=5.7110)
        self.plumber = self.worker('plomero@test.com', 'Destapo cañerías y sanitarios.', '5.0', 'PLUMBER')
        self.engine = RecommendationEngine()
        self.engine.train_model(force_retrain=True)
        self.addCleanup(self.engine.invalidate_cache)

    def worker(self, email, bio, rating, profession='ELECTRICIAN', latitude=4.7110):
        user = User.objects.create_user(email=email, password=None, role='WORKER')
        profile, _ = WorkerProfile.objects.update_or_create(
            user=user,
            defaults=dict(
                is_verified=True,
                profession=profession,
                bio=bio,
                years_experience=5,
                average_rating=Decimal(rating),
                location=Point(-74.0721, latitude, srid=4326),
            ),
        )
        return profile

    def search(self, strategy='hybrid', top_n=10, **filters):
        return self.engine.get_recommendations(self.QUERY, strategy=strategy, top_n=top_n, filters=filters)

    def found(self, **kwargs):
        return [result['worker'] for result in self.search(**kwargs)]

    def test_everyone_of_the_trade_competes(self):
        self.assertEqual(self.found(strategy='tfidf'), [self.shares])
        # Los tres electricistas, una vez cada uno, y nadie de otro oficio.
        self.assertCountEqual(self.found(), [self.shares, self.near, self.far])

    def test_who_enters_by_the_trade_has_an_explanation(self):
        explanation = next(r for r in self.search() if r['worker'] == self.near)['explanation']
        self.assertEqual(explanation['matched_keywords'], [])
        self.assertEqual(explanation['score_breakdown']['tfidf_score'], 0)
        self.assertEqual(explanation['score_breakdown']['profession_boost'], 0.3)

    def test_the_api_says_who_is_there_for_their_trade(self):
        """explanation es el texto que enseña la tarjeta del frontend."""
        response = self.client.post(
            reverse('worker-recommend'), {'query': self.QUERY, 'strategy': 'hybrid'},
            content_type='application/json',
        )
        texts = {row['id']: row['explanation'] for row in response.json()['recommendations']}
        self.assertIn('coincide con: breaker', texts.pop(self.shares.pk))
        self.assertEqual(texts, {
            self.near.pk: '49% relevante - coincide por su oficio',
            self.far.pk: '48% relevante - coincide por su oficio',
        })

    def test_unverified_inactive_and_other_roles_stay_out(self):
        """update() no manda señales: el modelo entrenado antes del cambio los sigue conociendo."""
        profile = WorkerProfile.objects.filter(pk=self.near.pk)
        user = User.objects.filter(pk=self.near.user_id)
        for rows, field, value, original in (
            (profile, 'is_verified', False, True),
            (user, 'role', 'CLIENT', 'WORKER'),
            (user, 'is_active', False, True),
        ):
            with self.subTest(field=field):
                rows.update(**{field: value})
                self.assertCountEqual(self.found(), [self.shares, self.far])
                rows.update(**{field: original})
        self.assertIn(self.near, self.found())

    def test_min_rating(self):
        self.assertEqual(self.found(min_rating=4.7), [self.near])

    def test_distance(self):
        here = self.near.public_location
        results = self.search(latitude=here.y, longitude=here.x, max_distance_km=20)
        self.assertCountEqual([r['worker'] for r in results], [self.shares, self.near])
        near = next(r for r in results if r['worker'] == self.near)
        self.assertEqual(near['explanation']['score_breakdown']['proximity_boost'], 0.1)
        # Con su zona justo en el punto buscado, está a 0 km: no es lo mismo que no saber dónde está.
        self.assertEqual(near['explanation']['distance_km'], 0)

    def test_a_profession_filter_wins_over_the_trade_of_the_query(self):
        self.assertEqual(self.found(profession='PLUMBER'), [])
        self.assertCountEqual(self.found(profession='ELECTRICIAN'), [self.shares, self.near, self.far])

    def test_top_n(self):
        everyone = self.search()
        scores = [result['score'] for result in everyone]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(self.found(top_n=2), [result['worker'] for result in everyone[:2]])

    def test_a_worker_the_model_does_not_know_waits_for_the_next_training(self):
        self.worker('nuevo@test.com', 'Pongo timbres y porteros.', '5.0')
        self.assertCountEqual(self.found(), [self.shares, self.near, self.far])


class DetectProfessionWithoutAccentsTests(SimpleTestCase):
    """El oficio se detecta aunque la consulta no lleve tildes. No usa base de datos."""

    def test_keywords_typed_without_accents(self):
        engine = RecommendationEngine()
        cases = {
            'se rompio la tuberia del lavaplatos': 'PLUMBER',
            'busco albanil para levantar una pared': 'MASON',
            'construccion de un muro': 'MASON',
            'arreglo de carpinteria': 'CARPENTER',
            'necesito un albañil': 'MASON',
        }
        for text, profession in cases.items():
            with self.subTest(text=text):
                self.assertEqual(engine._detect_profession(text), profession)


class ModelCacheInvalidationTests(SimpleTestCase):
    """
    La señal no importa el motor (cargaría scikit-learn en todos los procesos): toma la
    clave de users.services.recommendation_cache. Tiene que ser la misma que usa el motor,
    o un perfil editado seguiría saliendo con el modelo viejo. No usa base de datos.
    """

    def test_updating_a_profile_drops_the_cached_model(self):
        key = RecommendationEngine.MODEL_CACHE_KEY
        cache.set(key, {'modelo': 'viejo'})
        self.addCleanup(cache.delete, key)
        profile = SimpleNamespace(user=SimpleNamespace(email='trabajador@example.com'))

        invalidate_recommendation_cache(sender=WorkerProfile, instance=profile, created=False)

        self.assertIsNone(cache.get(key))

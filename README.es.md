# FindMyWorker: backend

[Read in English](README.md) · [Demo en vivo](https://find-my-worker-frontend.vercel.app) · [Repositorio de la web](https://github.com/anuarthr/FindMyWorkerFrontend)

FindMyWorker conecta a personas de Santa Marta, Colombia, con plomeros, electricistas, pintores y otros oficios de la casa. El cliente cuenta qué pasa, encuentra a alguien, acuerda el trabajo por chat, aprueba las horas trabajadas y deja una reseña. Es un proyecto de portafolio: las personas de la demo son inventadas y el pago es simulado.

Este repositorio tiene la API y toda la IA: un agente con herramientas, respuestas con fuentes (RAG), una pasarela que elige el modelo y cuida su cuota, memoria de las conversaciones, trazas con OpenTelemetry, un servidor MCP y evaluaciones que corren en CI. Cada función de IA también trabaja sin un modelo de lenguaje, y tiene un conjunto de casos de prueba y un resultado medido.

<p align="center">
  <img src="docs/images/agent.es.png" width="620" alt="El asistente para contratar propone a tres plomeros y muestra, para cada uno, lo que dicen las reseñas sobre su puntualidad">
</p>

*Alguien pide un plomero puntual. El asistente deja de último al mejor calificado (4,9), porque una reseña dice que llegó dos horas tarde. También se equivoca: dice que no encontró nada sobre la puntualidad de Marta, y una reseña cuenta «Se demoró un poco en llegar». Es una copia local con personas inventadas: repite lo que contestó `gpt-oss-20b` el 2026-12-22 a un escenario con el que se ajustaron sus instrucciones. Los precios están en pesos colombianos.*

## Prueba la demo

Abre ya la [demo](https://find-my-worker-frontend.vercel.app) y sigue leyendo: el servidor gratuito se duerme cuando nadie lo usa y puede tardar un par de minutos en despertar. Después toca **Entrar a la demo** y elige una cuenta de ejemplo: no hay que registrarse ni escribir nada. La aplicación está en español y en inglés; los datos de ejemplo, en español.

| Cuenta de ejemplo | Qué abrir |
|---|---|
| Cliente | **Describir el problema** abre la búsqueda, que empieza con **Cuéntame qué pasa**. **Buscar con el asistente** abre el asistente de la imagen, si el servidor lo tiene encendido. **Ayuda** está en el menú de la cuenta. En el chat de una orden en curso, **¿Qué acordamos?** (en los chats de ejemplo encuentra el precio, el día, la hora y los materiales) |
| Plomero, electricista o pintor | El otro lado: perfil, portafolio, órdenes y horas |
| Administrador | **Calidad de la IA**, **Pasarela de modelos** y **Trazas de la IA**: quién contestó cada petición, cuánto tardó, cuántos tokens gastó y qué falló |

## Qué hace la IA, y qué tan bien

Las *reglas* son listas de palabras y condiciones en el código: lo que contesta cuando no hay un modelo de lenguaje. El NDCG@5 puntúa el orden de los cinco primeros resultados, de 0 a 1.

| Función | Medido | Lo que eso no demuestra |
|---|---|---|
| **[Búsqueda](docs/RECOMMENDATION_ARCHITECTURE.md)**<br>Escribes lo que necesitas y ordena a los trabajadores por palabras (TF-IDF), oficio, calificación y distancia | NDCG@5 de **0,861** en 40 consultas de prueba. Solo con TF-IDF, 0,755 | Que un cliente real estaría de acuerdo: las consultas, los 46 trabajadores y la regla que los puntúa salieron de la misma mano. La distancia no se mide |
| **[Cuéntame qué pasa](docs/PROBLEM_INTAKE.md)**<br>Convierte una descripción en un oficio, una urgencia y las palabras para buscar | `gpt-oss-20b` acertó el oficio en **23 de 23** descripciones de prueba y la urgencia en 22. Las reglas, sin modelo: 19 y 15 | Que así se encuentre a mejor gente: con la búsqueda que usa la aplicación, el texto tal cual da casi lo mismo. Y es una sola prueba, grabada el 2026-12-15 |
| **[Asistente para contratar](docs/HIRING_AGENT.md)**<br>Un agente, con su propio bucle y sin framework, que busca, lee reseñas y propone hasta tres personas, con la reseña en la que se basa cada veredicto. No puede contratar, pagar ni cancelar | `gpt-oss-20b` completó **16 de 16** escenarios; las reglas, 13. Leyó bien las reseñas en 6 de 8 casos; las reglas, en 7 | Cómo le va con pedidos nuevos: sus instrucciones (`a6`) se ajustaron con esos mismos escenarios, y es una sola prueba en vivo, el 2026-12-22. En 8 apartados, una versión anterior completó 7 y las reglas 5 (6 con el código de hoy) |
| **[Ayuda con fuentes](docs/KNOWLEDGE_RAG.md)** (RAG)<br>Contesta con pasajes enlazados de la ayuda de la aplicación y del Estatuto del Consumidor, o dice que no encontró nada. Busca por palabras y, con un proveedor de vectores, también por significado (pgvector). Un modelo puede redactar la respuesta, con un pasaje citado en cada frase | Por palabras, en 30 preguntas de prueba: los cinco primeros pasajes traen el **65 %** de los que sirven. Dice que no encontró nada en 7 de las 10 que no tienen respuesta, y también en 7 de las 20 que sí. Redactada por `gpt-oss-120b`, en otras 30: **14 de 20** bien, y lo dice en 10 de las 10 que no tienen respuesta | Cómo les va a las respuestas redactadas con preguntas nuevas: esas 30 sirvieron para ajustarlas. Las calificó Claude, un modelo de lenguaje, y ninguna persona: de las 14, solo 10 están respaldadas del todo por lo que citan |
| **[¿Qué acordamos?](docs/CHAT_AGREEMENTS.md)**<br>Lee el chat de una orden y saca el precio, el día, la hora y los materiales acordados, cada uno con los mensajes que lo prueban | 20 chats de prueba con 49 acuerdos. Las reglas, que son lo que hay por defecto: **42 bien** y 4 inventados. `gpt-oss-120b`, con la ayuda de las reglas y las comprobaciones del código: 46 bien y 2 inventados | Que el modelo lea mejor que las reglas: sin su ayuda también saca 42 bien, y una diferencia así sale por azar unas 3 veces de cada 10 |

Todo lo que se puede medir sin llamar a un modelo se volvió a medir el 2026-12-28 en el commit [`7bce16b`](https://github.com/anuarthr/FindMyWorkerBackend/commit/7bce16b7d98c5695a1e93216ca636b4bf5ca8ffa), con las respuestas grabadas de cada modelo. Las pruebas en vivo no se repitieron y llevan su propia fecha.

<p align="center">
  <img src="docs/images/agreements.es.png" width="680" alt="A la izquierda, lo que acordaron el cliente y el plomero en el chat. A la derecha, los dos mensajes que prueban el precio">
</p>

*«¿Qué acordamos?» con un chat inventado, uno de los que sirvieron para ajustar las reglas. Lo leyeron ellas, sin modelo, y cada dato abre los mensajes que lo prueban.*

## Lo que hay detrás

| Pieza | Medido | Lo que eso no demuestra |
|---|---|---|
| **[Pasarela de modelos](docs/AI_GATEWAY.md)**<br>Toda llamada de la aplicación a un modelo de lenguaje pasa por ella. Cuenta la cuota antes de preguntar, deja descansar al modelo que falla seguido, prueba con el siguiente y guarda errores, latencia y tokens para un panel | Días simulados de 240 peticiones: un modelo contesta el **75 %** con un segundo modelo de respaldo, y el 38 % sin él | Qué pasaría con tráfico real: este es inventado y tiene toda la cuota para él. Solo «Cuéntame qué pasa» tiene un segundo modelo, del mismo proveedor; las demás pasan a las reglas o, en la ayuda, a los pasajes literales |
| **[Memoria del agente](docs/AGENT_MEMORY.md)**<br>La conversación vive en PostgreSQL, y cada mensaje empieza con lo que cabe en 2.500 tokens | Tras 51 turnos, una llamada ocupa unos **2.450 tokens** en vez de 10.000 y conserva 34 de 37 datos | Que el modelo conteste igual de bien con menos: en las 8 conversaciones con las que se ajustaron las notas, en una sola prueba en vivo con instrucciones anteriores (2026-12-23), acertó 3 con las notas en lugar de los turnos viejos y 5 con todo |
| **[Trazas](docs/AI_TRACES.md)**<br>Los pasos de cada respuesta con OpenTelemetry, guardados 14 días en la base de la aplicación y sin ningún texto | En 24 escenarios contestados por las reglas, la traza sola muestra los mismos **5 errores** que la evaluación | Por qué un modelo eligió un paso: la traza dice cuál, con qué datos y qué pasó después |
| **[Filtros](docs/PROBLEM_INTAKE.md#privacidad)**<br>Tapan los teléfonos, correos, enlaces, direcciones y números de documento que reconocen, antes de que un texto salga hacia un modelo. Menos en la ayuda, también quitan las frases que le dan órdenes al modelo (prompt injection) | Ninguno de **21 ataques** a «Cuéntame qué pasa» consiguió lo que pedía (`gpt-oss-20b`, una sola prueba en vivo, 2026-12-16) | Que frenen ataques nuevos, o ataques a las otras funciones: estos se escribieron junto con el filtro, que dejó pasar 3 y los frenaron las instrucciones. Algunas formas de escribir un teléfono o una dirección se les pasan, y los nombres solo se tapan en el chat |
| **[Servidor MCP](docs/MCP_SERVER.md)**<br>Cinco herramientas para un asistente de IA: buscar, leer un perfil o sus reseñas, seguir una orden y pedir un servicio, cuando la persona lo confirma | **15 tareas de prueba** pasan en CI, cada una con su llamada ya escrita | Que un modelo elegiría esas llamadas. Solo se ha probado con el cliente del SDK oficial, no con un asistente de escritorio |

```mermaid
%%{init: {"flowchart": {"rankSpacing": 28, "nodeSpacing": 40, "wrappingWidth": 420}}}%%
flowchart TB
    web["Web"] --> api["API (Django)"]
    mcp["Servidor MCP, para asistentes de IA"] --> api
    api --> ai["Cuéntame qué pasa · Asistente para contratar<br/>Ayuda con fuentes · ¿Qué acordamos?"]
    api --> search["Búsqueda"]
    api --- db[("PostgreSQL: PostGIS, pgvector, conversaciones,<br/>llamadas a modelos y trazas")]
    ai --> filters["Filtros"] --> gateway["Pasarela de modelos"]
    ai -->|"las herramientas del asistente"| search
    gateway -.->|"ningún modelo puede contestar"| rules["Reglas o pasajes literales"]
    gateway --> models["gpt-oss-20b y gpt-oss-120b, en Groq"]
    models --> checks["Comprobaciones del código:<br/>personas, cifras y citas"]
    rules --> answer["Respuesta"]
    checks -->|"lo que las supera"| answer
```

- **El código comprueba lo que puede de lo que escribe un modelo, antes de que alguien lo vea**: que los trabajadores salieron de una búsqueda, que las cifras cuadran con los datos y que las reseñas, los mensajes o los pasajes existen. El significado no lo comprueba: el error de la primera imagen pasó. Lo que falla se deja fuera, vuelve al modelo o deja paso a las reglas, según la función.
- **Por defecto no se llama a ningún modelo.** `LLM_PROVIDER=simulated` repite respuestas grabadas para los ejemplos y deja lo demás a las reglas. Con `LLM_PROVIDER=openai` (es el formato de la API: los modelos corren en Groq) y una clave, «Cuéntame qué pasa» le pregunta a un modelo. El asistente, las respuestas redactadas y el modelo que lee el chat son tres interruptores aparte, apagados por defecto ([.env.example](.env.example)).

## Medido y descartado

| Idea | Resultado | Por qué quedó fuera |
|---|---|---|
| [Embeddings en la búsqueda](users/search_eval/README.md) | NDCG@5 de 0,865 con ellos y 0,861 sin ellos | La diferencia puede deberse al azar, y el modelo no cabe en los 512 MB del servidor gratuito |
| [Un clasificador de oficios entrenado](intake/classifier/README.md) | F1 macro de 0,892 en 63 textos de prueba; las listas de palabras, 0,819 | Con tan pocos textos, la diferencia también puede deberse al azar |
| [Un lector de reseñas entrenado](orders/review_aspects/README.md) | F1 macro de 0,713 en 204 reseñas de prueba; las listas de palabras, 0,726 | No les gana a las listas, que el asistente usa como segunda opinión |
| [Un segundo modelo que revisa las respuestas redactadas](docs/KNOWLEDGE_RAG.md#otro-modelo-la-revisa) | En 50 frases nuevas, encuentra 4 de las 11 con algo mal y detiene 8 de las 39 que están bien; contando palabras en común, 4 y 10 | No le gana a contar palabras, aunque encontraba 23 de 27 entre las frases con las que se afinó. Solo corre con las respuestas redactadas, que están apagadas |

El F1 macro es el promedio del F1 de cada clase, que combina precisión y cobertura, de 0 a 1.

## Hasta dónde creer estas cifras

- En la primera tabla, cada conjunto de casos está partido en dos: una parte para ajustar y otra solo para reportar. Cuando una cifra sale de la parte de ajuste, la tabla lo dice.
- La CI vuelve a medir en cada pull request con las respuestas grabadas, y falla si un resultado baja. Otra prueba compara las cifras medidas de esta página con esas. Las pruebas en vivo no están grabadas en el repositorio, así que la CI no puede repetirlas.
- **Todos los casos son inventados y los conjuntos son pequeños.** La mayoría los escribió y los etiquetó Claude, un modelo de lenguaje, sin que después los revisara una persona. Dicen si un cambio ayuda o estorba, no cómo le iría a la aplicación con clientes reales.

## Cómo correrlo

En Linux o WSL, con Docker y Python 3.12 o 3.13. GeoDjango necesita bibliotecas del sistema; en Ubuntu, `sudo apt-get install python3-venv binutils gdal-bin libgeos-dev libproj-dev`.

```bash
git clone https://github.com/anuarthr/FindMyWorkerBackend.git
cd FindMyWorkerBackend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env                         # basta para una copia local
docker volume create backend_postgres_data   # docker-compose.yml lo espera
docker compose up -d db                      # PostgreSQL; dale unos segundos

python manage.py migrate
python manage.py seed_demo                   # las personas, órdenes y reseñas de la demo
python manage.py load_knowledge              # las fuentes de la ayuda
daphne -p 8000 core.asgi:application         # la API y el WebSocket del chat
```

No necesita Redis ni ninguna clave. La [web](https://github.com/anuarthr/FindMyWorkerFrontend) busca la API en `http://localhost:8000`.

```bash
pip install -r requirements-mcp.txt          # solo para el servidor MCP y sus pruebas
python manage.py test                        # todas las pruebas

# Volver a medir, sin clave, sin red y sin base de datos
python manage.py evaluate_search_vectors --split test
python manage.py evaluate_intake --mode recorded --model openai/gpt-oss-20b
python manage.py evaluate_agent --mode rules
python manage.py evaluate_agent_memory
python manage.py evaluate_answers
python manage.py evaluate_agreements --split test
python manage.py simulate_gateway
```

Hecho con Django 6, Django REST Framework, Channels, PostgreSQL (PostGIS y pgvector), scikit-learn, OpenTelemetry y el SDK de MCP. Corre en Render, con la base de datos y las fotos en Supabase y la web en Vercel.

## Documentación

Además de los documentos enlazados arriba:

- [FRONTEND_API_SPEC.md](docs/FRONTEND_API_SPEC.md): la API, que empieza por la [lista de rutas](docs/FRONTEND_API_SPEC.md#rutas)
- [AGENT_API.md](docs/AGENT_API.md): el asistente dentro de la aplicación, con su cuota, sus tiempos y lo que guarda
- [DEPLOYMENT.md](docs/DEPLOYMENT.md): producción, paso a paso
- [TECHNICAL_DECISIONS.md](docs/TECHNICAL_DECISIONS.md): decisiones, y qué significan los códigos de los comentarios (HU2, IA-04)

## Autor

Anuarth Rincon, [@anuarthr](https://github.com/anuarthr)

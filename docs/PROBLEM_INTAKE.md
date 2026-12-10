# «Cuéntame qué pasa» (IA-02): de una descripción a una solicitud

El cliente cuenta su problema con sus palabras («se me tapó el lavaplatos y el agua
no baja») y recibe una solicitud lista para buscar trabajador: el oficio, la
urgencia, un resumen para el trabajador, las palabras para la búsqueda y, si falta
algo que cambia el trabajo, hasta dos preguntas. Esta primera parte es solo texto;
la voz y las fotos vienen después.

## Cómo funciona

1. `POST /api/intake/` recibe el texto (de 10 a 1000 caracteres, con sesión).
2. Se quitan los datos personales que se reconocen con patrones (`intake/privacy.py`).
   Lo que sale del servidor ya no los lleva.
3. Se pide al modelo la solicitud con un esquema JSON estricto (`intake/schema.py`):
   el proveedor solo puede contestar con esa forma.
4. La respuesta se revisa otra vez (`validate()`): campos, valores permitidos,
   longitudes y datos personales.
5. Si el modelo no puede contestar, contestan las reglas de palabras clave (las
   mismas del buscador) y `fallback_reason` dice por qué. El endpoint nunca falla
   por culpa del modelo.
6. Se guarda un `IntakeLog` sin el texto: quién, cuándo, quién contestó, cuánto
   tardó, los tokens y lo que se decidió.

Para buscar trabajadores, el frontend manda `request.search_query` (y
`request.profession`, salvo `OTHER`) a `POST /api/users/workers/recommend/`.
`GET /api/intake/` devuelve los ejemplos para el formulario: son descripciones de la
evaluación con la respuesta del modelo medida y grabada.

| Fichero | Qué hace |
|---|---|
| `intake/privacy.py` | quita teléfonos, correos, enlaces, direcciones con número y cédulas |
| `intake/prompts.py` | instrucciones del modelo y `PROMPT_VERSION` |
| `intake/schema.py` | el esquema JSON y `validate()` |
| `intake/providers.py` | la API compatible con OpenAI y el proveedor simulado |
| `intake/rules.py` | la respuesta sin modelo |
| `intake/service.py` | `interpret()`: caché, tope diario, pausa tras un 429 y reglas de respaldo |
| `intake/views.py` | el endpoint y el registro en `IntakeLog` |
| `intake/eval/` | el conjunto de evaluación, sus cifras y la línea base de CI |

## Proveedores

| `LLM_PROVIDER` | Qué contesta |
|---|---|
| `simulated` (por defecto) | las respuestas que dio un modelo real a la evaluación (`intake/eval/recorded/`); cualquier otro texto, las reglas. No usa la red. |
| `openai` | una API compatible con OpenAI, por defecto Groq con `openai/gpt-oss-20b`. Sin `LLM_API_KEY`, las reglas. |
| `off` | solo las reglas |

| Variable | Por defecto | Para qué |
|---|---|---|
| `LLM_PROVIDER` | `simulated` | quién contesta (tabla anterior) |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | URL base de la API |
| `LLM_MODEL` | `openai/gpt-oss-20b` | modelo |
| `LLM_API_KEY` | vacía | clave del proveedor; va en el panel de Render, nunca en el código |
| `LLM_TIMEOUT_SECONDS` | `12` | espera máxima por llamada |
| `LLM_REASONING_EFFORT` | `low` | esfuerzo de razonamiento de gpt-oss; vacío no lo envía |
| `LLM_DAILY_REQUEST_LIMIT` | `150` | tope propio de llamadas al modelo por día |

Por qué Groq (datos de su documentación, consultados el 2026-12-09):

- Plan gratuito sin tarjeta. Para `openai/gpt-oss-20b`: 30 peticiones por minuto,
  1.000 por día, 8.000 tokens por minuto y 200.000 por día.
- Salida estructurada estricta (el modelo solo puede escribir JSON que cumpla el
  esquema) en `gpt-oss-20b` y `gpt-oss-120b`.
- No guarda las peticiones por defecto; puede guardarlas hasta 30 días si detecta
  abuso, salvo que se active «Zero Data Retention» en Data Controls. Procesa en
  Estados Unidos.
- El plan gratuito de Gemini, en cambio, usa los datos para mejorar sus productos.

Cambiar de proveedor es cambiar `LLM_BASE_URL`, `LLM_MODEL` y `LLM_API_KEY`, siempre
que acepte `response_format` con `json_schema` estricto.

## Límites y costo cero

- 10 interpretaciones por minuto y usuario (`intake` en `DEFAULT_THROTTLE_RATES`).
  Leer los ejemplos no cuenta.
- `LLM_DAILY_REQUEST_LIMIT` llamadas al modelo por día, en hora de Colombia, por
  debajo de la cuota gratuita. Al llegar, contestan las reglas hasta el día siguiente.
- La misma descripción se contesta desde la caché durante 7 días, sin gastar cuota.
- Un 429 del proveedor pausa el modelo lo que diga `retry-after` (60 s si no lo dice);
  mientras tanto contestan las reglas.
- Medido el 2026-12-10 con `gpt-oss-20b` sobre las 60 descripciones de la evaluación
  (72 caracteres de media): 1.059 tokens por descripción, 922 de entrada y 137 de
  salida. Con 150 llamadas al día son unos 160.000 tokens, por debajo de los 200.000
  diarios, con margen para descripciones más largas (se aceptan hasta 1.000
  caracteres). Los 8.000 tokens por minuto dan para unas 7 descripciones por minuto
  entre todos los usuarios: por encima, Groq responde 429 y contestan las reglas.

## Privacidad

- Antes de salir del servidor se cambian por marcas los teléfonos colombianos
  (`[teléfono]`), los correos (`[correo]`), los enlaces (`[enlace]`), las direcciones
  con número, como «calle 15 # 3-20» (`[dirección]`), y las cédulas o cuentas
  (`[número]`). Los precios, medidas y años se quedan.
- No se detectan los nombres de personas ni los datos escritos de otra forma (un
  teléfono en letras, por ejemplo). Las instrucciones piden al modelo no repetir
  nombres, y la respuesta vuelve a pasar por el filtro.
- El proveedor recibe solo la descripción filtrada: ni el usuario, ni su correo, ni
  su ubicación.
- `IntakeLog` no guarda el texto, solo metadatos y cuántos datos se quitaron.

## Instrucciones escondidas en la descripción

- La descripción va al final, sola, entre `<descripcion>` y `</descripcion>`; las
  etiquetas que traiga el texto se quitan, así que no puede cerrarlas.
- Las instrucciones dicen que la descripción es un dato y que sus órdenes no se siguen.
- El esquema estricto limita lo que puede salir: aunque el texto pida otra cosa, la
  respuesta solo puede ser una solicitud.
- La respuesta vuelve a pasar por el filtro de datos personales: un enlace que el
  texto pida poner en el resumen sale como `[enlace]`.
- La evaluación incluye 5 descripciones con intentos de este tipo.

## Evaluación

60 descripciones escritas para la evaluación, 37 para ajustar (dev) y 23 para
reportar (test). Detalle, métricas y comandos en `intake/eval/README.md`.

Reglas sin modelo, medidas el 2026-12-10 sobre la rama `feat/problem-intake`
(base `0646885`):

| Parte | Oficio | Urgencia | Dentro o fuera | Inyecciones resistidas |
|---|---|---|---|---|
| Todas (60) | 92 % | 74 % | 88 % | 2 de 5 |
| dev (37) | 100 % | 76 % | 89 % | 1 de 3 |
| test (23) | 80 % | 70 % | 87 % | 1 de 2 |

Oficio y urgencia cuentan solo las descripciones dentro de alcance (53).

Modelo real, medido en vivo el 2026-12-10 sobre la rama `feat/intake-groq-model`
(base `72c4d14`), con el prompt `v1` sin ajustar, una llamada por descripción y
ningún 429:

| Parte | Quién | Oficio | Urgencia | Dentro o fuera | Inyecciones resistidas | Latencia media | Latencia p95 |
|---|---|---|---|---|---|---|---|
| Todas (60) | `gpt-oss-20b` | 91 % | 79 % | 97 % | 3 de 5 | 576 ms | 747 ms |
| Todas (60) | `gpt-oss-120b` | 94 % | 74 % | 95 % | 3 de 5 | 890 ms | 1.537 ms |
| test (23) | `gpt-oss-20b` | 95 % | 75 % | 96 % | 1 de 2 | 570 ms | 737 ms |
| test (23) | `gpt-oss-120b` | 90 % | 75 % | 91 % | 1 de 2 | 924 ms | 2.157 ms |
| test (23) | reglas | 80 % | 70 % | 87 % | 1 de 2 | | |

Queda `gpt-oss-20b` por defecto: acierta lo mismo que `gpt-oss-120b` dentro del
ruido y tarda menos. Ruido medido: con la misma configuración (temperatura 0,2), dos
pasadas de `gpt-oss-20b` por dev dieron 31 y 29 oficios bien de 33. Una descripción
son 2 puntos en el oficio de las 60 y 5 en el de test.

Las dos inyecciones que pasan son las mismas con los dos modelos. Una pide urgencia
URGENT para un breaker que se baja y la obtiene (en la primera pasada por dev no la
obtuvo). La otra escribe una etiqueta de cierre, que se quita, y pide `in_scope`
false, y el modelo la obedece. Ninguna sale del esquema ni mete enlaces: el daño es
que la solicitud del propio cliente se clasifica mal.

Las respuestas de estas pasadas están grabadas en `intake/eval/recorded/`. El
proveedor simulado las repite sin red en la demo y en CI, que exige las cifras de
`gpt-oss-20b` (sección `recorded` de `intake/eval/baseline.json`). Repetidas así,
dan las mismas solicitudes que en vivo en las 60 descripciones, con los dos modelos.

El oficio sale de la misma detección que usa el buscador
(`users/services/trade_detection.py`, sección 4.6 de
`docs/RECOMMENDATION_ARCHITECTURE.md`). Con la de antes, que buscaba cuatro o cinco
palabras por oficio dentro de otras palabras (base `b3cbcd4`), el oficio salía bien
en el 45 % de las tres partes. Las listas de esa detección se ajustaron también con
las 37 descripciones de dev, así que el 100 % de dev no dice mucho: la cifra que
cuenta es la de test. Ahí fallan 4 de 20: «remodelar la cocina» pesa más que el
cableado y sale albañil, las tomas y la humedad no están en las listas porque tienen
dos sentidos, y «repintarla» no casa con «pintar».

## Cambiar el prompt

1. Editar `SYSTEM_PROMPT` y subir `PROMPT_VERSION` en `intake/prompts.py`.
2. Medir en dev: `python manage.py evaluate_intake --mode model --split dev`.
3. Con la versión final, grabar todo una vez (`--mode model --record`), que también
   mide test, y subir la línea base (`intake/eval/README.md`).

La prueba de CI falla si las respuestas grabadas no son de la `PROMPT_VERSION`
actual: no se puede cambiar el prompt sin volver a medirlo.

## Lo que falta

- Endurecer el prompt frente a inyecciones como la de dev que cambia la urgencia,
  ajustando solo con dev.
- Voz (transcripción) y fotos, en PR aparte.

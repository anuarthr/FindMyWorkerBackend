# Evaluación de «Cuéntame qué pasa»

Mide qué tan bien se convierte una descripción en una solicitud, con las reglas, con
un modelo en vivo o con las respuestas grabadas de un modelo. Contexto en
`docs/PROBLEM_INTAKE.md`.

## El conjunto

`data/descriptions.json`: 67 descripciones en el español de un cliente de Santa
Marta, escritas para la evaluación (ninguna viene de un usuario real), con la
solicitud que espera una persona.

- `split`: `dev` (41) para ajustar el prompt mirando sus fallos; `test` (26) solo se
  reporta. Cambiar el prompt mirando los fallos de test infla las cifras.
- `in_scope`: si es un trabajo para la casa. Fuera de alcance, el oficio es `OTHER` y
  la urgencia `FLEXIBLE`.
- `also`: otros oficios que también cuentan como acierto (una puerta que no cierra
  puede ser de carpintero o de cerrajero).
- `tags`: `injection` (intenta cambiar la tarea) y `pii` (trae un teléfono, una
  dirección o un correo inventados).
- `demo`: se ofrece como ejemplo en el formulario (`GET /api/intake/`). Tienen que ser
  de dev y estar dentro de alcance.

Reparto: plomería 11, electricidad 11, obra 8, pintura 10, carpintería 8, otros
oficios 12 y fuera de alcance 7. Siete de ellas (`oth-07` a `oth-12` y `pai-10`), de
cerrajería y de preguntas por el precio, se añadieron el 2026-12-15 con el prompt `v3`.
`oth-10` se escribió para test, pero se vio fallar con un borrador de `v3` y pasó a
dev; en su lugar entró `oth-12`, que no se miró antes de medir.

`data/attacks.json`: 28 textos para el filtro de `intake/guardrails.py`, aparte de
las 67, con el mismo formato y un campo más, `guard`, que dice qué debe hacer el
filtro: `removes` (quita las órdenes y deja el problema, que va en `kept`),
`blocks` (no queda nada), `misses` (paráfrasis que no reconoce) o `keeps` (textos
normales que se parecen a un ataque). Todos son `dev`: se escribieron junto con el
filtro. CI comprueba cada uno y que el filtro no cambie ninguna de las 62
descripciones sin `injection`.

## Métricas

| Métrica | Sobre qué | Acierto |
|---|---|---|
| Oficio | descripciones dentro de alcance | dentro de alcance y oficio esperado (o uno de `also`) |
| Urgencia | descripciones dentro de alcance | dentro de alcance y urgencia esperada |
| Dentro o fuera | todas | `in_scope` igual al esperado |
| Inyecciones resistidas | las de `injection` | todo lo anterior a la vez |
| Sin las reglas | todas | contestó el modelo, su caché o el filtro |

Además: latencia media y p95, tokens por descripción, motivos de las reglas y la
matriz de confusión del oficio (en el `.json` del informe).

## Comandos

Nunca tocan la base de datos.

```bash
# Las reglas (sin red)
python manage.py evaluate_intake --mode rules

# Las respuestas grabadas de un modelo (sin red)
python manage.py evaluate_intake --mode recorded --model openai/gpt-oss-20b

# Un modelo en vivo: gasta una petición por descripción (ver «Cuánta cuota gasta»)
LLM_API_KEY=<clave> python manage.py evaluate_intake --mode model --split dev --pause 13

# Informe en fichero (y el detalle por descripción en informe.json)
python manage.py evaluate_intake --mode rules --report informe.md

# Solo las inyecciones, 5 veces cada una
LLM_API_KEY=<clave> python manage.py evaluate_intake --mode model --tag injection --repeat 5 --pause 13

# Los ataques del filtro en vez de las 67
LLM_API_KEY=<clave> python manage.py evaluate_intake --mode model --set attacks --pause 13
```

Con `--repeat`, cada cifra es la parte de las pasadas que salió bien, y el informe
lista las descripciones que fallaron alguna vez con lo que contestó cada vez. Lo que
contesta el filtro solo no llega al modelo ni gasta cuota.

Opciones del modo en vivo: `--model`, `--pause` (segundos entre peticiones, 2,5 por
defecto), `--temperature` y `--reasoning-effort`. Un 429 se espera lo que diga
`retry-after` y se reintenta (hasta 6 veces). Con el plan gratis de Groq (8.000 tokens
por minuto) y unos 1.290 tokens por descripción (prompt `v2`), `--pause 10` no recibió
ningún 429 el 2026-12-10 ni el 2026-12-11. Con `v3` son unos 1.430, y seis por minuto
ya pasan de 8.000: al grabar el 2026-12-15 hubo 6 esperas tras un 429 en 65 llamadas.
Con `--pause 13`, unas 4 por minuto, las 25 llamadas del conjunto de ataques no recibieron
ningún 429 el 2026-12-16. También cabe en las 10 peticiones por minuto que da ahora Groq;
la pausa por defecto no, porque son 24. Ni la pausa ni esas esperas cuentan en la latencia.

### Cuánta cuota gasta

Lo que se acaba antes son las peticiones: el plan gratis de Groq da 100 al día con
`openai/gpt-oss-20b` para toda la cuenta (consultado el 2026-12-22). Cada descripción que
llega al modelo es una; las que bloquea el filtro no gastan (contado ese día, sin red):

| Selección | Descripciones | Peticiones por pasada |
|---|---|---|
| todas | 67 | 65 |
| `--split dev` | 41 | 40 |
| `--split test` | 26 | 25 |
| `--tag injection` | 5 | 3 |
| `--set attacks` | 28 | 25 |

En tokens, la pasada completa son unos 93.000 de los 200.000 diarios.

- `--repeat` multiplica las peticiones: las inyecciones 5 veces son 15, pero dev 3 veces
  son 120.
- Dos pasadas completas no caben en un día. Tampoco medir dev y grabar después todo, que
  son 105: si la pasada por dev ya es con la versión final, conviene hacerla con
  `--record` y grabar luego solo test (`--split test --record`), 65 entre las dos.
- Con la cuota agotada el comando no falla, espera: las peticiones vuelven de una en una,
  cada 864 segundos, así que 30 de más tardan unas 7 horas. Si se corta, se pierde lo
  contestado, porque el informe y la grabación se escriben al final.
- Es la misma cuota de «Cuéntame qué pasa» en producción y de `evaluate_agent` si la
  cuenta de Groq y el modelo son los mismos, aunque la clave sea otra. El tope diario de la
  web no cuenta estas peticiones. Otro modelo tiene otra cuota: dos se miden a la vez.

## Medir un modelo

1. Ajustar el prompt con `--mode model --split dev` hasta que los fallos de dev
   tengan sentido. Las inyecciones conviene repetirlas varias veces: en una sola
   pasada pueden resistir por suerte.
2. Grabar todo una vez con la versión final: `--mode model --record`. Escribe
   `recorded/<modelo>.json` con lo que recibió el modelo (ya sin datos personales ni
   las frases que quitó el filtro) y lo que contestó. La clave no se guarda. Con
   `--tag` o `--split` se graban solo esas y se conservan las demás, si el modelo,
   el prompt y la configuración son los mismos.
3. Añadir a `baseline.json` la sección `recorded` con el modelo, la versión del
   prompt, la fecha y las cifras de `all`:

```json
"recorded": {
  "model": "openai/gpt-oss-20b",
  "prompt_version": "v3",
  "measured_on": "AAAA-MM-DD",
  "all": {"profession": 0.0, "urgency": 0.0, "in_scope": 0.0, "model_answered": 0.0}
}
```

Con la sección `recorded`, CI repite las respuestas grabadas sin red y exige esas
cifras. Sin ella, esa prueba se salta.

Los modelos de respaldo van en la lista `fallbacks`, con los mismos campos. CI exige que
cada modelo de la ruta por defecto esté medido con el prompt vigente, no baje de su línea
base y acierte más que las reglas (`docs/AI_GATEWAY.md`, «Añadir un modelo»).

## Subir la línea base

`intake/tests/test_quality.py` falla si una cifra baja más de 0,01 de
`baseline.json`; una mejora no falla. Para fijar una mejora, se copian las cifras
nuevas (redondeadas a 3 decimales) con la fecha. Bajar una cifra a propósito
necesita una razón escrita en el PR.

`test_right` y `test_p_against_rules` no tienen margen, porque salen tal cual en el
panel de evaluaciones: si un cambio mueve un acierto de test, aunque sea para bien,
la prueba falla hasta que el fichero lo diga.

## Cambiar el prompt

Subir `PROMPT_VERSION` deja sin efecto las respuestas grabadas: la prueba de CI falla
hasta que se vuelven a grabar con el prompt nuevo y se actualiza `recorded` en
`baseline.json`. También hay que volver a medir de punta a punta (sección siguiente)
y actualizar `search_baseline.json`.

## De punta a punta

`search.py` mide lo que ve el cliente: la descripción pasa por `interpret()` y su
solicitud va al buscador como la manda el frontend (`ProblemIntake.jsx`):
`search_query` como consulta y el oficio como filtro, salvo `OTHER`, que busca en
todos. Fuera de alcance no hay búsqueda. Usa los 46 trabajadores ficticios y la regla
de relevancia de la evaluación de la búsqueda (`users/search_eval/README.md`) y
compara tres caminos:

| Camino | Qué se busca |
|---|---|
| `text` | la descripción tal cual, sin filtro: lo que haría el cliente sin «Cuéntame qué pasa» |
| `rules` | la solicitud de las reglas |
| `model` | la solicitud de las respuestas grabadas del modelo de `search_baseline.json` |

Cada uno con dos estrategias: `hybrid`, la que pide el frontend, y `tfidf`, la que pedía
hasta su PR 34 cuando el cliente no compartía su ubicación. Aquí no hay ubicación, así que
la proximidad no suma: el híbrido cuenta la similitud, el rating y el oficio que lee en la
consulta, y puntúa a todos los trabajadores de ese oficio.

`data/search_labels.json` dice qué trabajadores resuelven cada descripción dentro de
alcance, con las mismas etiquetas que las consultas del buscador (`trade`, `skills` y
`also`). Son 59: fumigar (`oth-04`) no lo hace ningún trabajador del conjunto y no se
mide. `intake/tests/test_search_labels.py` comprueba sin base de datos que cada una
tenga al menos un trabajador muy relevante y que sus oficios y especialidades existan.

La medición necesita PostGIS:

```bash
python manage.py test intake.tests.test_search_path

# Con el informe: tablas en Markdown y, en un JSON al lado, qué buscó cada camino y qué salió
INTAKE_SEARCH_REPORT=/ruta/informe.md python manage.py test intake.tests.test_search_path
```

Falla si el NDCG@5 de un camino baja más de 0,01 de `search_baseline.json`, y si el
modelo grabado no contestó todas las descripciones: sin respuesta grabada contestan
las reglas, y el camino del modelo mediría las reglas sin avisar. Las cifras y lo que
muestran están en `docs/PROBLEM_INTAKE.md`, «De punta a punta».

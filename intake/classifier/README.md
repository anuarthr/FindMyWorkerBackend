# Clasificador de oficios (IA-08)

Un modelo pequeño, entrenado aquí, que lee un pedido en español de Colombia y dice qué oficio de la app pide: `PLUMBER`, `ELECTRICIAN`, `MASON`, `PAINTER`, `CARPENTER` u `OTHER` (lo que la app no tiene como categoría: cerrajería, aire acondicionado, electrodomésticos...).

Hoy el oficio lo decide el modelo del proveedor en «Cuéntame qué pasa» y, cuando no hay modelo, las listas de palabras del buscador (`users/services/trade_detection.py`, sección 4.6 de `docs/RECOMMENDATION_ARCHITECTURE.md`). Este paquete mide si un modelo que aprende de ejemplos puede hacer lo mismo sin que nadie escriba listas. La app todavía no lo usa.

| Fichero | Qué hace |
|---|---|
| `data/train.json` | 291 pedidos de entrenamiento con su oficio. |
| `dataset.py` | Carga el entrenamiento y los dos conjuntos de evaluación que ya existían. |
| `model.py` | La línea base: TF-IDF y regresión logística, en seis configuraciones. |
| `evaluate.py` | Elige la configuración en dev, la compara con las reglas y con el modelo grabado, y busca casi copias. |
| `baseline.json` | Las cifras que exige CI. |
| `../management/commands/evaluate_trade_classifier.py` | El comando que imprime el informe. |
| `../tests/test_trade_classifier.py` | Los datos, las métricas con valores calculados a mano y la línea base. |

## Cómo se corre

```
python manage.py evaluate_trade_classifier [--report informe.md] [--json informe.json]
```

No usa la red ni la base de datos. Entrena las seis configuraciones, elige la mejor en dev e imprime dev y test: la configuración elegida, la tabla por fuente, el F1 de cada oficio, la matriz de confusión, los fallos y los pares de textos más parecidos entre entrenamiento y evaluación.

## Los datos

**Entrenamiento** (`data/train.json`): 291 pedidos, ninguno de un usuario real.

| Oficio | Ejemplos |
|---|---|
| PLUMBER | 45 |
| ELECTRICIAN | 45 |
| MASON | 45 |
| PAINTER | 40 |
| CARPENTER | 40 |
| OTHER | 76: cerrajería 12, refrigeración 12, electrodomésticos 12, jardinería 8, vidriería 8, herrería 8, fumigación 7 y otros 9 |

- Los escribió Claude (un modelo de lenguaje de Anthropic) el 2026-12-20. Una persona todavía no los ha revisado.
- Hay casos difíciles a propósito, con palabras de otro oficio: «tapar con cemento los huecos que dejó el electricista» es de albañil y «recargar el gas del aire» es `OTHER`.
- Quien los escribió había leído los conjuntos de evaluación. Se escribieron sin copiarlos, pero la primera versión traía 31 casi copias, una idéntica («el comején se está comiendo el marco de la puerta»). Se reescribieron antes de la primera medición. Ahora una prueba falla si un ejemplo de entrenamiento llega a 0.6 de similitud con uno de evaluación (coseno de los trozos de 3 a 5 letras); el 2026-12-20 el par más cercano daba 0.589 («hacer una cocina integral en melamina» y «cocina integral nueva»). Esa prueba quita las copias, no la influencia de haber visto qué casos salen en la evaluación.

**Evaluación**: los dos conjuntos que ya existían, escritos para el proyecto y no por usuarios reales.

| Partición | Descripciones de «Cuéntame qué pasa» | Consultas del buscador | Total |
|---|---|---|---|
| dev (elegir el modelo) | 37 | 60 | 97 |
| test (solo reportar) | 23 | 40 | 63 |

- De `intake/eval/data/descriptions.json` solo entran las que son un arreglo de la casa: las otras 7 («¿Cuál es la capital de Francia?») no tienen oficio, y si un texto es un arreglo lo decide el resto de «Cuéntame qué pasa».
- `users/search_eval/data/queries.json` distingue más oficios que la app: plomería, electricidad, albañilería, pintura y carpintería pasan a su oficio, y el resto (cerrajería, refrigeración, electrodomésticos, jardinería, herrería y vidriería) a `OTHER`.

## Resultados

Medido el 2026-12-20 (hora de Colombia) sobre `76e9091` con este cambio, scikit-learn 1.8.0 y Python 3.13.2. Los datos y el modelo quedaron fijos antes de la primera medición y no se cambiaron al ver test.

La cifra principal es el F1 macro: el F1 de cada oficio, promediado sin pesos, para que un oficio con pocos ejemplos cuente lo mismo que uno con muchos.

**Configuración elegida en dev:**

| Configuración | F1 macro en dev |
|---|---|
| word C=1 | 0.798 |
| word C=10 | 0.805 |
| char C=1 | 0.856 |
| char C=10 | 0.859 |
| word+char C=1 | 0.853 |
| **word+char C=10** | **0.865** |

`word` son palabras y pares de palabras; `char`, trozos de 2 a 5 letras dentro de cada palabra, que juntan «tubería», «tuberia» y «tuberías». C es lo contrario de la regularización: con C grande el modelo se ajusta más a los ejemplos.

**F1 macro:**

| Método | dev, todas (97) | test, todas (63) | dev, descripciones (37) | test, descripciones (23) |
|---|---|---|---|---|
| Clasificador | 0.865 | 0.892 | 0.837 | 0.911 |
| Reglas (`detect_profession`, `OTHER` si no decide) | 0.972 | 0.819 | 0.977 | 0.825 |
| gpt-oss-20b, respuestas grabadas con el prompt `v3` | | | 0.905 | 1.000 |

Diferencia de F1 macro, clasificador menos reglas, con un intervalo del 95 % por remuestreo pareado (2000 veces, semilla fija):

- dev: de -0.189 a -0.036. Las reglas ganan.
- test: de -0.036 a +0.195. El intervalo contiene el 0.

## Cómo leerlos

- **En dev ganan las reglas, pero no a ciegas.** Sus listas se ajustaron mirando las 60 consultas y las 37 descripciones de dev (sección 4.6 de `docs/RECOMMENDATION_ARCHITECTURE.md`). El clasificador solo usó dev para elegir entre seis configuraciones.
- **En test el clasificador saca más (0.892 frente a 0.819), pero con 63 ejemplos no se puede decir que sea mejor**: el intervalo va de -0.036 a +0.195. Lo que sí se puede decir es que queda a la altura de las reglas sin que nadie escriba listas de palabras.
- **gpt-oss-20b acierta las 23 descripciones de test.** Su prompt se ajustó con las de dev, y cada respuesta es una llamada a un proveedor. El clasificador no llama a nadie: el 2026-12-20, en un portátil (WSL), se entrenó en 2.9 s y respondió los 160 pedidos de evaluación en 32 ms.
- **Aprende las palabras que vio.** «necesito un fontanero» sale electricista: ningún ejemplo de entrenamiento dice «fontanero», y las reglas lo aciertan porque alguien lo puso en la lista. «la llave de la ducha gotea» sale `OTHER` y «el breaker se baja a cada rato», plomero.
- **Más datos ayudan.** Con la mitad del entrenamiento (146 ejemplos), el F1 macro baja a 0.667 en dev y 0.784 en test (medido una vez, el 2026-12-20, fuera del comando). Y con las etiquetas barajadas cae por debajo de 0.4: una prueba lo comprueba.
- **Los datos son sintéticos.** Entrenamiento y evaluación son textos escritos para el proyecto. Las cifras dicen si el clasificador coincide con esas etiquetas, no cómo le iría con pedidos reales.

## Lo que falta

- Un conjunto de test escrito por una persona (40 a 60 pedidos, sin mirar el entrenamiento): sería la primera cifra a ciegas.
- Que una persona revise `data/train.json`.
- Que no responda cuando no está seguro (un umbral de confianza), para dejar esos casos al modelo o a las reglas.
- Otro modelo que entienda frases y no solo palabras (por ejemplo SetFit, que afina un modelo de embeddings con pocos ejemplos). Necesita descargar `torch` y un modelo, y se compararía contra esta línea base.
- Exportarlo a ONNX para que corra en el navegador, y publicarlo en Hugging Face.

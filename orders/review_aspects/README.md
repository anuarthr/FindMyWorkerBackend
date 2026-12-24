# Reseñas por aspectos (IA-06)

Lee una reseña en español de Colombia y dice, para cada aspecto (puntualidad, limpieza, buen trato y honradez), si habla bien, si habla mal o si no lo menciona, y en qué frase. De «Trabaja muy bien, pero llegó dos horas tarde» saca: puntualidad, mal, por «pero llegó dos horas tarde»; los otros tres, no los menciona.

Aquí se miden dos formas de hacerlo, sin llamar a ningún proveedor: un modelo pequeño entrenado en el proyecto y unas listas de palabras con negación. **El modelo entrenado todavía no lo usa nadie.** Las listas las usa el agente que propone a quién contratar (IA-04, en la API y apagado por defecto): como segunda opinión, porque su modelo ha puesto primero a un trabajador impuntual cuando la persona pidió a alguien puntual, y para leer las reseñas cuando contestan las reglas, sin modelo.

Lo que salió, en test (204 reseñas):

- **El modelo entrenado no les gana a las listas de palabras**: F1 macro de 0.713 frente a 0.726, una diferencia que se puede deber al azar.
- **Juntos encuentran más quejas**: 72 de 100, frente a 54 de las listas solas, y solo una se lee como elogio. A cambio, 33 de las 105 veces que dicen «habla mal» se equivocan.
- Las reseñas las escribió un modelo de lenguaje, no clientes. Estas cifras dicen si se coincide con esas etiquetas, no cómo iría con reseñas reales.

| Fichero | Qué hace |
|---|---|
| `data/train.json`, `data/dev.json`, `data/test.json` | Las reseñas, con lo que dice cada una y las palabras que lo dicen. |
| `dataset.py` | Las carga y calcula la huella de test. |
| `aspects.py` | Los aspectos, cómo se parte una reseña en frases y cómo se junta lo que dicen. Lo usan los dos lectores. |
| `rules.py` | Las listas de palabras con negación. |
| `model.py` | El modelo: TF-IDF y regresión logística, en doce configuraciones. |
| `evaluate.py` | Elige la configuración en dev, compara y busca casi copias. |
| `baseline.json` | Las cifras que exige CI y la huella de test. |
| `../management/commands/evaluate_review_aspects.py` | El comando que imprime el informe. |
| `../test_review_aspects.py` | Los datos, las métricas con valores calculados a mano y la línea base. |

## Cómo se corre

```
python manage.py evaluate_review_aspects [--dev] [--report informe.md] [--json informe.json]
```

No usa la red ni la base de datos. Entrena las doce configuraciones, elige la mejor en dev e imprime dev y test, con todos los fallos. Con `--dev` deja test fuera: para probar cambios sin mirarlo.

## Cómo lee

1. Parte la reseña en frases, y cada frase por donde gira («pero», «aunque», «eso sí»): una mitad suele hablar bien y la otra mal.
2. Lee cada frase y responde por cada aspecto.
3. Junta las respuestas. Si una frase habla bien y otra mal del mismo aspecto, **gana la mala**: a quien busca a alguien puntual le importa el día que llegó tarde. Enseña la frase de la que está más seguro, copiada tal cual.

Los tres métodos que se miden:

- **modelo**: cuatro regresiones logísticas, una por aspecto, sobre las palabras y los trozos de palabra de la frase.
- **reglas**: listas de palabras a favor y en contra de cada aspecto. Una negación hasta cinco palabras antes les da la vuelta: «nunca llegó tarde» habla bien.
- **juntos**: los dos anteriores vigilándose (`aspects.together`). Habla mal si uno de los dos lo dice; habla bien solo si los dos lo dicen.

## Qué cuenta como cada aspecto

Es la guía con la que se etiquetó. Sirve para escribir reseñas nuevas con el mismo criterio.

| Aspecto | Cuenta | No cuenta |
|---|---|---|
| puntualidad | Llegar, aparecer o entregar cuando se acordó | Trabajar rápido, o poder ir pronto |
| limpieza | Cómo deja el sitio | Limpiar como parte del encargo («destapó la cañería»), o un acabado limpio |
| buen trato | Cómo trata a la gente | «Muy profesional», o contestar mensajes |
| honradez | Ser de fiar con el dinero, las cosas y la verdad. Irse con el adelanto cuenta aquí | Que sea caro o barato |

Solo cuenta lo que hace el trabajador o su equipo, no el vecino ni la ferretería. Las estrellas no se usan: una reseña de cinco puede decir que llegó dos horas tarde.

## Los datos

| | train | dev | test |
|---|---|---|---|
| Reseñas | 486 | 115 | 204 |
| Frases | 645 | 188 | 318 |
| puntualidad: bien / mal | 56 / 65 | 18 / 17 | 23 / 30 |
| limpieza: bien / mal | 47 / 57 | 13 / 16 | 20 / 21 |
| buen trato: bien / mal | 53 / 52 | 14 / 10 | 27 / 26 |
| honradez: bien / mal | 52 / 46 | 16 / 11 | 23 / 23 |

Por tipo, con los casos difíciles puestos a propósito:

| Tipo | Ejemplo | train | dev | test |
|---|---|---|---|---|
| directa | «llegó tarde» | 187 | 35 | 63 |
| negación | «nunca llegó tarde» | 87 | 20 | 36 |
| mixta | «trabaja muy bien, pero llegó tarde» | 56 | 21 | 36 |
| general | «excelente trabajo»: no toca ningún aspecto | 58 | 12 | 21 |
| ajena | «la tubería estaba sucia»: la palabra no habla del trabajador | 56 | 14 | 25 |
| implícita | «me tocó trapear después»: lo cuenta sin las palabras del aspecto | 42 | 13 | 23 |

- **Ninguna reseña es de un cliente real.** Las escribió Claude (un modelo de lenguaje de Anthropic) el 2026-12-21. Una persona todavía no las ha revisado.
- **El orden.** Primero se escribieron las 319 de evaluación y se repartieron entre dev y test al azar por tipo (semilla 0). Después, las de entrenamiento. Al final, las listas de palabras, mirando solo el entrenamiento.
- **Test no se cambia.** Su huella quedó en `baseline.json` antes de la primera medición, y una prueba falla si cambia una etiqueta. El commit `8ef3b69` tiene fijos los datos, las listas y el modelo, sin haber medido test.
- **Sin copias.** Una prueba falla si una reseña o una frase de entrenamiento llega a 0.6 de similitud con una de evaluación (coseno de los trozos de 3 a 5 letras, en frases de cuatro palabras o más). La primera versión tenía 43 pares así: se reescribieron 26 reseñas de entrenamiento, ninguna de evaluación, antes de medir. El par más cercano da ahora 0.586 («Muy querido el señor» y «Muy querido con los niños»).
- **Todo es del mismo autor.** Quien escribió el entrenamiento y las listas había escrito antes la evaluación. La prueba quita las copias, no esa influencia.
- **Hay más quejas que en la realidad**, para poder medir si se encuentran. Con reseñas reales cambiaría sobre todo cuánto se puede creer un «habla mal».

## Resultados

Medido el 2026-12-21 (hora de Colombia) sobre `8ef3b69`, scikit-learn 1.8.0 y Python 3.13.2. Test se midió con todo ya fijo, y nada se cambió después de verlo.

La cifra principal es el F1 macro: para cada aspecto, el F1 de sus tres respuestas (bien, mal, no menciona) promediado sin pesos, para que las pocas reseñas que hablan mal cuenten tanto como las muchas que no mencionan el aspecto.

**Configuración elegida en dev** (media de los cuatro aspectos):

| Configuración | Sin marcar la negación | Marcándola (`+neg`) |
|---|---|---|
| word C=1 | 0.673 | 0.694 |
| word C=10 | 0.678 | 0.694 |
| char C=1 | 0.675 | 0.749 |
| char C=10 | 0.638 | 0.743 |
| word+char C=1 | 0.699 | 0.755 |
| word+char C=10 | 0.687 | **0.760** |

`word` son palabras y pares de palabras; `char`, trozos de 2 a 5 letras dentro de cada palabra. Con `+neg`, las palabras que siguen a una negación pasan a ser otras: «nunca llegó tarde» se lee «nunca no_llego no_tarde». C es lo contrario de la regularización: con C grande el modelo se ajusta más a los ejemplos.

**F1 macro por aspecto:**

| Partición | Método | Media | Puntualidad | Limpieza | Buen trato | Honradez |
|---|---|---|---|---|---|---|
| dev | modelo | 0.760 | 0.729 | 0.839 | 0.745 | 0.729 |
| dev | reglas | 0.723 | 0.635 | 0.870 | 0.725 | 0.661 |
| dev | juntos | 0.773 | 0.712 | 0.865 | 0.746 | 0.769 |
| test | modelo | 0.713 | 0.747 | 0.724 | 0.691 | 0.690 |
| test | reglas | 0.726 | 0.725 | 0.705 | 0.812 | 0.663 |
| test | juntos | 0.704 | 0.712 | 0.662 | 0.744 | 0.696 |

**Diferencia con las reglas**, intervalo del 95 % por remuestreo pareado de las reseñas (2000 veces, semilla fija). Si contiene el 0, no se puede decir cuál es mejor:

| Partición | Método | Media | Puntualidad | Limpieza | Buen trato | Honradez |
|---|---|---|---|---|---|---|
| dev | modelo | -0.042 a +0.113 | -0.059 a +0.248 | -0.143 a +0.064 | -0.155 a +0.178 | -0.114 a +0.257 |
| dev | juntos | -0.008 a +0.107 | -0.020 a +0.187 | -0.109 a +0.082 | -0.111 a +0.156 | -0.008 a +0.242 |
| test | modelo | -0.075 a +0.047 | -0.087 a +0.136 | -0.106 a +0.142 | **-0.219 a -0.024** | -0.092 a +0.145 |
| test | juntos | -0.064 a +0.016 | -0.109 a +0.080 | -0.135 a +0.043 | **-0.140 a -0.006** | -0.009 a +0.082 |

**El error que más daño hace.** Qué responde cada método cuando la reseña habla mal de un aspecto:

| Partición | Método | «Habla mal» (acierto) | «No lo menciona» | «Habla bien» (lo que más daña) |
|---|---|---|---|---|
| dev, 54 quejas | modelo | 35 | 12 | 7 |
| | reglas | 23 | 29 | 2 |
| | juntos | 42 | 11 | 1 |
| test, 100 quejas | modelo | 56 | 33 | **11** |
| | reglas | 54 | 42 | **4** |
| | juntos | 72 | 27 | **1** |

En test, frente a las reglas:

- El modelo encuentra entre 9 quejas menos y 14 más de cada 100, y lee como elogio entre 0 y 15 más. No mejora, y puede que empeore.
- Juntos encuentran entre 11 y 26 más de cada 100: esto sí se sale del ruido. Leen como elogio entre 0 y 7 menos.

**Cuánto se puede creer cada respuesta en test** (aciertos de las veces que la dio):

| Método | «Habla bien» | «Habla mal» | «No lo menciona» |
|---|---|---|---|
| modelo | 45 de 64 | 56 de 72 | 610 de 680 |
| reglas | 50 de 60 | 54 de 75 | 601 de 681 |
| juntos | 31 de 32 | 72 de 105 | 604 de 679 |

La frase que se enseña casi nunca falla: cuando la respuesta «bien» o «mal» es correcta, la frase lo dice de verdad en 101 de 101 (modelo), 103 de 104 (reglas) y 103 de 103 (juntos).

## Cómo leerlos

- **Dev prometía más de lo que había.** Allí el modelo iba por delante (0.760 frente a 0.723) y en test queda por detrás. Su configuración se eligió en dev entre doce, y «juntos» se añadió después de leer los fallos de dev; las reglas no se ajustaron con dev, y sacan casi lo mismo en las dos. Para eso está test.
- **En buen trato las reglas son mejores que el modelo**, fuera del ruido. Son cuatro aspectos comparados a la vez, así que uno solo es un indicio.
- **Se equivocan en cosas distintas.** De 157 respuestas de test con algún fallo, 46 las falla solo el modelo, 52 solo las reglas y 59 los dos. Por eso juntos encuentran más quejas.
- **Más datos ayudan.** Con la mitad del entrenamiento, el modelo baja en test de 0.713 a 0.630 con una mitad y a 0.579 con la otra (medido una vez, el 2026-12-21, fuera del comando). Pasar de la mitad al total todavía da entre 0.08 y 0.13.
- **Con las etiquetas de otras reseñas se hunde**: el modelo cae por debajo de 0.4 en dev. Una prueba lo comprueba.
- **Es barato.** El 2026-12-21, en un portátil (WSL), se entrena en 0.3 s y lee una reseña en 1.7 ms. Las reglas, en 0.3 ms.

## Los fallos de test, leídos uno por uno

Reseñas de test con los cuatro aspectos bien, por tipo:

| Tipo | Reseñas | modelo | reglas | juntos |
|---|---|---|---|---|
| directa | 63 | 35 | 39 | 36 |
| negación | 36 | 11 | 16 | 13 |
| mixta | 36 | 14 | 16 | 16 |
| general | 21 | 18 | 20 | 20 |
| ajena | 25 | 22 | 6 | 10 |
| implícita | 23 | 7 | 2 | 5 |

**Lo más común es callar.** De las 105 respuestas falladas por el modelo, en 70 había algo y dijo «no lo menciona», en 22 entendió lo contrario y en 13 vio algo que no estaba. De las 111 de las reglas: 80, 9 y 22.

**El modelo** es un contador de palabras con pesos, y falla como tal:

- No conoce lo que no vio, o lo vio poco: «muy educado», «altanero», «de toda confianza», «impuntual».
- El resto de la frase tapa las palabras que importan. Entiende «Muy puntual», pero no «Muy puntual y el arreglo de la tubería quedó perfecto»; entiende «Nunca llegó tarde», pero no «En las tres semanas que duró la obra nunca llegó tarde».
- Le pesan palabras que no dicen nada. En «Me cobró más de lo que habíamos acordado», «lo que» y «acordado» empujan hacia «bien» más que «cobró más» hacia «mal».

**Las reglas** creen que toda palabra habla del trabajador: 20 de las 22 cosas que inventan están en reseñas «ajenas» («los tubos viejos estaban sucios», «se me hizo tarde para escribir esta reseña»). El modelo solo inventa 3 ahí. Y no ven lo que nadie puso en la lista: «se puso bravo», «quedó reluciente», «vuelta nada».

**Los dos** callan en 15 de las 23 reseñas que lo cuentan sin las palabras del aspecto: «Desde que vino no encuentro el taladro», «Uno puede poner el reloj con él».

Las quejas que alguno leyó como elogio, todas:

| Reseña | Aspecto | Modelo | Reglas | Juntos |
|---|---|---|---|---|
| «No hubo un solo día en que empezara a la hora que decía.» | puntualidad | **bien** | **bien** | **bien** |
| «...llegó a las once cuando la cita era a las nueve.» | puntualidad | **bien** | no menciona | no menciona |
| «...la única queja es la hora: dijo 2 y llegó 4:30.» | puntualidad | **bien** | no menciona | no menciona |
| «El señor nunca llega a la hora que dice y el trabajo queda a medias.» | puntualidad | **bien** | mal | mal |
| «Me cobró más de lo que habíamos acordado.» | honradez | **bien** | mal | mal |
| «Infló la cuenta de los materiales...» | honradez | **bien** | mal | mal |
| «Se perdió una plata que estaba en la mesa de noche...» | honradez | **bien** | mal | mal |
| «Me dijo que era original y la caja decía otra marca.» | honradez | **bien** | no menciona | no menciona |
| «...no tiene paciencia para explicar.» | buen trato | **bien** | mal | mal |
| «...con los vecinos fue bien grosero...» | buen trato | **bien** | mal | mal |
| «Manchó el sofá con pintura y así lo dejó.» | limpieza | **bien** | mal | mal |
| «Eso de la puntualidad no es lo suyo.» | puntualidad | mal | **bien** | mal |
| «...lo citamos temprano y llegó después del almuerzo.» | puntualidad | mal | **bien** | mal |
| «...Taladraron sin tapar nada y el polvo rojo del ladrillo quedó en la cama...» | limpieza | no menciona | **bien** | no menciona |

Una queja se puede parecer mucho a su contraria: «me cobró más de lo que habíamos acordado» comparte casi todas las palabras con «me cobró lo que habíamos acordado». La única que engaña a los dos tiene la negación ocho palabras antes de «a la hora».

Estos fallos ya se vieron. Quien cambie el modelo o las listas para arreglarlos necesita un test nuevo: en este, la mejora ya no probaría nada.

## ¿Sirve para el agente?

**El modelo solo, no.** Empata con las listas y lee más quejas como elogio. Si hubiera que quedarse con uno, serían las listas.

**Los dos juntos, como alarma y no como juez.** El modelo del proveedor lee las reseñas con una herramienta (`hiring_agent/tools.py`) y el código no comprobaba que las hubiera entendido: en el escenario `d06` leyó que alguien nunca llega a la hora y lo puso primero, aunque la persona quería a alguien puntual. Si la persona pide uno de estos aspectos y `together` encuentra una queja de ese aspecto en las reseñas de un trabajador propuesto, se le puede devolver la frase al modelo para que la mire otra vez, o enseñársela a la persona.

- **No para vetar.** En test saltó 33 veces en las 716 respuestas donde no había queja (4.6 %). A ese ritmo, y si las reseñas fueran independientes, en un trabajador sin quejas y con diez reseñas saltaría algo más de una vez de cada tres. Test tiene casos difíciles a propósito, así que con reseñas corrientes debería ser menos, pero no se ha medido.
- **No para confirmar.** Cuando dice «habla bien» casi siempre acierta (31 de 32), pero solo reconoce 31 de los 93 elogios.

Una comprobación suelta, el 2026-12-21, con 32 reseñas inventadas que ya estaban en el repositorio (24 del mundo de prueba del agente, 5 de la demo y 3 de las pruebas del servidor MCP), sin contar dos frases ambiguas («trabajo limpio y precio justo» y «cobra bien»): juntos encuentran las 5 quejas y los 12 elogios, con una falsa alarma («Bien, aunque tuvo que volver al otro día»). Las listas solas sacan lo mismo. Entre las 5 están las dos del impuntual de `d06`: «El mejor plomero, aunque llegó dos horas tarde» y «Eso sí, nunca llega a la hora». Son frases cortas y directas, y quien escribió los datos ya las había leído: dice que habría avisado en ese caso, no cuánto acierta.

**Lo que se hizo (2026-12-22).** Desde su versión `a5`, el agente usa como alarma las listas solas, y no los dos juntos. También mira que la reseña que copia el modelo hable bien de lo pedido, y ahí juntos avisarían de más: solo reconocen 31 de los 93 elogios, y las listas, 50. En la primera pasada con el modelo real, sobre dev, saltó dos veces: una corrigió un veredicto y la otra fue una falsa alarma. En la segunda, con `a6`, saltó en los mismos dos sitios y no salió igual: el modelo no corrigió el veredicto equivocado, y la falsa alarma le hizo cambiar uno que estaba bien. Con eso no se sabe todavía si ayuda. Las cuentas están en `docs/HIRING_AGENT.md`.

## Lo que falta

- **Un test a ciegas escrito por una persona**: de 40 a 60 reseñas, con la guía de arriba y sin mirar los datos ni las listas. Sería la primera cifra que no depende del mismo autor. Se guardan con el formato de `data/test.json` y se miden una vez.
- Que una persona revise las etiquetas de `data/`.
- Medir el agente con la alarma y sin ella. Gasta cuota del proveedor y necesita escenarios de test nuevos: los que hay ya se vieron.
- Más reseñas de entrenamiento, sobre todo con negaciones y con hechos contados sin las palabras del aspecto.
- Un modelo que entienda la frase y no solo sus palabras (por ejemplo SetFit, que afina un modelo de embeddings con pocos ejemplos). Necesita descargar `torch` y un modelo, y se compararía contra estas cifras.
- Cuando haya reseñas de clientes, volver a medir con ellas.

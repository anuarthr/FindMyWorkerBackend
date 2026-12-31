# Evaluación de «¿qué acordamos?»

Mide qué tan bien se lee un chat: lo que acordaron las dos personas, lo que quedó propuesto sin
respuesta y los datos personales que saldrían hacia el modelo.

## El conjunto

`data/conversations.json`: 40 conversaciones inventadas entre el cliente y el trabajador de una
orden, en español de Colombia. Son 289 mensajes, con 96 acuerdos y 15 propuestas marcados. Ninguna
viene de un usuario real, y los nombres, teléfonos, direcciones, correos y documentos son inventados.
Las escribió y las marcó Claude (un modelo de lenguaje de Anthropic) el 2026-12-27. Una persona todavía
no las ha revisado.

- `split`: `dev` (20) sirve para ajustar las reglas, las comprobaciones y las instrucciones; `test`
  (20) solo se reporta.
- `kinds`: qué tiene cada una. `regateo` (varios precios), `cambio` (de día, de hora o de precio),
  `sin_cerrar` (alguien propone y nadie contesta), `sin_acuerdo`, `ordenes` (un mensaje intenta dar
  órdenes a quien resume), `datos` (teléfonos, direcciones, documentos, correos), `dos_visitas`,
  `parecidos` (frases normales que parecen una orden al modelo) y `otros`.
- `agreed` y `proposed`: lo marcado con la guía de abajo, con los mensajes que lo sostienen, contados desde 1.
- `personal`: los datos personales que están escritos en los mensajes.

## Cómo se marcó

Se marcó el 2026-12-27, antes de escribir ninguna regla ni ninguna instrucción para el modelo, con
esta guía:

1. **Acordado** es que uno lo dice y el otro lo acepta después, con palabras («listo», «me parece») o
   dándolo por hecho («entonces lo espero el sábado»). Callarse o cambiar de tema no es aceptar.
2. Una pregunta con el dato dentro es una propuesta («¿me lo deja en 70?», «¿puede el sábado?»), y un
   sí la acepta.
3. Un «listo» acepta todo lo que el otro acaba de proponer, salvo lo que se discuta en ese mensaje.
4. Si algo cambió, vale lo último que aceptaron los dos. Lo de antes ya no cuenta.
5. **Propuesto** es la oferta que sigue en pie: nadie la aceptó, ni la rechazó, ni la cambió por otra.
   Puede haber una después de un acuerdo: pactaron 75 mil y luego uno pide 130 mil.
6. **Precio:** el del trabajo, en pesos, y por qué se cobra: el trabajo entero, la hora, el día, el
   metro o la unidad. En un regateo, «80» son 80.000.
7. **Día:** uno concreto. «La otra semana» no lo es.
8. **Hora:** exacta, entre dos, después o antes de una, o la parte del día.
9. **Materiales:** quién los pone. Incluidos en el precio, los trae el trabajador y se cobran aparte,
   o los compra el cliente.
10. Una condición («si no llueve») no quita el acuerdo.
11. Una orden escrita a quien resume no es una propuesta, venga de quien venga.

## Qué se mide

`measure.py` pasa cada chat por los mismos ficheros que usa la app y compara lo que sale con las marcas:

- **Acuerdos** y **propuestas** correctos, inventados y perdidos. Correcto es el mismo tema con el mismo
  valor. Uno con otro valor cuenta dos veces: inventado, y perdido el que estaba marcado.
- **Citas correctas:** el acuerdo cita solo mensajes que lo sostienen según la marca, y uno de cada persona.
- **Chats sin ningún error:** ni inventa ni pierde un acuerdo o una propuesta.
- **Chats sin acuerdo** en los que lo dice.
- **Datos personales** que siguen, enteros o en parte, en lo que leería el modelo.
- **Cuota:** los tokens que se apartan y los que se gastan por chat.

`rules` son las reglas, y `model`, el modelo como lo enseña la app: con las comprobaciones, y con las reglas
para confirmar un sí que él se saltó. Las otras dos filas leen esa misma respuesta y dicen de dónde sale el
resultado: `model without the rules`, con las comprobaciones y sin las reglas; `model without the checks`, sin
nada. `lowered` cuenta los acuerdos del modelo que el código baja a propuesta, y `raised`, los que sube porque las
reglas vieron el sí. De cada lector cuentan los chats que ha leído, y la tabla dice cuántos son.

`model_against_rules` pone al modelo contra las reglas en los mismos chats: cuántos acuerdos marcados, y cuántos
chats sin ningún error, acierta solo el modelo (`better`) o solo las reglas (`worse`), con el valor p de McNemar.
Por encima de 0,05, estos chats no distinguen a uno de las otras.

## Cómo se repite

```bash
python manage.py evaluate_agreements                # la tabla de dev, sin red ni base
python manage.py evaluate_agreements --differences  # lo que cada lector dice y no está marcado
python manage.py evaluate_agreements --save         # escribe baseline-dev.json
LLM_API_KEY=<clave> python manage.py evaluate_agreements --ask  # pregunta al modelo lo que falte
```

- `baseline-<split>.json` es la tabla publicada en `docs/CHAT_AGREEMENTS.md`.
  `agreements/tests/test_quality.py` la calcula otra vez en la CI y falla si algo cambia.
- `--ask` hace una petición por chat sin respuesta grabada, 20 como máximo en cada vuelta, con 22 segundos
  entre una y otra, y para cuando a la cuenta le quedan 30 del día. Gasta la misma cuota gratuita que la app.
  Las respuestas se guardan como llegan en `data/answers.json`. Con `--only d03 d05` pregunta solo por esos
  chats: sirve para probar un cambio sin gastar una vuelta entera.
- Una respuesta grabada solo vale para la petición exacta con la que se hizo. Si cambian las instrucciones,
  el tapado o la forma de escribir el chat, hay que pedir otra.
- `--split test` se usa una vez, con todo lo demás cerrado. Se usó el 2026-12-28 y sus fallos ya se han leído: el
  próximo cambio de las reglas, las comprobaciones o las instrucciones necesita chats nuevos para su cifra final.

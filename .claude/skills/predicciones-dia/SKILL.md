---
name: predicciones-dia
description: 'Genera las predicciones de un dia de Lima: sincroniza resultados, calendario y cuotas, corre el modelo en las 29 ligas, Champions, Europa League y Conference League, y entrega los HTML con lineas de ganador 1X2, goles, corners y tarjetas, mas los picks EV>0. Usar siempre que el usuario pida las predicciones, lineas, picks o el entregable de hoy, de manana o de una fecha, o diga "corre lo del dia", aunque no mencione el HTML. No usar para armar combinadas (voletas) ni para liquidar resultados.'
argument-hint: "[AAAA-MM-DD] [con telegram]"
---

# Predicciones del dia

Produce estos archivos en `picks_log/`:

- `ENTREGABLE_<fecha>.html`: 29 ligas, con 1X2, ambos marcan, goles, corners, tarjetas y picks EV>0.
- `ENTREGABLE_UEFA_<id>_<fecha>.html`: uno por competicion UEFA que juegue ese dia: Champions (2), Europa League (5) y Conference
  League (2286). Traen 1X2, goles, corners y tarjetas. Solo probabilidades, porque el plan de la API no trae cuotas para ellas.

Sin argumento, la fecha es **hoy en hora de Lima**. Todos los `--date` significan dia de Lima, no UTC.

## 1. Antes de correr

Revisa estas tres cosas, porque un error aqui no da ningun aviso despues:

- **Partidos ya empezados.** Los scripts solo predicen partidos `NS`. Si el dia ya arranco, los que empezaron no saldran.
- **Archivos existentes de esa fecha.** Si ya hay `predictions_<fecha>.json` o `picks_<fecha>.json`, no los sobrescribas sin
  preguntar. `picks_<fecha>.json` es el registro con el que luego se mide el ROI real, y volver a correr tambien borra de los
  archivos los partidos que ya empezaron. Para actualizar un partido, por ejemplo al anunciarse el arbitro, usa la seccion 5.
- **Telegram.** `generate_picks_per_league` envia un mensaje al terminar. Envialo solo si el usuario lo pidio. Si no lo dijo,
  preguntale antes de empezar, porque la corrida es larga y no conviene interrumpirla por eso.

## 2. Correr

Ejecuta desde la carpeta del repo, en este orden. Tarda cerca de 1 hora con 11 partidos de ligas (unos 30 minutos las predicciones y
25 los picks), y cada competicion UEFA suma entre 6 y 15 minutos, asi que correlo en segundo plano y guarda la salida en `logs/diario_<fecha>.log`.

Pon `PYTHONIOENCODING=utf-8` en toda la corrida. Sin eso, los nombres de equipos con caracteres especiales pueden hacer fallar
el script a mitad de camino.

```bash
.venv/Scripts/python.exe -m scripts.sync_fixture_results
.venv/Scripts/python.exe -m scripts.ingest_fixtures_for_date --date <fecha>
.venv/Scripts/python.exe -m scripts.sync_fixture_results
.venv/Scripts/python.exe -m scripts.ingest_live_odds --date <fecha>
.venv/Scripts/python.exe -m scripts.generate_full_predictions --date <fecha>
.venv/Scripts/python.exe -m scripts.generate_picks_per_league --date <fecha>
.venv/Scripts/python.exe -m scripts.predict_european_competition --league-id 2 --date <fecha>
.venv/Scripts/python.exe -m scripts.predict_european_competition --league-id 5 --date <fecha>
.venv/Scripts/python.exe -m scripts.predict_european_competition --league-id 2286 --date <fecha>
.venv/Scripts/python.exe -m scripts.build_matchday_report --date <fecha>
.venv/Scripts/python.exe -m scripts.build_uefa_report --league-id 2 --date <fecha>
.venv/Scripts/python.exe -m scripts.build_uefa_report --league-id 5 --date <fecha>
.venv/Scripts/python.exe -m scripts.build_uefa_report --league-id 2286 --date <fecha>
```

- **El segundo `sync_fixture_results` es necesario.** `ingest_fixtures_for_date` reescribe con goles NULL los partidos que ya
  estan en esa ventana.
- **Para no enviar Telegram,** vacia la variable solo en ese comando:
  `TELEGRAM_BOT_TOKEN= .venv/Scripts/python.exe -m scripts.generate_picks_per_league --date <fecha>`.
- **Sin una competicion UEFA ese dia,** `predict_european_competition` imprime 0 partidos y no crea archivo. Omite su
  `build_uefa_report` y dilo. Lo normal es Champions martes y miercoles, Europa y Conference jueves, pero no lo asumas: corre las tres.
- **Sin partidos de ligas,** omite tambien los pasos de ligas que dependan de ellos. Reporta el dia como vacio, no como fallo.
- **Si la base esta bloqueada** por otro proceso, espera y dilo. No la copies ni fuerces la apertura.
- **Si falla un paso,** detente y revisa antes de seguir: un HTML generado con cuotas o resultados viejos se ve normal.

Usa `build_matchday_report`. `build_full_entregable` escribe el mismo archivo con otro formato y lo pisaria.

## 3. Comprobar antes de entregar

Que el script termine no prueba que el resultado este bien. Lee el log y comprueba:

1. **Faltantes.** Compara los partidos `NS` de la fecha en la base con los de `predictions_<fecha>.json`, y busca
   `ERROR al predecir`. Nombra cada partido que falte y por que.
2. **Mercados completos.** Cada partido debe traer 1X2, `goals.total_over`, `corners.total_over` y `cards.total_over`.
3. **Equipos colapsados.** Si varios partidos de una misma liga dan el mismo 1X2, el modelo cayo al promedio de liga. Ya ocurrio en
   Champions el 3 de noviembre y en Europa y Conference el 5: reportalo, no lo entregues como normal. Champions todavia puede
   caer en esto, porque conserva el corte de `min_matches`.
4. **Cuotas.** Compara `Fixtures NS con cuotas` con el total de partidos. Un partido sin cuotas conserva sus lineas, pero no
   puede dar picks.
5. **Arbitro.** Cuenta los `referee_id` vacios. Sin arbitro, tarjetas corre con un valor por defecto.
6. **HTML.** El numero de tarjetas `id="f` de cada HTML debe coincidir con su JSON.

## 4. Entregar

Empieza con los enlaces a los dos HTML. Sigue con:

- Partidos por competencia y primera hora de Lima.
- Picks EV>0, si los hay.
- Todo lo que encontraste en el paso 3, o una frase de que paso sin problemas.
- Si se envio Telegram o no.

Manten visibles estas advertencias, porque el usuario decide con estos numeros:

- Los picks no son recomendacion de rentabilidad. El mercado le gana al modelo en log-loss en todas las ligas.
- En Champions, el local sale subestimado, y ambos marcan y el empate salen altos. Una correccion se probo el 4 de noviembre de
  2026 y no se valido (`picks_log/DIAGNOSTICO_CHAMPIONS_2.md`). Corners no muestra habilidad clara. No corrijas estas
  probabilidades a mano en el entregable.
- En Europa League y Conference League, el modelo de goles es una excepcion aprobada por el usuario el 5 de noviembre de 2026, **no
  validada** (`scripts/uefa_goals_model.py`, `picks_log/DIAGNOSTICO_EUROPA_LEAGUE_5.md`, `picks_log/DIAGNOSTICO_CONFERENCE_2286.md`).
  Mejora el log-loss 1X2, pero incumplio el criterio. El local sigue subestimado, y en Conference las probabilidades pueden salir
  demasiado marcadas. No hay cuotas para contrastarlas.
- En las competiciones UEFA, corners y tarjetas son fragiles: cambiar solo el orden de las filas de entrenamiento movio hasta 6 puntos
  sus probabilidades (hallazgo del 5 de noviembre de 2026). Ahora la corrida es repetible, pero esa sensibilidad sigue. No des
  importancia a diferencias pequenas en esos mercados.

No uses Telegram, artifacts ni otros canales si el usuario no los pidio. Para combinadas sobre estos HTML, esta `/voletas`.

Di cuantos partidos tienen arbitro anunciado y XI confirmado, a que hora se consulto, y si conviene volver a correr alguno.

## 5. Corrida manual cerca del partido

Cada HTML muestra en la cabecera y en cada partido el arbitro y el XI, consultados al generar ese HTML. Para refrescar solo ese
estado, sin recalcular, vuelve a correr `build_matchday_report` o `build_uefa_report`, que tardan segundos.

- **`Arbitro anunciado despues de predecir: volver a correr`:** corre los comandos de abajo con ese `fixture_id`. Cambia tarjetas y
  sus picks.
- **`Arbitro sin anunciar`:** tarjetas usa un valor por defecto. Revisa mas cerca del partido.
- **`XI sin confirmar (hay uno probable)`:** la API publica titulares probables horas antes. Solo es oficial con `XI confirmado`
  (metadata `type_id` 572 de la API).
- **XI y modelo:** el XI se muestra para decidir a mano, pero **el modelo todavia no lo recibe en vivo**. Volver a correr por el XI
  no cambia ninguna probabilidad. No le digas al usuario que lo hace.

Para las ligas:

```bash
.venv/Scripts/python.exe -m scripts.ingest_fixtures_for_date --date <fecha>
.venv/Scripts/python.exe -m scripts.sync_fixture_results --catchup-days 0
.venv/Scripts/python.exe -m scripts.generate_full_predictions --date <fecha> --fixture-ids <id>
.venv/Scripts/python.exe -m scripts.generate_picks_per_league --date <fecha> --fixture-ids <id>
.venv/Scripts/python.exe -m scripts.build_matchday_report --date <fecha>
```

Para una competicion UEFA, que lee el arbitro directo de la API:

```bash
.venv/Scripts/python.exe -m scripts.predict_european_competition --league-id <liga> --date <fecha> --fixture-ids <id>
.venv/Scripts/python.exe -m scripts.build_uefa_report --league-id <liga> --date <fecha>
```

`--fixture-ids` mezcla el resultado sin borrar los demas partidos, y `generate_picks_per_league` no envia Telegram en este modo. Un
partido ya empezado no se recalcula. Di que cambio en sus probabilidades y picks.

---
name: liquidar-dia
description: 'Liquida los picks y las voletas de un dia contra los resultados reales y entrega un resumen en HTML con picks, voletas, modelo contra resultados y acumulados. Usar siempre que el usuario pida liquidar, cerrar el dia, el resumen del dia, o pregunte como nos fue, como quedaron los picks o las voletas de una fecha, aunque no mencione el HTML. No usar para generar predicciones (predicciones-dia) ni para armar voletas (voletas).'
argument-hint: "[AAAA-MM-DD]"
---

# Liquidar el dia

Produce `picks_log/RESUMEN_<fecha>.html`, con los picks, las voletas, el modelo contra los resultados de todos los partidos y los
acumulados. Sin argumento, la fecha es **hoy en hora de Lima**.

Esta skill consulta la API y escribe solo en `picks_log/`. No toca la base ni envia Telegram.

## 1. Correr

Ejecuta desde la carpeta del repo, con `PYTHONIOENCODING=utf-8`, para evitar fallos con nombres de equipos:

```bash
.venv/Scripts/python.exe -m scripts.settle_picks --date <fecha>
.venv/Scripts/python.exe -m scripts.settle_voletas --date <fecha>
.venv/Scripts/python.exe -m scripts.build_resumen_dia --date <fecha>
```

- **Sin voletas ese dia,** `settle_voletas` termina con error `No hay voletas`. Continua con el resumen y dilo.
- **Sin picks ese dia,** `settle_picks` avisa que no existe el archivo. Continua igual.
- **Se puede repetir.** Las tres recalculan la fecha completa, asi que volver a correr tras los partidos pendientes no duplica nada.
- **Si un error trae una URL,** no la copies en tu respuesta: los errores de httpx incluyen el token de la API.

## 2. Comprobar antes de entregar

1. **Pendientes.** Mira el aviso `Resumen parcial`. Para cada partido sin resultado, di si aun no termina o si esta postergado o
   suspendido. Un partido postergado no cuenta como perdido: queda pendiente.
2. **Resultados imposibles.** Revisa marcadores y totales raros, como goles inflados o corners en 0, contra la respuesta cruda de la
   API antes de reportarlos. Asi aparecieron el bug de `2ND_HALF` y un POST 0-0 liquidado como derrota.
3. **Cuentas.** Los picks y voletas del HTML deben coincidir con `settlement_<fecha>.json` y `voletas_liquidacion_<fecha>.json`.
4. **Faltantes.** Si no hay `predictions_<fecha>.json` o `predictions_uefa_<id>_<fecha>.json` (2, 5 o 2286), esa parte del modelo no
   sale. Dilo solo si esa competicion jugo ese dia.

## 3. Entregar

Empieza con el enlace al HTML y el balance en pocas lineas:

- Picks: ganados, perdidos, profit y ROI del dia.
- Voletas: ganadas sobre liquidadas, y patas acertadas contra las esperadas. Las que no tienen cuota real no tienen profit: dilo.
- Patas al limite de la linea y lo que aun esta pendiente.
- Acumulado de picks y voletas, aclarando que el ROI de voletas solo refleja las fechas con cuota real.

Un dia no prueba nada, sea bueno o malo. No lo presentes como validacion ni propongas cambios al modelo por un solo dia. Si ves algo
que valga la pena investigar, nombralo como hipotesis para `/validar-hipotesis`.

Para el analisis detallado de voletas (cuota jugada contra cierre, por `respaldo` y por tesis), sigue la seccion 7 de `/voletas`.
Este resumen no lo cubre.

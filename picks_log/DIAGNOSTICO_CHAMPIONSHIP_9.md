# Diagnóstico Championship (9) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners/1X2 y 1 ventana (única con cuota de Cards confiable) para Cards.
Conclusión:

- **Corners: señal negativa robusta y consistente -- dejar de servir este
  mercado.** Negativo en las 3 ventanas (-12.30%, -5.32%, -7.26%), en
  ambos lados (Over y Under) en cada ventana, y sigue negativo probando
  las 3 features prestadas de la Ronda 2. Es el hallazgo más limpio de
  todo el proceso hasta ahora (La Liga tampoco encontró fix para Corners,
  pero ahí el ROI era más chico, -8% a -12%; aquí llega a -15% en un
  lado de una ventana).
- **1X2: excluir el lado "away" del filtro EV>0.** Negativo en las 2
  ventanas con cuota 1X2 disponible (-14.20% n=288, -7.02% n=811). No se
  pudo conseguir una 3ra ventana porque no hay cuota 1X2 confiable antes
  de 2021-10-24 en esta liga (solo había cuota de Corners). "Draw" y
  "home" no muestran un sesgo estable (home invierte signo entre
  ventanas, draw con muestra chica en W1).
- **Cards: sin cambios.** Solo 1 ventana con cuota confiable (2023-25,
  ROI pooled +0.49%, n=1198); desagregado, Under +6.66% / Over -11.74%.
  Ninguna de las features prestadas mejora el pooled. El cards_builder de
  producción de esta liga ya usa nativamente una feature de XI propia
  (`scripts/train_championship_production.build_cards_rows_with_xi`), así
  que no hay nada más que probar sin datos adicionales.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24 (solo Corners tenía
cuota); W1 cutoff 2021-10-24/test-end 2023-10-24; W2 cutoff
2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=3278, -15.47% | n=1056, -4.88% | n=961, -6.40% |
| Corners | Under | n=1682, -6.13% | n=2052, -5.54% | n=2510, -7.59% |
| 1X2 | home | -- (sin cuota) | n=65, -6.43% | n=192, +11.23% |
| 1X2 | draw | -- (sin cuota) | n=69, -5.09% | n=231, -11.32% |
| 1X2 | away | -- (sin cuota) | n=288, -14.20% | n=811, -7.02% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=402, -11.74% |
| Cards | Under | -- (sin cuota) | -- (sin cuota) | n=796, +6.66% |

Corners: negativo en los 6 cruces lado×ventana disponibles -- la señal
más consistente de todo el proceso. 1X2 away: negativo en las 2 ventanas
con cuota, con magnitud razonable en ambas (no es un caso de "orden de
magnitud" como Premier League, donde la señal análoga iba de -33% a
-14%).

## Ronda 2 -- features "prestadas" de otras ligas

3 features (no 4 -- XI en Cards ya es nativo de producción en esta liga,
no "prestado"), validadas en las 2 ventanas grandes (2021-23, 2023-25)
vía `scripts/experiment_championship_enriched.py`:

| Feature agregada | Funciona en | W1 (2021-23) | W2 (2023-25) | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | Corners -5.32% -> -8.87% | Corners -7.26% -> -5.03% | Sigue negativo en ambas, no rescata el mercado -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | (sin cuota Cards) | Cards +0.49% -> -5.34% | Empeora -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | Corners -5.32% -> -6.24% | Corners -7.26% -> -6.04% | Sigue negativo en ambas -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna de las 3 features prestadas revierte
el signo de Corners (sigue negativo en las 2 ventanas con las 3
features) ni mejora Cards. Igual que en La Liga y Premier League, esto
descarta la hipótesis de "falta una señal ya existente en el código" para
esta liga.

## Receta aplicada a Championship

- **Corners: no servir este mercado.** Señal negativa robusta en 3
  ventanas, ambos lados, con y sin las 3 features prestadas -- el
  hallazgo más fuerte y limpio del proceso hasta ahora.
- **1X2: excluir el lado "away" del filtro EV>0.** Confirmado en las 2
  ventanas con cuota disponible (-14.20%, -7.02%); no se pudo validar una
  3ra ventana por falta de cuota 1X2 anterior a 2021.
- **Cards: sin cambios.** Mantener el cards_builder de producción actual
  (con XI nativo); una sola ventana con cuota confiable no permite
  decidir nada más sin acumular más datos reales.

**Aplicado en producción** (2026-10-24): `scripts/generate_picks_per_league.py`
ahora tiene `LEAGUE_SELECTION_OVERRIDES`, un diccionario de exclusiones de
selección por liga. La entrada para la liga 9 excluye el mercado Corners
Over/Under y el lado "away" de 1X2, aplicado dentro de `build_candidates`
(que ahora recibe `league_id`). Es el primer uso de este mecanismo --
antes no existía forma de excluir mercados/lados por liga individual, solo
la regla global "Cards solo Under" para las 29 ligas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners/1X2 (1 para Cards por
falta de cuota anterior), (b)-(c) desagregación por lado con dos sesgos
estables identificados (Corners negativo siempre, 1X2 away negativo en
ambas ventanas con cuota), y (d) las 3 features prestadas de la Ronda 2
sin éxito -- **se cierra esta liga**. A diferencia de La Liga y Premier
League (sin ningún cambio de producción), aquí sí hay 2 cambios
operativos claros: dejar de servir Corners y excluir "away" de 1X2.
Cualquier mejora futura en Cards necesitaría más historial de cuota
confiable, no más ingeniería sobre lo ya disponible.

## Archivos de origen

- `backtest_historico_championship_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_championship_enriched.py` -- Ronda 2, las 3 features aplicables, 2 ventanas grandes.

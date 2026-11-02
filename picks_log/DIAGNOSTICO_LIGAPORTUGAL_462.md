# Diagnóstico Liga Portugal (462) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24).
Conclusión:

- **Corners: señal inestable, se invierte por completo entre
  ventanas** (-8.30%, +4.54%, -15.00% pooled) -- ningún lado (Over ni
  Under) es consistente en las 3 ventanas, y ninguna de las 2 features
  prestadas aplicables (SOT, crosses) corrige la inversión. Se excluye
  el mercado completo.
- **1X2: los 3 lados severamente negativos en ambas ventanas, sin
  ambigüedad.** Draw es el peor (-78.70%, -31.70%); away también muy
  malo (-49.11%, -30.76%); incluso "home", el menos malo, sigue
  claramente negativo (-6.10%, -19.93%). A diferencia de Eliteserien
  (444), aquí ni siquiera el mejor lado se acerca a breakeven -- se
  excluye el mercado completo sin ambigüedad.
- **Cards: muestra insignificante** (n=24 en W2, sin cuota en W0/W1) --
  sin datos suficientes para decidir nada. Nota: esta liga ya usa
  nativamente la feature de XI en su cards_builder de producción (es
  la liga de origen de esa feature), así que XI no es "prestada" aquí.

## Paso (a)-(c): baseline y desagregación, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end
2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1656, -7.20% | n=1177, +5.86% | n=898, -25.22% |
| Corners | Under | n=645, -11.14% | n=747, +2.47% | n=1274, -7.79% |
| 1X2 | home | -- (sin cuota) | n=110, -6.10% | n=305, -19.93% |
| 1X2 | draw | -- (sin cuota) | n=59, -78.70% | n=122, -31.70% |
| 1X2 | away | -- (sin cuota) | n=91, -49.11% | n=227, -30.76% |
| Cards | Over | -- (sin cuota) | -- (sin cuota) | n=23, +52.36% |

Corners: tanto Over como Under se invierten entre ventanas (ambos
negativos en W0, ambos positivos en W1, ambos negativos de nuevo y con
magnitud severa en W2) -- no hay ningún filtro de lado que resuelva
esto. 1X2: los 3 lados consistentemente muy negativos en ambas
ventanas -- el hallazgo más limpio y severo de exclusión de mercado
completo encontrado en el proceso hasta ahora (ni siquiera el mejor
lado se acerca a breakeven).

## Ronda 2 -- features "prestadas" de otras ligas

Solo 2 features aplicables a Corners (SOT y crosses; "tiros
bloqueados" y "XI" en Cards no se probaron porque esta liga ya usa XI
nativamente y no tiene sentido mezclar conclusiones reemplazándolo),
validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_ligaportugal_enriched.py`:

| Feature agregada | Funciona en | Over W1/W2 | Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | +12.67%/-29.65% | +2.26%/-5.74% | Mejora W1 (ya positivo) pero W2 sigue muy negativo -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | +11.88%/-30.94% | +5.89%/-6.41% | Mismo patrón, no corrige la inversión -> **Descartada** |

**Conclusión de la Ronda 2**: ambas features mejoran ligeramente la
ventana que ya era positiva (W1) pero no logran evitar que W2 sea
catastrófica -- ninguna corrige la inconsistencia fundamental de
Corners en esta liga. Confirma que el problema no es de features, sino
de que el mercado simplemente no tiene una señal estable aquí.

## Receta aplicada a Liga Portugal

- **Corners: no servir este mercado.** Señal inconsistente entre las
  3 ventanas, sin lado estable, confirmado con 2 features prestadas.
- **1X2: no servir este mercado.** Los 3 lados severamente negativos
  en ambas ventanas, sin excepción -- el peor caso de este tipo
  encontrado en el proceso.
- **Cards: sin cambios.** Muestra insignificante (n=24) para decidir
  cualquier cosa.

**Aplicado en producción** (2026-10-24): se agregó la entrada `462` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
excluyendo "Corners Over/Under" y "1X2 (goles)" por completo.

## Conclusión final

(a) baseline en 3 ventanas disjuntas, (b)-(c) desagregación sin ningún
lado servible en ninguno de los 2 mercados principales, y (d) las 2
features prestadas aplicables sin éxito -- **se cierra esta liga**.
Solo queda Cards habilitado (con n insignificante por ahora). Mismo
patrón que Eredivisie/Bundesliga/Pro League/Veikkausliiga: "excluir
todo", salvo que aquí 1X2 es incluso más severo (ningún lado cerca de
breakeven, a diferencia de Eliteserien/444).

## Archivos de origen

- `backtest_historico_ligaportugal_baseline_w0_2019-10-24.json` / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_ligaportugal_enriched.py` -- Ronda 2, 2 features aplicables, 2 ventanas grandes.

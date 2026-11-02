# Diagnóstico Serie B / Brasil (651) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=211, insuficiente según la regla de
oro). Esta liga ya usa nativamente una feature de "saves" en su
`cards_builder` de producción (`build_belgium_cards_rows_with_saves`,
igual que Pro League/208, Veikkausliiga/292, Besta deild/345 y
Brasil/648) -- pero "saves" es distinta de "tiros bloqueados" (La Liga
2/567), así que las 4 features estándar de la Ronda 2 son genuinamente
"prestadas" aquí (mismo razonamiento que 345/648). Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-12.72%/-7.58%/-2.65%, magnitud decreciente pero mismo signo
  siempre) -- se excluye. **"Under": mixto** (-6.98%/-9.62%/+5.64%,
  negativo 2/3, positivo en la más reciente) -- no cumple el criterio
  estricto, se mantiene. Confirmado con Ronda 2: ninguna de las 2
  features de Corners (SOT, crosses) estabiliza "Under" (sigue mixto en
  ambas ventanas grandes con cualquiera de las 2) ni rescata "Over" a
  positivo (sigue negativo en ambas ventanas grandes con cualquiera de
  las 2, aunque algo menos severo).
- **1X2 "away": negativo y consistente en ambas ventanas con cuota**
  (-15.18%/-14.78%, prácticamente idéntico) -- se excluye. **"draw":
  inconsistente** (+10.07%/-30.09%, se invierte severamente) -- se
  mantiene sin evidencia de sesgo. **"home": positivo en ambas
  ventanas pero con muestra minúscula** (n=17, +0.70%; n=51, +36.85%)
  -- demasiado pequeño para confiar como señal real (ver regla de oro:
  preferir n>500 cuando sea posible), se mantiene habilitado sin
  destacarlo como hallazgo.
- **Cards: muestra insignificante** (solo 1 ventana con odds, n=211,
  pooled +1.37%) -- sin 2da ventana, no se puede decidir nada.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  cambia la receta de producción -- SOT y crosses no estabilizan
  "Under" ni rescatan "Over"; tiros bloqueados y XI no tocan
  Corners/1X2 y dan resultados similares al baseline en la única
  ventana de Cards disponible.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=886, -12.72% | n=1196, -7.58% | n=1198, -2.65% |
| Corners | Under | n=728, -6.98% | n=1259, -9.62% | n=1219, +5.64% |
| 1X2 | home | -- (sin cuota) | n=17, +0.70% | n=51, +36.85% |
| 1X2 | draw | -- (sin cuota) | n=68, +10.07% | n=172, -30.09% |
| 1X2 | away | -- (sin cuota) | n=289, -15.18% | n=653, -14.78% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=104, -13.38% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=107, +15.71% |

Totales originales por ventana (sin desagregar): W0 Corners -10.13%
(n=1614, sin 1X2/Cards); W1 Corners -8.62% (n=2455), 1X2 -9.87%
(n=374); W2 Corners +1.53% (n=2417), 1X2 -14.78% (n=876), Cards +1.37%
(n=211).

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_serieb_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -7.65%/-2.41% | -4.62%/+4.12% | -- | "Over" sigue negativo en ambas; "Under" sigue mixto -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -7.58%/-2.65% (= baseline) | -9.62%/+5.64% (= baseline) | +9.53% (vs +1.37% baseline) | No cambia Corners/1X2, mejora Cards en la unica ventana pero sin 2da para validar -> **No actionable** |
| Crosses precisos en Corners | Argentina (636) | -7.83%/-0.55% | -9.51%/+0.09% | -- | "Over" sigue negativo en ambas; "Under" sigue mixto -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -7.58%/-2.65% (= baseline) | -9.62%/+5.64% (= baseline) | +0.74% (vs +1.37% baseline) | No cambia Corners/1X2, Cards practicamente igual -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada rescata "Over" a
positivo ni estabiliza "Under" a un signo consistente; 1X2 permanece
idéntico en las 4 variantes (las features de Corners/Cards no afectan
el subconjunto de partidos de 1X2 en esta liga).

## Receta aplicada a Serie B

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, confirmado sin rescate con SOT ni crosses. "Under" se
  mantiene (mixto, sin evidencia suficiente para excluirlo, tampoco se
  estabiliza con la Ronda 2).
- **1X2: excluir solo el lado "away".** Negativo y consistente en
  ambas ventanas con cuota. "Home" y "draw" se mantienen (home es
  positivo pero con muestra demasiado pequeña para confiar; draw se
  invierte entre ventanas).
- **Cards: sin cambios.** Solo 1 ventana con odds (n=211), insuficiente
  para decidir.

**Aplicado en producción** (2026-10-25): se agregó la entrada `651` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_1x2_sides: {"away"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Over, 1X2-away), (d) Ronda 2 con las 4 features prestadas
aplicables confirmando que ninguna cambia la receta -- **se cierra esta
liga**. Caso similar en estructura a La Liga 2 (567) y Argentina (636):
un lado de Corners limpio para excluir, el otro ambiguo y sin rescate
por Ronda 2; un lado de 1X2 limpio para excluir (away), el resto sin
evidencia suficiente (home con muestra demasiado chica para confiar a
pesar de ser positivo en ambas ventanas).

## Archivos de origen

- `backtest_historico_serieb_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_serieb_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.

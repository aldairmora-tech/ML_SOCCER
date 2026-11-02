# Diagnóstico Brasileirão / Brasil (648) -- proceso de "arreglar liga por liga"

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=557, insuficiente según la regla de
oro). Esta liga ya usa nativamente una feature de "saves" en su
`cards_builder` de producción (`build_cards_rows_with_saves`, igual que
Pro League/208, Veikkausliiga/292 y Besta deild/345) -- pero "saves" es
una feature DISTINTA de "tiros bloqueados" (La Liga 2/567), así que las
4 features estándar de la Ronda 2 son genuinamente "prestadas" aquí
(mismo razonamiento que en Besta deild/345). Conclusión:

- **Corners: ningún lado estable, se invierte COMPLETAMENTE entre
  ventanas** -- "Over": +0.09% (W0), +1.62% (W1), -18.94% (W2); "Under":
  -6.83% (W0), -7.43% (W1), +5.01% (W2). Cada lado es positivo en las
  ventanas más antiguas y se vuelve severamente negativo (Over) o
  positivo (Under) en la más reciente -- justo lo opuesto entre sí. Se
  excluye el mercado completo.
- **1X2: los 3 lados negativos en ambas ventanas con cuota** (home
  -3.41%/-9.36%, draw -15.27%/-12.12%, away -17.90%/-22.95%) -- se
  excluye el mercado completo.
- **Cards: muestra insignificante para validar** (solo 1 ventana con
  odds, n=557, ROI pooled -3.13%: "Over" -7.48%, "Under" +11.01%) -- sin
  2da ventana, no se puede decidir nada adicional; la regla global
  "solo Under" ya es coherente con este único dato.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: confirmado
  que NINGUNA estabiliza Corners -- tanto SOT como crosses reproducen el
  mismo patrón de inversión entre ventanas que el baseline (Over positivo
  en W1, muy negativo en W2; Under al revés), sin excepción. Tiros
  bloqueados y XI no tocan Corners/1X2 (solo Cards) y no mejoran Cards de
  forma validable (solo 1 ventana).

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=1994, +0.09% | n=1686, +1.62% | n=1480, -18.94% |
| Corners | Under | n=1296, -6.83% | n=1308, -7.43% | n=1558, +5.01% |
| 1X2 | home | -- (sin cuota) | n=90, -3.41% | n=267, -9.36% |
| 1X2 | draw | -- (sin cuota) | n=114, -15.27% | n=168, -12.12% |
| 1X2 | away | -- (sin cuota) | n=133, -17.90% | n=350, -22.95% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=426, -7.48% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=131, +11.01% |

Totales originales por ventana (sin desagregar): W0 Corners -2.64%
(n=3290, sin 1X2/Cards); W1 Corners -2.33% (n=2994), 1X2 -13.14%
(n=337); W2 Corners -6.66% (n=3038), 1X2 -16.01% (n=785), Cards -3.13%
(n=557).

Corners es el caso más claro de "inversión completa de signo entre
lados y ventanas" visto hasta ahora -- Over y Under literalmente
intercambian de signo entre W1 y W2, al mismo tiempo. Ningún filtro de
lado puede capturar esto de forma estable.

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_brazil_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | +3.82%/-14.60% | -3.86%/+4.54% | -- | Mismo patrón de inversión que el baseline -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | +1.62%/-18.94% (= baseline) | -7.43%/+5.01% (= baseline) | -4.88% (vs -3.13% baseline) | No cambia Corners/1X2, empeora Cards levemente -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | +5.20%/-19.42% | -8.16%/+1.85% | -- | Mismo patrón de inversión que el baseline -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | +1.62%/-18.94% (= baseline) | -7.43%/+5.01% (= baseline) | -2.66% (vs -3.13% baseline) | No cambia Corners/1X2, mejora Cards muy levemente, sin 2da ventana -> **No actionable** |

**Conclusión de la Ronda 2**: ninguna de las 4 features prestadas
estabiliza la inversión de signo en Corners ni mejora 1X2; la inversión
es un patrón estructural de la ventana más reciente (W2), no un
artefacto de la selección de features.

## Receta aplicada a Brasil

- **Corners: excluir el mercado completo.** Ningún lado es estable --
  ambos invierten de signo entre ventanas, confirmado sin rescate con
  las 2 features aplicables (SOT, crosses).
- **1X2: excluir el mercado completo.** Los 3 lados negativos en ambas
  ventanas con cuota.
- **Cards: sin cambios.** Solo 1 ventana con odds (n=557), insuficiente
  para decidir; la regla global "solo Under" ya es coherente con el
  único dato disponible (Under +11.01% vs Over -7.48%).

**Aplicado en producción** (2026-10-25): se agregó la entrada `648` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"Corners Over/Under", "1X2 (goles)"}`. Verificado
con un `build_candidates` de prueba que las otras ligas no se ven
afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado revelando una inversión completa de signo entre
ventanas en Corners (sin lado estable posible) y 1X2 negativo en todos
los lados en ambas ventanas, (d) las 4 features prestadas probadas sin
éxito -- **se cierra esta liga**. Mismo patrón de exclusión completa que
Eredivisie (72), Bundesliga (82), Pro League (208) y Veikkausliiga
(292), pero con una causa distinta en Corners: no es que ambos lados
pierdan de forma estable, sino que invierten de signo simultáneamente
entre ventanas -- un caso nuevo de "inconsistencia" para el proyecto.

## Archivos de origen

- `backtest_historico_brazil_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_brazil_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.

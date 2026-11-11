# Diagnóstico Saudi Pro League / Arabia Saudita (944) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (team_poisson, config del manifest) en walk-forward sin mirar el futuro. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-08-11 a 2020-08-31 | 464 | 0.6214 → 0.6227 | 0.0320 → 0.0368 | 0.0252 → 0.0245 | 1.0132 → 1.0129 | +0.003 |
| T1 | 2020-08-31 a 2022-09-21 | 528 | 0.6103 (no se evaluó la variante) | 0.0514 | 0.0238 | 1.0318 | +0.058 |
| T2 | 2022-09-21 a 2024-10-10 | 568 | 0.6157 (no se evaluó la variante) | 0.0311 | 0.0321 | 0.9920 | -0.059 |
| T3 | 2024-10-10 a 2026-10-31 | 661 | 0.6089 (no se evaluó la variante) | 0.0185 | 0.0290 | 0.9672 | -0.070 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0013). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage. **Nota de muestra**: W0 (2019-21) tiene
solo n=12 picks EV>0 en total (liga con cuota verificada escasa en esa
época) -- se ignora como no usable según la regla de oro, dejando en la
práctica solo **2 ventanas disjuntas utilizables** (W1: 2021-23, W2:
2023-25) para Corners y 1X2; Cards tiene muestra ínfima en ambas (n=0 en
W1, n=12 en W2) -- sin decisión posible ahí. Esta liga ES la fuente
nativa de la feature de posesión en Corners
(`build_saudi_corners_rows_with_possession`, ya en su propio
`corners_builder` de producción) -- no se prueba aquí como "prestada";
SOT y crosses sí son genuinamente prestadas para Corners, y tiros
bloqueados/XI para Cards. Conclusión:

- **Corners: ningún lado cumple el criterio de exclusión.** "Over":
  +2.64% (W1) / -1.47% (W2) -- cambia de signo. "Under": +0.53% (W1) /
  -8.55% (W2) -- también cambia de signo. El pooled también cambia de
  signo (+1.44% W1 / -4.56% W2). **Ninguna de las 2 features
  genuinamente prestadas (SOT, crosses) estabiliza nada a un signo
  consistente** -- SOT hace que "Over" sea negativo en ambas ventanas
  pero esto no es evidencia válida porque usa una feature que no está
  en el baseline de producción; crosses sigue cambiando de signo. Con
  solo 2 ventanas utilizables y ningún lado/mercado negativo sin
  excepción, **no se aplica ningún cambio a Corners** -- primera liga
  del proyecto donde Corners queda completamente sin tocar por falta
  de evidencia en cualquier sentido.
- **1X2: los 3 lados negativos en ambas ventanas con cuota, de forma
  severa y consistente** (home -46.28%/-31.68%, draw -12.70%/-24.23%,
  away -25.32%/-24.68%) -- se excluye el mercado completo.
- **Cards: muestra ínfima en ambas ventanas** (n=0 en W1, n=12 en W2)
  -- sin decisión posible.
- **Ronda 2 (SOT y crosses para Corners; tiros bloqueados y XI para
  Cards)**: ninguna rescata ni estabiliza Corners; Cards sigue sin
  muestra suficiente.

## Paso (a)-(c): baseline y desagregación por lado, ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24 (n=12, ignorada);
W1 cutoff 2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/
test-end 2025-10-24.

| Mercado | Lado | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|
| Corners | Over | n=300, +2.64% | n=1088, -1.47% |
| Corners | Under | n=391, +0.53% | n=844, -8.55% |
| 1X2 | home | n=59, -46.28% | n=170, -31.68% |
| 1X2 | draw | n=93, -12.70% | n=203, -24.23% |
| 1X2 | away | n=140, -25.32% | n=349, -24.68% |
| Cards | over | -- (sin odds) | n=1, muestra ínfima |
| Cards | under | -- (sin odds) | n=11, -27.45% |

Totales originales por ventana (sin desagregar): W0 Corners +43.71%
(n=12, ignorada -- muestra ínfima); W1 Corners +1.44% (n=691), 1X2
-25.53% (n=292); W2 Corners -4.56% (n=1932), 1X2 -26.20% (n=722),
Cards -7.81% (n=12).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo SOT y crosses son realmente "prestadas" para Corners (posesión ya
es nativa); tiros bloqueados y XI se probaron para Cards. Validadas en
las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_saudi_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -1.94%/-7.84% | +3.86%/-5.31% | "Over" se vuelve negativo en ambas, pero no es el baseline real -> no cambia la decision sobre el baseline; "Under" sigue mixto -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | +2.64%/-1.47% (= baseline) | +0.53%/-8.55% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | +5.03%/-15.28% | +4.00%/-11.99% | Ambos lados siguen cambiando de signo (y empeoran mucho en W2) -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | +2.64%/-1.47% (= baseline) | +0.53%/-8.55% (= baseline) | No cambia Corners/1X2, Cards sin muestra -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada estabiliza
Corners a un signo consistente en ningún sentido; el baseline en sí no
tiene ningún lado/mercado negativo sin excepción en las 2 ventanas
utilizables, así que no hay nada que excluir de todos modos.

## Receta aplicada a Arabia Saudita

- **Corners: sin cambios.** Ningún lado ni el mercado en pooled es
  negativo sin excepción en las 2 ventanas utilizables; ninguna feature
  de la Ronda 2 cambia esta conclusión.
- **1X2: excluir el mercado completo.** Los 3 lados negativos y
  severos en ambas ventanas con cuota.
- **Cards: sin cambios.** Muestra ínfima en ambas ventanas.

**Aplicado en producción** (2026-10-25): se agregó la entrada `944` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_markets: {"1X2 (goles)"}` únicamente. Verificado con un
`build_candidates` de prueba que las otras ligas no se ven afectadas.

## Conclusión final

(a) baseline en 2 ventanas disjuntas utilizables (W0 descartada por
muestra ínfima), (b)-(c) desagregación por lado sin encontrar ninguna
señal negativa consistente en Corners (ambos lados cambian de signo) y
1X2 completo excluido, (d) Ronda 2 confirmando que ninguna feature
estabiliza Corners -- **se cierra esta liga**. Primera liga del proyecto
donde Corners queda sin ningún cambio en absoluto por falta de
evidencia en cualquier dirección, no por tener una señal positiva
genuina (como Uruguay/770) ni por quedar "sano" tras excluir el lado
malo (como Perú/764) -- simplemente no hay suficiente evidencia para
actuar.

## Archivos de origen

- `backtest_historico_saudi_baseline_w0_2019-10-24.json` (ignorada,
  n=12) / `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_saudi_enriched.py` -- Ronda 2, 2 features
  prestadas para Corners (SOT, crosses) + 2 para Cards (bloqueados,
  XI), 2 ventanas disjuntas grandes.

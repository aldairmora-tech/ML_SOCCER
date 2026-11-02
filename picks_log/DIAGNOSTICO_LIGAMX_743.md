# Diagnóstico Liga MX / México (743) -- proceso de "arreglar liga por liga"

## Actualización (2026-11-01) -- revisión de líneas y regla de selección

Se ejecutó scripts/scan_all_leagues_corners_lines.py para el lado Under
en las tres ventanas baseline:

| Ventana | ROI Under baseline |
|---|---:|
| W0 (2019-21) | -0.04% (n=793) |
| W1 (2021-23) | -14.67% (n=1016) |
| W2 (2023-25) | +1.86% (n=2396) |

Ninguna línea ni combinación Under de hasta cinco líneas fue positiva en
las tres ventanas con n>=30. La auditoría anual de producción
(scripts/audit_production_picks.py) a cuota 1xbet dio +3.92%
en cinco temporadas (n=4490; IC95% [-2.7,+10.4]); los resultados por
temporada fueron -11.2%, -16.1%, +6.3%, +10.8% y +13.6%. Las tres
temporadas recientes son positivas, pero el conjunto de cinco ventanas
incluye dos pérdidas fuertes y el intervalo agrupado cruza cero; no hay
una línea Under identificada que resuelva esa mezcla.

**Decisión vigente:** excluir Corners completo. Over ya era negativo en
3/3, y no se encontró una línea Under estable en el scan de tres
ventanas. La evidencia anual agrupada no alcanza para tratar el lado
completo como una señal estable. Se conserva 1X2-draw y Cards sin
cambios. Esta decisión sustituye la receta histórica de excluir solo
Corners-Over.

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=93, insuficiente según la regla de
oro). Esta liga usa builders GENÉRICOS en producción (`build_corners_rows`
/ `build_cards_rows`, sin ninguna feature extra), así que las 4
features de la Ronda 2 son genuinamente "prestadas" aquí. Conclusión:

- **Corners "Over": negativo en las 3 ventanas sin excepción**
  (-14.62%/-7.13%/-12.13%) -- se excluye, confirmado sin rescate con
  SOT ni crosses (siguen negativo en ambas ventanas grandes). **"Under":
  mixto** (-0.04%/-14.67%/+1.86%) -- no cumple el criterio estricto,
  tampoco se estabiliza con ninguna de las 4 features de la Ronda 2
  (sigue cambiando de signo entre ventanas con cualquiera de ellas).
- **1X2 "draw": negativo en ambas ventanas con cuota** (-41.89%/
  -21.65%, muestra decente n=76/352) -- se excluye. **"home" y "away":
  ambos se invierten de signo entre ventanas** (home -23.02%/+0.73%;
  away +25.15%/-37.65%) -- sin evidencia de sesgo en ningún sentido, se
  mantienen habilitados.
- **Cards: muestra insuficiente** (solo 1 ventana con odds, n=93,
  pooled +17.58%) -- sin 2da ventana, no se puede decidir nada.
- **Ronda 2 (las 4 features, todas genuinamente prestadas)**: ninguna
  rescata "Over" (sigue negativo en ambas ventanas grandes con SOT o
  crosses) ni estabiliza "Under" (sigue mixto con cualquiera de las 4
  variantes). Nota: al cambiar el `corners_builder`/`cards_builder` en
  este experimento, el subconjunto exacto de partidos con odds de 1X2
  varía levemente entre variantes (n=253 a n=273 en W1) -- un artefacto
  conocido de este script de backtest cuando los targets de
  corners/cards cambian de disponibilidad, no una señal real; la
  decisión de 1X2 se basa en el baseline original (sin override), que
  es la fuente canónica.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=793, -14.62% | n=1176, -7.13% | n=315, -12.13% |
| Corners | Under | n=793, -0.04% | n=1016, -14.67% | n=2396, +1.86% |
| 1X2 | home | -- (sin cuota) | n=113, -23.02% | n=271, +0.73% |
| 1X2 | draw | -- (sin cuota) | n=76, -41.89% | n=352, -21.65% |
| 1X2 | away | -- (sin cuota) | n=64, +25.15% | n=195, -37.65% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=26, +20.04% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=67, +16.62% |

Totales originales por ventana (sin desagregar): W0 Corners -7.33%
(n=1586, sin 1X2/Cards); W1 Corners -10.62% (n=2192), 1X2 -16.50%
(n=253); W2 Corners +0.23% (n=2711), 1X2 -18.05% (n=818), Cards
+17.58% (n=93).

## Ronda 2 -- las 4 features, todas genuinamente "prestadas"

Validadas en las 2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_ligamx_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Veredicto |
|---|---|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -7.11%/-16.25% | -15.26%/+1.88% | "Over" sigue negativo (empeora en W2); "Under" sigue mixto -> **Descartada** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -7.86%/+0.45% (subset distinto) | -11.91%/+1.71% | No cambia la conclusion de Corners; Cards sin 2da ventana -> **Descartada** |
| Crosses precisos en Corners | Argentina (636) | -3.48%/-11.63% | -11.03%/-3.00% | "Over" sigue negativo en ambas; "Under" mejora algo pero sigue negativo/mixto -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -5.78%/-4.66% (subset distinto) | -10.81%/+3.58% | No cambia la conclusion de Corners; Cards sin 2da ventana -> **Descartada** |

**Conclusión de la Ronda 2**: ninguna feature prestada rescata "Over" a
positivo ni estabiliza "Under" a un signo consistente.

## Receta aplicada a Liga MX

- **Corners: excluir el lado "Over".** Negativo en las 3 ventanas sin
  excepción, confirmado sin rescate con SOT ni crosses. "Under" se
  mantiene (mixto, sin evidencia suficiente para excluirlo, tampoco se
  estabiliza con la Ronda 2).
- **1X2: excluir solo el lado "draw".** Negativo en ambas ventanas con
  cuota y muestra decente. "Home" y "away" se mantienen (ambos se
  invierten de signo entre ventanas, sin evidencia de sesgo en ningún
  sentido).
- **Cards: sin cambios.** Solo 1 ventana con odds (n=93), insuficiente
  para decidir.

**Aplicado en producción** (2026-10-25): se agregó la entrada `743` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"over"}` y `exclude_1x2_sides: {"draw"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Over, 1X2-draw), (d) Ronda 2 con las 4 features confirmando
que ninguna rescata "Over" ni estabiliza "Under" -- **se cierra esta
liga**. Caso similar en estructura a La Liga 2 (567) y Argentina (636):
un lado de Corners limpio para excluir, el otro mixto y sin rescate por
Ronda 2; en 1X2, a diferencia de esas 2 ligas (donde "away" era el lado
limpio), aquí es "draw" el único lado consistentemente negativo,
mientras "home" y "away" se invierten de signo entre ventanas.

## Archivos de origen

- `backtest_historico_ligamx_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_ligamx_enriched.py` -- Ronda 2, 4 features
  prestadas, 2 ventanas disjuntas grandes.

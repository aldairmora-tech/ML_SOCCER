# Diagnóstico Argentina (636) -- proceso de "arreglar liga por liga"

## Actualizacion (2026-11-09) — ajuste del nivel de goles de la temporada

**Veredicto: RECHAZADO.** No cambia el modelo de goles: multiplicar las lambdas por el ratio reciente de goles reales sobre esperados no mejora de forma estable los totales.

### Que se midio
Modelo de goles de produccion (dixon_coles, config del manifest) en walk-forward sin mirar el futuro, reajuste semanal. Variante: lambdas × f = (A + k) / (E + k), con A y E los goles reales y esperados de la liga en los ultimos D dias. Rejilla D ∈ {60, 120, 240}, k ∈ {25, 75, 200}: 9 variantes. Datos hasta el 2026-11-08. Criterio fijado antes de abrir las pruebas en `scripts/experiment_ajuste_goles_temporada.py`: elegir en DEV, y en T1, T2 y T3 bajar el log-loss de totales (O1.5, O2.5, O3.5), no empeorar el ECE de O2.5 ni el de O3.5 en mas de 0.005 ni el log-loss 1X2 en mas de 0.001, con IC95 del bootstrap pareado del delta acumulado bajo cero.

### Tabla por ventana
| Ventana | Fechas | n | log-loss totales base → variante | ECE O2.5 | ECE O3.5 | log-loss 1X2 | sesgo goles base (esp − real) |
|---|---|---|---|---|---|---|---|
| DEV | 2018-08-26 a 2020-09-13 | 566 | 0.6028 → 0.6041 | 0.0476 → 0.0356 | 0.0223 → 0.0069 | 1.0649 → 1.0652 | -0.054 |
| T1 | 2020-09-13 a 2022-10-02 | 1141 | 0.6188 (no se evaluó la variante) | 0.0371 | 0.0291 | 1.0771 | -0.057 |
| T2 | 2022-10-02 a 2024-10-20 | 701 | 0.5888 (no se evaluó la variante) | 0.0662 | 0.0382 | 1.0868 | +0.150 |
| T3 | 2024-10-20 a 2026-11-08 | 1135 | 0.5797 (no se evaluó la variante) | 0.0472 | 0.0287 | 1.0653 | +0.095 |

### Criterio aplicado
Falla el paso 1: la mejor variante en DEV (240_200, D días y k goles) no baja el log-loss de totales (+0.0012). No se abrieron las ventanas de prueba con la variante. Una sola ronda, limpia.

### Como leer el resultado
Lo motivo el post-mortem de voletas del 02-08/11: en sep-oct 2026 la base registra 2.96 goles por partido, contra 2.65-2.78 en todos los anios desde 2007. En la historia, el desvio reciente de goles de la liga no sirve para predecir el siguiente tramo: la rejilla casi siempre elige el encogimiento maximo (k = 200), es decir, casi no mover nada.

### Decision
Produccion sin cambios. El aumento de goles de 2026 queda en observacion con partidos nuevos; el mercado ya lo descuenta, asi que en voletas manda la probabilidad de mercado para los Under de goles.

Reproduccion: [scripts/experiment_ajuste_goles_temporada.py](../scripts/experiment_ajuste_goles_temporada.py), salida `picks_log/experiment_ajuste_goles_temporada.json`.


## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas**
para Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards
solo tiene 1 ventana con odds, n=304, insuficiente según la regla de
oro). Esta liga ES la fuente nativa de la feature de crosses en Corners
(`build_corners_rows_with_crosses`, ya en su propio `corners_builder` de
producción) -- no se prueba aquí como "prestada"; solo SOT en Corners es
genuinamente prestada para Corners, y tiros bloqueados / XI para Cards.
Conclusión:

- **Corners "Under": negativo en las 3 ventanas sin excepción**
  (-6.09%/-5.65%/-1.05%, magnitud decreciente pero mismo signo siempre)
  -- se excluye. **"Over": mixto** (+1.00% en W0 -- la ventana más
  pequeña, n=823 -- pero fuertemente negativo en W1/W2: -15.21%/-21.44%)
  -- no cumple el criterio estricto de "negativo en TODAS las ventanas"
  usado en este proyecto para excluir un lado, mismo patrón que La Liga
  2 (567) con su "Under" (negativo 2/3, positivo 1/3 -> se deja
  habilitado sin evidencia suficiente para excluir). SOT (Ronda 2)
  mejora "Over" de forma consistente en ambas ventanas grandes
  (-15.21%→-11.84% W1, -21.44%→-10.84% W2) pero NO lo rescata a
  positivo -- sigue negativo en ambas, así que no cambia la decisión de
  dejarlo sin excluir ni de excluirlo.
- **1X2 "away": negativo en ambas ventanas con cuota** (-21.37%/-0.57%
  -- severo en la más antigua, leve en la reciente) -- se excluye.
  **"home": positivo en ambas ventanas** (+3.83%/+8.70%) -- señal
  positiva real, se mantiene habilitado sin necesidad de restringir el
  mercado solo a ese lado (a diferencia de Ligue1/301, aquí "draw" no es
  catastrófico, solo inconsistente). **"draw"**: se invierte entre
  ventanas (+1.10%/-2.82%) -- sin evidencia de sesgo, se mantiene.
- **Cards: sin segunda ventana** (n=304 en W2, ambos lados positivos
  +3.64%/+7.94%) -- sin validar, se deja sin cambios.
- **Ronda 2 (features genuinamente prestadas aquí: SOT para Corners,
  tiros bloqueados y XI para Cards)**: SOT mejora "Over" en ambas
  ventanas sin rescatarlo (ver arriba) -- no cambia la receta de
  producción; tiros bloqueados y XI no afectan Corners/1X2 y en Cards
  dan resultados similares o levemente mejores al baseline en la única
  ventana disponible, sin segunda ventana para validar.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=823, +1.00% | n=927, -15.21% | n=1538, -21.44% |
| Corners | Under | n=637, -6.09% | n=2903, -5.65% | n=850, -1.05% |
| 1X2 | home | -- (sin cuota) | n=96, +3.83% | n=222, +8.70% |
| 1X2 | draw | -- (sin cuota) | n=100, +1.10% | n=153, -2.82% |
| 1X2 | away | -- (sin cuota) | n=186, -21.37% | n=441, -0.57% |
| Cards | over | -- (sin cuota) | -- (sin odds) | n=109, +3.64% |
| Cards | under | -- (sin cuota) | -- (sin odds) | n=195, +7.94% |

Totales originales por ventana (sin desagregar): W0 Corners -2.09%
(n=1460, sin 1X2/Cards); W1 Corners -7.97% (n=3830), 1X2 -9.16%
(n=382); W2 Corners -14.18% (n=2388), 1X2 +1.53% (n=816), Cards +6.40%
(n=304).

## Ronda 2 -- features genuinamente "prestadas" aquí

Solo SOT (Corners) es realmente "prestada" para Corners (crosses ya es
nativo); tiros bloqueados y XI se probaron para Cards. Validadas en las
2 ventanas disjuntas grandes (2021-23, 2023-25) vía
`scripts/experiment_argentina_enriched.py`:

| Feature agregada | Fuente | Corners Over W1/W2 | Corners Under W1/W2 | Cards W2 | Veredicto |
|---|---|---:|---:|---:|---|
| SOT en Corners | La Liga 2 (567) | -11.84%/-10.84% | -6.76%/-3.12% | -- | Mejora "Over" en ambas ventanas (consistente, sin inversión de lado) pero no lo rescata a positivo; empeora "Under" levemente en ambas -> **No cambia la receta** |
| Tiros bloqueados en Cards | La Liga 2 (567) | -15.21%/-21.44% (= baseline) | -5.65%/-1.05% (= baseline) | +6.01% (vs +6.40% baseline) | No cambia Corners/1X2, Cards practicamente igual -> **Descartada** |
| XI/alineación en Cards | Portugal (462) | -15.21%/-21.44% (= baseline) | -5.65%/-1.05% (= baseline) | +9.72% (vs +6.40% baseline) | No cambia Corners/1X2, mejora Cards levemente pero sin 2da ventana para validar -> **No actionable** |

**Conclusión de la Ronda 2**: SOT es la primera feature prestada del
proyecto que mejora un lado de forma consistente en AMBAS ventanas
grandes sin invertirse (a diferencia del hallazgo de crosses en Serie
A/384, que sí se invertía) -- pero como no rescata "Over" a terreno
positivo, no cambia la decisión de producción (Over ya se dejaba
habilitado por falta de evidencia de exclusión, con o sin SOT).

## Receta aplicada a Argentina

- **Corners: excluir el lado "Under".** Negativo en las 3 ventanas sin
  excepción. "Over" se mantiene (mixto: 2/3 negativo fuerte, 1/3 positivo
  leve -- no cumple el criterio de exclusión consistente; SOT lo mejora
  en ambas ventanas grandes pero no lo rescata).
- **1X2: excluir solo el lado "away".** Negativo en ambas ventanas con
  cuota. "Home" se mantiene (señal positiva real en ambas ventanas,
  +3.83%/+8.70%); "draw" se mantiene (sin evidencia de sesgo, se
  invierte entre ventanas).
- **Cards: sin cambios.** Solo 1 ventana con odds (n=304), insuficiente
  para decidir; la regla global "solo Under" ya cubre esta liga.

**Aplicado en producción** (2026-10-25): se agregó la entrada `636` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"under"}` y `exclude_1x2_sides: {"away"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado con 2 exclusiones de lado razonables
(Corners-Under, 1X2-away) sin necesidad de excluir ningún mercado
completo, (d) Ronda 2 con las 3 features genuinamente prestadas aquí --
SOT mejora "Over" en ambas ventanas sin rescatarlo, no cambia la receta;
tiros bloqueados y XI sin efecto significativo validado -- **se cierra
esta liga**. Primera liga del proyecto donde una feature prestada
muestra una mejora consistente de lado entre las 2 ventanas grandes
(sin inversión) que, sin embargo, no alcanza para cambiar la decisión de
producción porque el lado mejorado seguía siendo negativo.

## Archivos de origen

- `backtest_historico_argentina_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).
- `scripts/experiment_argentina_enriched.py` -- Ronda 2, 3 features
  prestadas (SOT corners, blocked/XI cards), 2 ventanas disjuntas
  grandes.

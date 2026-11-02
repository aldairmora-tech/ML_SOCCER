# Diagnóstico Allsvenskan / Suecia (573) -- proceso de "arreglar liga por liga"

## Actualización (2026-11-01) -- revisión de líneas y regla de selección

Se revisaron experiment_sweden_corners_combo_search.py y la búsqueda
extendida experiment_sweden_corners_combo_search_v2.py:

| Evidencia | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) | Resultado |
|---|---:|---:|---:|---|
| Over total | +1.86% (n=680) | +14.22% (n=573) | -12.55% (n=566) | Inversión de signo |
| Under total | -19.22% (n=1182) | -3.64% (n=1403) | -3.88% (n=1320) | Negativo en 3/3 |
| Over, scan por línea/combinaciones | -- | -- | -- | Ninguna combinación pasa las 3 ventanas con ROI > 0 y n>=30 |

La búsqueda extendida encontró nueve candidatos positivos en W0/W1/W2
entre 3 features, 8 half-lives y líneas. El bootstrap de
experiment_sweden_combo_bootstrap.py los agrupó por candidato:

| Configuración Over | W0 | W1 | W2 | ROI agrupado; IC95% |
|---|---:|---:|---:|---:|
| genérica, HL90, 9.5 | +0.30% (n=116) | +1.46% (n=96) | +1.02% (n=91) | +0.88%; [-8.75,+10.23] |
| genérica, HL90, 13.5 | +45.52% (n=45) | +0.97% (n=42) | +2.00% (n=67) | +14.44%; [-17.57,+48.24] |
| genérica, HL180, 12.5 | +15.43% (n=74) | +8.21% (n=97) | +4.51% (n=96) | +8.88%; [-10.41,+28.99] |
| posesión, HL60, 11.5 | +8.94% (n=128) | +7.68% (n=102) | +0.52% (n=82) | +6.31%; [-8.64,+21.25] |
| posesión, HL60, 12.5 | +8.43% (n=111) | +24.27% (n=97) | +2.36% (n=78) | +12.15%; [-7.76,+32.78] |
| posesión, HL180, 11.5 | +0.91% (n=108) | +1.37% (n=109) | +4.90% (n=115) | +2.44%; [-11.18,+16.49] |
| pases, HL60, 9.5 | +0.63% (n=176) | +2.58% (n=84) | +0.63% (n=69) | +1.13%; [-8.34,+10.46] |
| pases, HL180, 12.5 | +18.24% (n=110) | +14.46% (n=95) | +8.60% (n=108) | +13.77%; [-5.09,+33.46] |
| pases, HL180, 13.5 | +55.66% (n=50) | +22.15% (n=35) | +5.19% (n=87) | +23.31%; [-7.76,+56.27] |

Los nueve IC bootstrap del 95% cruzan cero. Ninguna usa la configuración
de producción del modelo de Suecia (features genéricas, half-life 120);
son candidatos exploratorios y no validan una regla de selección de
producción.

**Decisión vigente:** excluir Corners completo. El lado Under pierde en
las tres ventanas y Over no tiene una línea estable en la búsqueda base.
La auditoría anual de scripts/audit_production_picks.py a cuota 1xbet da
Over -5.75% (n=1810; IC95%
[-16.2,+4.5]) y es negativo en las tres temporadas recientes (-13.8%,
-13.6%, -9.7%). Se mantiene sin cambios la exclusión 1X2-draw y Cards.
Esta decisión sustituye la receta histórica de mantener Corners-Over por
defecto.

## Resumen

Backtest histórico sin leakage, validado en **3 ventanas disjuntas** para
Corners (2 para 1X2, sin cuota confiable antes de 2021-10-24; Cards nunca
genera picks EV>0 en ningún periodo evaluado -- sin muestra, sin decisión
posible ahí). Nota: esta liga ya usa su propia variante nativa de XI en
Cards (`build_sweden_cards_rows_with_xi`, distinta de la de Portugal/462),
así que para la Ronda 2 solo aplicarían SOT, tiros bloqueados y crosses
como features genuinamente "prestadas" -- pero no fue necesario probarlas
porque la selección sí encontró un sesgo de lado estable en ambos
mercados (ver regla del proceso: Ronda 2 solo si la selección NO encuentra
un lado estable).

Conclusión:

- **Corners: "Under" negativo en las 3 ventanas sin excepción** (-19.22%,
  -3.64%, -3.88% -- magnitud decreciente pero mismo signo siempre). "Over"
  se invierte completamente entre ventanas (+1.86%, +14.22%, -12.55%) --
  no hay base para tocarlo. Se excluye solo "Under".
- **1X2: "draw" negativo en ambas ventanas con cuota** (-58.29% en W1,
  -7.26% en W2 -- severo en la más antigua, moderado en la reciente).
  "Home" y "away" son POSITIVOS en ambas ventanas (home: +26.91%/+3.29%;
  away: +2.42%/+0.54% -- magnitudes modestas pero signo consistente en
  los 2 lados y en las 2 ventanas). Se excluye solo "draw"; home/away se
  mantienen habilitados.
- **Cards: sin muestra en ninguna de las 3 ventanas** (0 picks EV>0) --
  nada que decidir.
- **Ronda 2: no se corrió** -- la selección ya encontró sesgos de lado
  estables en los 2 mercados con cuota, así que según el proceso no hace
  falta probar features prestadas.

## Paso (a)-(c): baseline y desagregación por lado, 3 ventanas disjuntas

Ventanas: W0 cutoff 2019-10-24/test-end 2021-10-24; W1 cutoff
2021-10-24/test-end 2023-10-24; W2 cutoff 2023-10-24/test-end 2025-10-24.

| Mercado | Lado | W0 (2019-21) | W1 (2021-23) | W2 (2023-25) |
|---|---|---:|---:|---:|
| Corners | Over | n=680, +1.86% | n=573, +14.22% | n=566, -12.55% |
| Corners | Under | n=1182, -19.22% | n=1403, -3.64% | n=1320, -3.88% |
| 1X2 | home | -- (sin cuota) | n=31, +26.91% | n=87, +3.29% |
| 1X2 | draw | -- (sin cuota) | n=53, -58.29% | n=103, -7.26% |
| 1X2 | away | -- (sin cuota) | n=162, +2.42% | n=346, +0.54% |
| Cards | -- | sin picks EV>0 | sin picks EV>0 | sin picks EV>0 |

Totales originales por ventana (sin desagregar): W0 Corners -11.52%
(n=1862, sin 1X2/Cards); W1 Corners +1.54% (n=1976), 1X2 -7.57% (n=246);
W2 Corners -6.48% (n=1886), 1X2 -0.51% (n=536).

### Desagregación adicional por línea (Corners)

Se desagregó también "Under" por línea en las 3 ventanas: el signo
negativo es generalizado a casi todas las líneas (9.5 a 13.5) en las 3
ventanas, no concentrado en una sola línea -- confirma que la exclusión
debe ser a nivel de lado ("Under" completo), no de una línea específica.

## Receta aplicada a Allsvenskan

- **Corners: excluir el lado "Under".** Negativo en las 3 ventanas sin
  excepción (aunque con magnitud muy variable, el mismo patrón de
  "consistencia de signo sin consistencia de magnitud" visto en La Liga 2
  /567). "Over" se mantiene (se invierte de signo entre ventanas, sin
  evidencia de sesgo).
- **1X2: excluir solo el lado "draw".** Negativo en ambas ventanas con
  cuota. "Home" y "away" se mantienen habilitados -- ambos positivos en
  ambas ventanas (primera liga, junto con Ligue 1/301, donde más de un
  lado de 1X2 muestra señal positiva real y consistente, no solo "menos
  malo").
- **Cards: sin cambios.** No genera picks EV>0 en ningún periodo
  evaluado -- no hay nada que excluir ni mantener, simplemente no aplica.

**Aplicado en producción** (2026-10-25): se agregó la entrada `573` en
`LEAGUE_SELECTION_OVERRIDES` (`scripts/generate_picks_per_league.py`),
con `exclude_corners_sides: {"under"}` y `exclude_1x2_sides: {"draw"}`.
Verificado con un `build_candidates` de prueba que las otras ligas no
se ven afectadas.

## Conclusión final

(a) baseline en 3 ventanas disjuntas para Corners (2 para 1X2), (b)-(c)
desagregación por lado y línea con 2 exclusiones de lado razonables
(Corners-Under, 1X2-draw) sin necesidad de excluir ningún mercado
completo, (d) Ronda 2 omitida porque la selección ya resolvió el sesgo en
ambos mercados con cuota -- **se cierra esta liga**. Caso similar a Ligue
1 (301) en que más de un lado de 1X2 resulta genuinamente positivo
(home y away aquí, solo home en 301), y similar a La Liga 2 (567) en el
patrón de "mismo signo, magnitud variable" para la exclusión de Corners.

## Archivos de origen

- `backtest_historico_allsvenskan_baseline_w0_2019-10-24.json` /
  `w1_2021-10-24` / `w2_2023-10-24` -- baseline, paso (a)-(c).

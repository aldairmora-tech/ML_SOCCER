# Doble Oportunidad (1X/12/X2) — piloto 2026-10-30

> Reemplazado por `DIAGNOSTICO_DOBLE_OPORTUNIDAD_29_LIGAS.md` (las 29 ligas,
> modelos de producción, etiquetas bien clasificadas). Este piloto usaba el
> script viejo, que perdía la mayoría de las cuotas.

Estado: **RECHAZADO, sin integración a producción.**

Herramienta: `scripts/experiment_goals_doublechance.py --league-id <id>`
(market_id=2, P(1X)=p_home+p_draw etc. desde team_poisson, ≥3 casas,
ventanas de 2 años disjuntas W0/W1/W2). W0 no tiene cuotas de este mercado
en ninguna liga.

| Liga | W1 2021-23 | W2 2023-25 |
|---|---:|---:|
| 573 Allsvenskan | −12.63% (n=166) | −7.47% (n=349) |
| 9 Championship | −11.81% (n=294) | −5.84% (n=823) |
| 770 Uruguay | −3.22% (n=136) | −15.88% (n=330) |

Por lado no hay nada estable: "1X" cambia de signo entre ventanas en 9
(−17.66% → +3.78%) y en 770 (+17.47% → −35.12%); "X2" es negativo en las 6
celdas, que es el mismo sesgo ya conocido del lado "away" de 1X2; "12"
tiene n<12 en todas.

Junto con 345/764 (2026-10-28) son 5 ligas, 0 con señal. En otro entorno
el mismo piloto en 573/9/384/770 tampoco encontró nada.

Sin probar acá: 384, 82 y 72 (su modelo de goles es Dixon-Coles y el
script solo soporta team_poisson). Con 0 de 5 no vale extenderlo. Tampoco
se agregó el mercado a `generate_picks_per_league.py`/`settle_picks.py`:
no hay ninguna liga que lo prendería.

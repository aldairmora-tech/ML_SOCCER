---
name: validar-hipotesis
description: 'Investiga una hipotesis sobre un modelo, feature, mercado o regla de picks con la regla de oro del proyecto: criterio fijado antes de mirar, ventana DEV, 3 ventanas de prueba disjuntas sin mirar el futuro, veredicto en el DIAGNOSTICO de la liga y cambio en rama propia solo si se valida. Usar siempre que el usuario quiera corregir un sesgo o la calibracion, probar una feature, half-life, umbral o mercado nuevo, comprobar si un hallazgo o idea funciona, revisar una regla de produccion o decidir si un cambio de modelo vale la pena, aunque no diga "validar". No usar para buscar bugs o datos malos (salud-proyecto) ni para armar combinadas (voletas).'
argument-hint: "[hipotesis] [liga]"
---

# Validar una hipotesis

Casi todas las ideas de este proyecto se ven bien en una ventana y luego se caen. El rechazo es el resultado normal: 0 de 29
ligas en doble oportunidad y en handicap asiatico, 0 de 20 en la feature de alineaciones. Un trabajo que termina en "no se
valida, no cambio nada" esta bien hecho. El riesgo real es convencerse a mitad de camino, asi que el orden de los pasos importa.

## 1. Delimitar antes de tocar nada

Deja escrito en una frase: que se cambia, en que liga y en que mercado, y que resultado lo confirmaria.

- **Una liga cada vez.** Cada liga se mide y se decide por separado, sin numeros agregados entre ligas ni parametros prestados.
  Que algo funcione en otra liga no es evidencia para esta.
- **Revisa la memoria y el `DIAGNOSTICO_*` de la liga.** Si la idea ya se rechazo en esas ventanas, volver a probarla ahi no
  aporta. Dilo y propon usar datos nuevos.
- **Revisa quien mas usa el codigo.** Por ejemplo, `models/baselines.py` lo comparten muchas ligas. Un cambio para una no debe
  alterar a las demas.

## 2. Reproducir el punto de partida

Mide el comportamiento actual con **el mismo codigo que corre en produccion**, y confirma que obtienes las cifras que motivaron
la hipotesis. Si no coinciden, resuelve eso primero. Un diagnostico viejo de Champions evaluaba Dixon-Coles mientras en vivo
corria `team_poisson`: sus conclusiones no aplicaban a lo que se entregaba.

## 3. Auditar los datos que vas a usar

Para cada columna o bandera nueva, lee el codigo que la escribe y mira ejemplos reales. Pregunta:

- **Que significa de verdad.** `neutral_venue` no indica sede neutral, sino que la sede difiere de la registrada: marca al
  Atletico en el Calderon.
- **Si se conocia antes del partido.** Una bandera calculada con datos de hoy puede filtrar el futuro. Las cuotas tambien: hubo
  lookahead real en 596 partidos.
- **Si en vivo existe igual.** Una feature solo sirve si el script de prediccion puede calcularla igual que en el historico.
- **Si la cobertura aguanta.** Mira nulos por ventana. Las cuotas de tarjetas solo son fiables desde cerca de 2023.

## 4. Fijar el criterio antes de mirar

Escribe el criterio en el docstring del script del experimento **antes de correr las ventanas de prueba**:

- **Ventana DEV:** elige una sola variante, con una regla de seleccion escrita. Debe ser anterior a las de prueba.
- **Al menos 3 ventanas de prueba disjuntas,** con n>500 si se puede. Si el mercado tiene poca historia, usa ventanas anuales.
- **Que debe cumplirse en cada ventana,** con la tolerancia ya escrita.
- **IC95 del bootstrap pareado por partido** para el delta acumulado, que debe excluir el cero.

Metricas segun el caso:

- **Sin cuotas (calidad):** log-loss y ECE por mercado. El log-loss solo no basta, porque una correccion puede mejorarlo y aun
  asi descalibrar.
- **Con cuotas (ROI):** usa `scripts/backtest_historical_roi_v1.py` con `--test-end`, y compara tambien contra la cuota de
  mercado. Revisa cuotas malas y convenciones por casa antes de creer un edge: en handicap asiatico fabricaron ventajas falsas.

Desglosa por lado y linea antes de probar correcciones genericas. El encogimiento uniforme casi siempre ha sido ruido aqui.

## 5. Correr sin mirar el futuro

- Cada prediccion usa solo partidos con `starting_at < T`, y los partidos con la misma hora no se ven entre si.
- Todo parametro aprendido (multiplicadores, calibradores) se aprende tambien hacia adelante, nunca con la ventana completa.
- Corre primero DEV, elige, y solo despues abre las ventanas de prueba.
- Registra cuantas variantes probaste. Ese numero va en el informe.

Parte de `scripts/experiment_champions_home_advantage.py`, que ya trae el recorrido por bloques, las metricas y el bootstrap.
Ejecuta desde el repo con `.venv/Scripts/python.exe -m scripts.<nombre>`, con `PYTHONIOENCODING=utf-8` si imprime nombres de
equipos, y abre la base en solo lectura. Si tarda mas de 2 minutos, correlo en segundo plano.

## 6. Decidir sin mover la meta

Aplica el criterio tal como quedo escrito. Si falla, el veredicto es **no validado**, aunque el resultado sea prometedor o el
fallo no sea estadisticamente claro.

- **No aflojes el criterio ni busques una excusa para la ventana mala.** Comprueba la explicacion antes de escribirla: en
  Champions, la pandemia parecia explicar 2016-21 y los datos la descartaron.
- **Cada ronda extra contamina.** Si pruebas otra variante despues de ver las ventanas de prueba, puedes hacerlo, pero marcala
  como "no es prueba limpia". No sirve por si sola para validar.
- **Para confirmar hacen falta datos no mirados:** una ventana anterior intacta como apoyo, o partidos futuros.
- **Detente a tiempo.** Si varias rondas fallan en lo mismo, no sigas buscando la variante que pase. La siguiente evidencia son datos
  nuevos.

Usa uno de estos veredictos:

| Veredicto | Cuando |
|---|---|
| `VALIDADO` | Cumple todo el criterio en una ronda limpia |
| `NO VALIDADO, CON SENAL` | Falla el criterio, pero hay direccion estable. Sin cambios; queda en observacion con datos nuevos |
| `RECHAZADO` | Sin mejora, o empeora |

Si un resultado solo se sostiene despues de varias rondas, dilo. La excepcion a la regla es decision del usuario: presentala con
sus costos, sin aplicarla por tu cuenta.

## 7. Dejar el resultado

**Diagnostico.** Agrega una seccion al inicio de `picks_log/DIAGNOSTICO_<LIGA>_<id>.md`:

```markdown
## Actualizacion (AAAA-MM-DD) — <tema>

**Veredicto: <veredicto>.** <Que cambia o que no, en una o dos frases.>

### Que se midio
<Codigo evaluado, datos hasta que fecha, criterio tal como se fijo.>

### Tabla por ventana
<Por ventana: n, cada metrica de actual a variante, prediccion frente a observado.>

### Criterio aplicado
<Cada condicion, cumplida o no. Rondas y si fueron limpias. Variantes probadas.>

### Como leer el resultado
<Que sostiene el veredicto, que lo debilita y que explicaciones se descartaron.>

### Decision
<Que queda igual, que pasa con produccion y que evidencia falta.>

Reproduccion: <enlace al script>.
```

Comprueba cada cifra del informe contra la salida del script antes de terminar.

**Si no se valida:** no toques el modelo y dilo claramente. El diagnostico y el script quedan sin commitear, salvo que el usuario
pida otra cosa.

**Si se valida:**

1. Crea una rama propia con `git worktree add`, porque otras sesiones pueden compartir esta carpeta. No cambies de rama aqui ni
   commitees en `main`. El worktree no trae `data/football.duckdb`, que esta fuera de git.
2. Implementa el cambio solo para esa liga, sin alterar a las demas.
3. Agrega tests: el efecto esperado, que no filtra el futuro (mutar un resultado futuro no cambia una prediccion pasada) y que
   las demas ligas siguen dando lo mismo. Corre tambien los tests existentes del modulo.
4. Reentrenar o activar en produccion lo aprueba el usuario. Validar la calidad no prueba que haya ROI.

**Memoria.** Guarda el veredicto, lo que no se deduce del codigo y que no conviene repetir.

## 8. Responder al usuario

Empieza por el veredicto y que cambia en la practica. Sigue con la tabla mas corta que lo sostenga, lo que debilita el resultado
y que queda pendiente. Si el usuario tiene una decision que tomar, nombrala y da tu recomendacion.

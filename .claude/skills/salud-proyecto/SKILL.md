---
name: salud-proyecto
description: Audita la salud del proyecto de futbol: datos malos o incompletos, bugs de pipeline, liquidacion que no cuadra, picks fuera de reglas, modelos entrenados con datos rotos y pendientes olvidados. Verifica cada hallazgo contra la API o el codigo antes de reportarlo. Usar siempre que el usuario pida revisar el estado del proyecto, buscar bugs o data mala, preguntar si algo anda mal o se esta escapando, o antes de confiar en un ROI, reentrenar o cambiar produccion.
argument-hint: "[rapido]"
---

# Salud del proyecto

Los bugs caros de este proyecto no dieron error. Los goles salieron inflados por un cambio de formato de la API, la
cobertura de tiros cayo a 0% y un POST 0-0 se liquido como derrota, y todo siguio corriendo durante semanas. Por eso aqui
no basta con que nada truene: hay que cruzar cada dato con otra fuente y preguntar que dejo de llegar.

## 1. Correr la auditoria

```bash
.venv/Scripts/python.exe -m scripts.auditar_salud --api --tests
```

Tarda cerca de 4 minutos, porque compara 120 dias de calendario con la API. Con el argumento `rapido`, omite `--api --tests`. Si la base esta bloqueada por otro proceso,
dilo y espera: no la copies ni fuerces la apertura.

Genera `picks_log/SALUD_<fecha>.md` y `.json`, y marca cada hallazgo como `nuevo`, `persistente` o `aceptado`.
Lee el `.md` completo. La seccion "Revisado sin problemas" tambien importa, porque ahi estan la tabla de cobertura y los
aciertos contra lo esperado, que pueden verse raros sin cruzar ningun umbral.

## 2. Verificar antes de reportar

Un hallazgo del script es una sospecha. Aplica la regla de oro del proyecto: nada se acepta sin comprobarlo.

Para cada CRITICO, ALTO y `nuevo`:

1. **Comprueba el dato** con una fuente distinta, normalmente la API de SportMonks para ese `fixture_id`, o leyendo el
   codigo que lo escribe. Nunca imprimas el token: los errores de httpx traen la URL con el token.
2. **Busca la causa raiz**: que script escribe ese dato y que dejo de hacer. Varios hallazgos suelen ser una sola causa.
3. **Mide el impacto en produccion**: que ligas, mercados y modelos lo usan, y desde que fecha. Una fuente caida que
   ningun modelo usa es deuda menor; la misma fuente siendo feature de un modelo activo es urgente.

Clasifica cada uno como `CONFIRMADO`, `FALSA ALARMA` o `SIN VERIFICAR`, y di por que.

## 3. Mirar lo que el script no ve

El script solo encuentra lo que ya se sabe buscar. Revisa ademas:

- **Pendientes olvidados.** Busca en la memoria del proyecto "Not yet done", "pendiente", "revisar" o "recheck", y
  comprueba si cada uno sigue vigente. Las fechas de revision que ya pasaron son los primeros.
- **Cambios recientes.** `git log` desde la ultima auditoria: lee el diff de cualquier cambio en ingesta, liquidacion,
  features o seleccion, buscando el mismo tipo de error que ya ocurrio.
- **Limites conocidos.** Hoy no se recalculan las patas de las voletas contra la base.

## 4. Reportar

Responde en el chat con este orden, breve y en lenguaje claro:

1. **Veredicto** en una frase: se puede confiar hoy en los picks y en el ROI, si o no, y por que.
2. **Confirmados**, de mayor a menor impacto: que pasa, desde cuando, que afecta, evidencia con ids reales y como se
   arregla. Agrupa por causa raiz.
3. **Falsas alarmas** y **sin verificar**, una linea cada una.
4. **Resueltos** desde la ultima corrida, si hay.

Si no hay nada grave, dilo sin inflar lo menor.

## 5. No arreglar sin permiso

La auditoria no cambia datos. Reparar la base, reliquidar, reentrenar o tocar produccion lo decide el usuario. Propon el
arreglo y espera. Al reparar, primero un respaldo de la base y una prueba de regresion.

## 6. Hacer que no vuelva a escaparse

- **Bug nuevo que el script no detecto:** agrega el chequeo a `scripts/auditar_salud.py`, con prueba en
  `tests/test_auditar_salud.py` si es logica pura. Asi cada bug encontrado queda vigilado para siempre.
- **Falsa alarma repetida:** corrige el chequeo. Si es algo real pero aceptado, agregalo a `conocidos.json` con `motivo`
  y `revisar_el`. Sin fecha el hallazgo vuelve a contar, para que aceptar algo no lo silencie para siempre.
- **Reparacion de datos hecha:** agrega su hora a `REPARACIONES_DATOS`, asi se detectan los modelos entrenados antes.
- **Hallazgo confirmado importante:** guardalo en la memoria del proyecto, sin duplicar lo que ya este.

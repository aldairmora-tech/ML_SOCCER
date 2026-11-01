# EXPERIMENTO_ALDAIR

Paquete completo para entrenar modelos de predicción deportiva usando SportMonks API.

## 📦 Qué Incluye

### Base de Datos
- **`data/football.duckdb`** (~4 GB)
  - Base de datos SQL con toda la información histórica de partidos
  - Tablas: fixtures, teams, leagues, seasons, events, lineups, statistics, etc.

### Datos Raw
- **`data/raw/`** (~26,817 archivos)
  - JSON comprimido del API de SportMonks
  - Estructura por tipo: `core_types/`, `core_states/`, `football_fixtures/`

### Datos Procesados
- **`data/processed/`**
  - `types.parquet` - Información de tipos de eventos
  - `entitlements.json` - Permisos del API
  - Checkpoints de fases anteriores
  - Muestras de fixtures

### Modelos Entrenados
- **`artifacts/`**
  - `dixon_coles_params.json` - Parámetros del modelo de goles
  - `residual_boost_model.txt` - LightGBM para residuales
  - `corners_model.txt` - Modelo de córners
  - `cards_model.txt` - Modelo de tarjetas
  - `manifest.json` - Metadatos y versionado

### Código de Features
- **`features/`**
  - `build_elo_features.py` - Features de ELO
  - `build_form_features.py` - Features de forma/historial
  - `build_lineup_features.py` - Features de XI/alineación
  - `build_h2h_features.py` - Features de cabeza a cabeza
  - `cards_target.py` - Target de tarjetas
  - `corners_target.py` - Target de córners
  - `goals_target.py` - Target de goles
  - + más (referee, style, context, etc.)

### Código de Modelos
- **`models/`**
  - `dixon_coles.py` - Modelo de Poisson bivariado
  - `residual_boost.py` - LightGBM para residuales
  - `count_model.py` - Modelo de conteos
  - `count_dispersion.py` - Estimación de dispersión

### Scripts Principales
- **`scripts/train_final_models.py`** ⭐
  - Script principal para entrenar los 3 modelos (goles, córners, tarjetas)
  - Uso: `python scripts/train_final_models.py`
  - Opciones: `python scripts/train_final_models.py --cards-only`

- **`scripts/predict.py`**
  - Hacer predicciones usando los modelos entrenados
  - Carga los artefactos de `artifacts/`

- **`scripts/league_config.py`**
  - Configuración de ligas, cutoffs, mercados servidos
  - Define qué ligas y año de corte usa cada modelo

- **`scripts/generate_picks.py`**
  - Genera picks/predicciones del día

### Dependencias
- **`requirements.txt`**
  - Todas las librerías necesarias
  - Incluye: duckdb, lightgbm, scipy, numpy, pandas, etc.

## 🚀 Cómo Usar

### 1. Copiar la Estructura

```bash
python EXPERIMENTO_ALDAIR_setup.py C:\Users\DELL\mi_nuevo_proyecto
```

Esto copia todo lo anterior a tu nuevo proyecto.

### 2. Configurar Ambiente

```bash
cd mi_nuevo_proyecto
python -m venv .venv
.venv\Scripts\activate  # Windows
# o: source .venv/bin/activate  # Linux/Mac
pip install -r requirements.txt
```

### 3. Configurar Credenciales

```bash
cp .env.example .env
# Edita .env y agrega tu SPORTMONKS_API_TOKEN
```

### 4. Entrenar Modelos

```bash
python scripts/train_final_models.py
```

Esto entrena 3 modelos:
- **Goles**: Dixon-Coles + LightGBM residual
- **Córners**: LightGBM-NB
- **Tarjetas**: LightGBM-NB

Artifacts se guardan en `artifacts/`

### 5. Hacer Predicciones

```bash
python scripts/predict.py
```

## 📊 Estructura de Datos en la BD

### Tablas Principales

```sql
-- Ligas y temporadas
SELECT * FROM leagues;
SELECT * FROM seasons;

-- Equipos y venues
SELECT * FROM teams;
SELECT * FROM venues;

-- Partidos
SELECT * FROM fixtures
WHERE starting_at > '2023-01-01'
LIMIT 10;

-- Estadísticas por partido
SELECT * FROM fixture_statistics
WHERE fixture_id = 123;

-- Eventos (goles, tarjetas, etc)
SELECT * FROM events
WHERE fixture_id = 123
ORDER BY minute;

-- Alineaciones
SELECT * FROM lineups
WHERE fixture_id = 123;

-- Árbitros
SELECT * FROM referees;
```

## 🎯 Modelos Disponibles

### 1. Goles (Goals)
- **Modelo base**: Dixon-Coles (Poisson bivariado)
- **Mejora**: LightGBM en residuales
- **Features**: ELO, forma, H2H, referee, context
- **Ligas**: 7 ligas principales (v1)
- **Archivo**: `artifacts/dixon_coles_params.json` + `residual_boost_model.txt`

### 2. Córners
- **Modelo**: LightGBM con dispersión (NB)
- **Features**: Córners propios/contra, ELO, forma, shots
- **Ligas**: 7 ligas principales
- **Archivo**: `artifacts/corners_model.txt`

### 3. Tarjetas
- **Modelo**: LightGBM con dispersión (NB)
- **Features**: Tarjetas propias/contra, faltas, referee, XI, stats nuevas
- **Ligas**: 32 ligas en pool
- **Archivo**: `artifacts/cards_model.txt`

## 📈 Features Disponibles

### Contexto
- `is_home` - Es local
- `is_second_leg` - Segunda vuelta
- `neutral_venue` - Venue neutral
- `rest_days` - Días de descanso
- `matches_last_14d` - Partidos últimos 14 días
- `league_position` - Posición en liga

### ELO
- `own_elo` - ELO propio
- `opp_elo` - ELO rival
- `elo_diff` - Diferencia

### Forma (últimos 5 partidos)
- `own_goals_for_rate` - Promedio goles a favor
- `own_goals_against_rate` - Promedio goles en contra
- `own_goals_rolling5` - Goles últimos 5 partidos
- Similar para córners, tarjetas, faltas

### H2H (Cabeza a Cabeza)
- `h2h_goals_for_rate` - Promedio goles H2H
- `h2h_effective_sample` - Tamaño de muestra

### XI (Alineación)
- `xi_xi_match` - Coincidencia XI
- `xi_turnover` - Rotación de jugadores

### Árbitro
- `referee_card_rate` - Tasa de tarjetas del árbitro
- `referee_effective_sample` - Muestra efectiva

## 🔧 Personalizar Entrenamiento

### Cambiar Ligas
Edita `scripts/league_config.py`:
```python
V1_LEAGUE_IDS = [2, 13, 18, ...]  # Agrega/quita IDs de liga
```

### Cambiar Hiperparámetros
En `scripts/train_final_models.py`:
```python
DC_CONFIG = DixonColesConfig(xi=0.0005, home_advantage=0.27)
```

### Agregar Features
En el directorio `features/`, crea tu feature builder:
```python
def build_my_feature(df, config):
    # Lógica
    return feature_rows
```

Luego agrégalo en `train_final_models.py`:
```python
MY_FEATURE_NAMES = (...)
CARDS_FEATURE_NAMES = CARDS_FEATURE_NAMES + MY_FEATURE_NAMES
```

## 📚 Documentación Adicional

Revisa los reportes en el proyecto original:
- `reports/18_fase4_validation_goals.md` - Validación de goles
- `reports/19_fase4_validation_corners.md` - Validación de córners
- `reports/20_fase4_validation_cards.md` - Validación de tarjetas
- `reports/42_cards_new_stats_extension.md` - Features nuevas

## ⚠️ Notas Importantes

1. **API Token**: Necesitas un token válido de SportMonks para:
   - Actualizar datos
   - Consultar nuevas ligas
   - El entrenamiento con datos históricos NO necesita token

2. **Tamaño**: La estructura completa es ~4.5 GB
   - Asegúrate de tener espacio

3. **Tiempo de Entrenamiento**:
   - Goles: ~2-3 minutos
   - Córners: ~1-2 minutos
   - Tarjetas: ~3-5 minutos

4. **DuckDB**:
   - Lee la BD en modo read-only durante entrenamiento
   - No modificas la BD al entrenar
   - Para agregar datos nuevos, usa scripts de ingest

## 🎓 Próximos Pasos

1. Entrena el modelo base: `python scripts/train_final_models.py`
2. Revisa los artifacts en `artifacts/`
3. Haz predicciones: `python scripts/predict.py`
4. Experimenta con:
   - Nuevas features
   - Diferentes hiperparámetros
   - Más/menos ligas
   - Diferentes cutoffs temporales

## 💡 Tips para Experimentación

- **Mantén un registro** de qué cambios hiciste y resultados
- **Usa reportes** para documentar backtests
- **Compara métricas**: log_loss, ECE, calibración
- **Valida walk-forward**: entrena hasta T, predice T+1
- **Cuidado con overfitting**: más features ≠ mejor modelo

---

¡Éxito con tu EXPERIMENTO_ALDAIR! 🚀

#!/usr/bin/env python3
"""
EXPERIMENTO_ALDAIR - Setup Script
Copia toda la estructura necesaria para entrenar modelos en tu nuevo proyecto.

Uso:
    python EXPERIMENTO_ALDAIR_setup.py <ruta_destino>

Ejemplo:
    python EXPERIMENTO_ALDAIR_setup.py C:\Users\DELL\mi_nuevo_proyecto

El script copia:
    - data/football.duckdb (base de datos principal ~4GB)
    - data/raw/* (todos los datos raw)
    - data/processed/* (datos procesados)
    - artifacts/* (modelos ya entrenados como referencia)
    - features/* (código de features)
    - models/* (código de modelos)
    - ingest/* (código de ingest)
    - scripts/train_final_models.py (script principal de entrenamiento)
    - scripts/predict.py (script de predicción)
    - scripts/league_config.py (configuración de ligas)
    - requirements.txt
    - .env.example
"""

import sys
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

# Directorios y archivos a copiar
ITEMS_TO_COPY = [
    # Directorios completos
    ("data", "data"),
    ("artifacts", "artifacts"),
    ("features", "features"),
    ("models", "models"),
    ("ingest", "ingest"),
    ("backtest", "backtest"),
    ("tests", "tests"),
    # Archivos específicos del directorio scripts
    ("scripts/train_final_models.py", "scripts/train_final_models.py"),
    ("scripts/predict.py", "scripts/predict.py"),
    ("scripts/league_config.py", "scripts/league_config.py"),
    ("scripts/generate_picks.py", "scripts/generate_picks.py"),
    # Archivos de configuración
    (".env.example", ".env.example"),
    ("requirements.txt", "requirements.txt"),
    ("pyproject.toml", "pyproject.toml"),
    (".gitignore", ".gitignore"),
]

def copy_item(src_rel: str, dst_rel: str, src_root: Path, dst_root: Path) -> None:
    """Copia un archivo o directorio."""
    src = src_root / src_rel
    dst = dst_root / dst_rel

    if not src.exists():
        print(f"⚠️  No encontrado: {src_rel}")
        return

    if src.is_dir():
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        print(f"✅ Copiado directorio: {dst_rel}")
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"✅ Copiado archivo: {dst_rel}")

def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)

    dest_path = Path(sys.argv[1]).resolve()

    if not dest_path.parent.exists():
        print(f"❌ La carpeta padre no existe: {dest_path.parent}")
        sys.exit(1)

    if dest_path.exists() and list(dest_path.iterdir()):
        response = input(f"⚠️  {dest_path} ya existe y no está vacía. ¿Continuar? (s/n): ")
        if response.lower() != 's':
            sys.exit(0)

    dest_path.mkdir(parents=True, exist_ok=True)

    print(f"\n🚀 Copiando estructura a: {dest_path}\n")

    for src_rel, dst_rel in ITEMS_TO_COPY:
        copy_item(src_rel, dst_rel, REPO_ROOT, dest_path)

    print(f"\n✨ ¡Hecho! Estructura copiada a {dest_path}")
    print("\n📋 Próximos pasos:")
    print("  1. cd " + str(dest_path))
    print("  2. python -m venv .venv")
    print("  3. .venv\\Scripts\\activate (Windows) o source .venv/bin/activate (Linux/Mac)")
    print("  4. pip install -r requirements.txt")
    print("  5. cp .env.example .env")
    print("  6. Edita .env con tu SPORTMONKS_API_TOKEN")
    print("  7. python scripts/train_final_models.py")

if __name__ == "__main__":
    main()

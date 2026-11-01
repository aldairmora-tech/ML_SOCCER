from __future__ import annotations

import json
from pathlib import Path


class Checkpoint:
    """Rastrea que unidades de ingesta (p.ej. 'league:23/season:2024') ya
    terminaron, para poder matar un script de ingesta largo y retomarlo sin
    volver a descargar lo ya hecho."""

    def __init__(self, path: Path):
        self._path = path
        self._done: set[str] = self._load()

    def _load(self) -> set[str]:
        if not self._path.exists():
            return set()
        with self._path.open("r", encoding="utf-8") as fh:
            return set(json.load(fh))

    def is_done(self, unit_id: str) -> bool:
        return unit_id in self._done

    def mark_done(self, unit_id: str) -> None:
        self._done.add(unit_id)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("w", encoding="utf-8") as fh:
            json.dump(sorted(self._done), fh)

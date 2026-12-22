"""Kleine Datei-Helfer."""
from __future__ import annotations

import time
from pathlib import Path


def replace_retry(tmp: Path, path: Path, tries: int = 40, wait: float = 0.025) -> None:
    """Atomar ersetzen. Unter Windows schlägt das fehl, solange jemand die Zieldatei gerade liest
    (paralleler Lesezugriff, Virenscanner, Indexer) – dann kurz warten und erneut versuchen (max. ~1 s)."""
    for i in range(tries):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)

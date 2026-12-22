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


def remove_all(paths, tries: int = 20, wait: float = 0.05) -> bool:
    """Mehrere Dateien „alles oder nichts“ löschen. Unter Windows lässt sich eine Datei, die gerade jemand offen hat
    (Player, Vorschau, Download), weder löschen noch umbenennen. Darum erst alle umbenennen (mit kurzem Warten);
    klemmt eine, werden die schon umbenannten zurückgeholt → False, und nichts ist halb gelöscht.
    Eine Datei, die inzwischen schon weg ist, zählt als gelöscht."""
    moved: list[tuple[Path, Path]] = []

    def rollback() -> None:
        for orig, t in reversed(moved):
            try:
                t.replace(orig)
            except OSError:
                pass

    for p in paths:
        p = Path(p)
        tmp = p.with_name(p.name + ".weg")
        for i in range(tries):
            try:
                p.replace(tmp)
                moved.append((p, tmp))
                break
            except FileNotFoundError:               # schon weg (z. B. gerade umbenannt/gelöscht) → gut so
                break
            except PermissionError:
                if i == tries - 1:
                    rollback()
                    return False
                time.sleep(wait)
            except OSError:
                rollback()
                return False
    for _orig, t in moved:
        try:
            t.unlink()
        except OSError:
            pass
    return True

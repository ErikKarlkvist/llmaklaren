"""Hela filer skrivs i ett steg. En fil i data/ läses av flera skript samtidigt (ticken, rundorna, flera `q.py`), och
`write_text` tömmer filen innan den fylls: den som läser just då får en tom eller halv fil. Här skrivs innehållet till
en tillfällig fil i samma mapp, som sedan byter namn. Läsaren ser alltid den gamla eller den nya filen, aldrig något
mitt emellan. Importerar inget eget, eftersom bot/cloud.py används innan bot/config.py är klar."""
import os
import uuid
from pathlib import Path

SUFFIX = ".tmp"         # matchar inget mönster i cloud.PATTERNS, så en tillfällig fil skickas aldrig till molnet


def write(path, text: str, mtime: float | None = None):
    """Ersätter `path` med `text`. `mtime` sätts före bytet, så att ingen hinner se filen med fel ålder."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}{SUFFIX}")
    try:
        tmp.write_text(text, encoding="utf-8")
        if mtime is not None:
            os.utime(tmp, (mtime, mtime))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

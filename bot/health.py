"""Hälsan i datakällorna. En källa som strular får aldrig skriva över bra data med tom, och det ska synas när den gör det.

Hämtarna rapporterar hit (`report`), och `q.py health` visar varje källa: när den senast gav data, hur mycket, och
ett ! på det som är tomt, gammalt eller mest misslyckades."""
import json
import os
from datetime import datetime

from . import config as C

FILE = C.DATA / "health.json"
FAIL_SHARE = 0.3          # så stor andel misslyckade anrop gör hämtningen till ett problem
RETRY_MIN = 60            # och då försöker hämtaren igen efter så många minuter, i stället för att vänta ut cachen


def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def bad(failed: int, total: int) -> bool:
    return bool(total) and failed / total > FAIL_SHARE


def report(source: str, got: int, failed: int, total: int) -> bool:
    """Sparar utfallet av en hämtning. Ger True om den mest misslyckades."""
    d = _load()
    now = datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M")
    prev = d.get(source, {})
    row = {"ts": now, "got": got, "failed": failed, "total": total,
           "ok_ts": prev.get("ok_ts") if bad(failed, total) else now}
    d[source] = row
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return bad(failed, total)


def retry_soon(path, hours: float):
    """Ställer tillbaka cachens ålder så att den går ut om RETRY_MIN minuter."""
    t = datetime.now().timestamp() - hours * 3600 + RETRY_MIN * 60
    os.utime(path, (t, t))


def problems() -> list[str]:
    """Källor vars senaste hämtning mest misslyckades, en rad per källa."""
    return [f"{s}: {r['failed']} av {r['total']} anrop misslyckades {r['ts']}"
            + (f", senast hel {r['ok_ts']}" if r.get("ok_ts") else ", aldrig hel sedan mätningen började")
            for s, r in sorted(_load().items()) if bad(r.get("failed", 0), r.get("total", 0))]

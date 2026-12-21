"""Vem som äger vad, och hur en trigger ser ut för en viss bot.

Triggers som bygger på ett innehav ("och vi har en position") räknas på alla botars innehav, inte bara Termys.
Varje bot ser texten och styrkan bara för det den själv äger. De andra ser triggern neutralt, eller inte alls
om den bara finns för att någon annan äger aktien. Ingen bot får veta vad en annan äger."""
import re

from . import bots as B, instruments as I, ledger as L

HELD_RE = re.compile(r",? och vi har en position( i den)?")
PRIVATE = ("held_by", "only_held")           # följer aldrig med ut till en bots vy eller till panelen


def mine() -> set:
    """Den valda botens innehav som underliggande (ett certifikat på NVDA räknas som NVDA)."""
    _, pos = L.state()
    reg = I.load()
    return {reg[t]["underlying"] if t in reg else t for t in pos}


def by_bot(log=None) -> dict:
    """Innehaven per bot som läser triggers (regelbotarna gör det inte). En bot som inte går att läsa hoppas över."""
    out = {}
    for b in B.ORDER:
        if b in B.RULE_BOTS:
            continue
        try:
            with B.use(b):
                out[b] = mine()
        except Exception as ex:
            if log:
                log(f"[{B.name(b)}] kunde inte läsa innehaven: {ex!r}")
    return out


def anywhere() -> set:
    """Allt som någon bot äger eller väntar på, som instrument och som underliggande. Sådant får ingen sluta bevaka."""
    out = set()
    for b in B.ORDER:
        try:
            with B.use(b):
                _, pos = L.state()
                reg = I.load()
                for t in set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"}:
                    out |= {t, reg[t]["underlying"]} if t in reg else {t}
        except Exception:
            continue
    return out


def tag(triggers: list, held: dict) -> list:
    """Märker varje innehavstrigger med vilka botar som äger aktien (`held_by`)."""
    for t in triggers:
        if t.get("held") or HELD_RE.search(t["why"]):
            t["held"] = True
            t["held_by"] = sorted(b for b, s in held.items() if t["ticker"] in s)
    return triggers


def view(triggers: list, bot: str | None = None) -> list:
    """Triggerlistan som en bot ska se den."""
    bot = bot or B.current()
    out = []
    for t in triggers:
        clean = {k: v for k, v in t.items() if k not in PRIVATE}
        if not t.get("held") and not HELD_RE.search(t["why"]):
            out.append(clean)
            continue
        by = t.get("held_by")
        if (bot in by) if by is not None else bot == "main":     # triggers från före held_by gällde Termys innehav
            out.append(clean)
        elif not t.get("only_held"):
            out.append({**{k: v for k, v in clean.items() if k != "held"},
                        "why": HELD_RE.sub("", t["why"]), "strong": False})
    return out


def neutral(why: str, ticker: str, own: set | None = None) -> str:
    """En sparad händelse: "och vi har en position" står kvar bara om boten äger aktien nu."""
    own = mine() if own is None else own
    return why if ticker in own else HELD_RE.sub("", why)

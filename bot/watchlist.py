"""Bevakningslistan som botarna själva bygger vidare på. Startlistan står i config (SEED_SE, SEED_US).
Ändringar görs bara via `trade.py watch add|drop` och sparas i data/watchlist.json. Listan är gemensam: varje
LLM-bot får lägga till, och `by` säger vem som gjorde det (utan `by`: Termy, som var ensam om listan förut).
Varje LLM-bot har C.WATCH_SLOTS egna platser. En bot kan ta också en aktie som redan bevakas på en egen plats (`follow`),
och en aktie ligger kvar så länge någon bot har den på en plats. Startlistan och de automatiska tilläggen är gemensamma
tills en bot tar dem, och en bot som har platser kvar när listan är full byter ut en av dem."""
import json
from datetime import datetime

import yfinance as yf

from . import config as C


def load() -> dict:
    try:
        d = json.loads(C.WATCH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    for k in ("added", "removed", "follow", "log"):
        d.setdefault(k, {} if k != "log" else [])
    return d


def _save(d):
    C.WATCH_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def current() -> set[str]:
    d = load()
    return (set(C.SEED_SE) | set(C.SEED_US) | set(d["added"])) - set(d["removed"])


def changes_today(d, by: str | None = None) -> int:
    """Dagens ändringar. Med `by`: den botens egna plus de automatiska, så att en bot inte äter upp en annans kvot."""
    today = datetime.now(C.TZ).date().isoformat()
    return sum(1 for e in d["log"] if e["ts"][:10] == today and (by is None or e.get("auto") or e.get("by", "main") == by))


def owners(d, t: str) -> list[str]:
    """Botarna som har aktien på en egen plats: den som lade till den, och de som tagit den efteråt (`follow`)."""
    a = d["added"].get(t)
    first = [a.get("by", "main")] if a and not a.get("auto") else []
    return first + [b for b in d["follow"].get(t, {}) if b not in first]


def slots_used(d, by: str) -> int:
    """Botens egna platser. Det andra bevakar syns ändå och kostar ingen plats förrän boten själv tar aktien."""
    return sum(1 for t in {*d["added"], *d["follow"]} if by in owners(d, t))


def shared(d, held=()) -> list[str]:
    """Aktier som ingen bot har på en egen plats, och som går att byta ut när listan är full: de på prov först."""
    auto = [t for t, v in d["added"].items() if v.get("auto")]
    seed = [t for t in (*C.SEED_SE, *C.SEED_US) if t not in d["removed"]]
    return [t for t in auto + seed if t not in held and not owners(d, t)]


def auto_today(d) -> int:
    today = datetime.now(C.TZ).date().isoformat()
    return sum(1 for e in d["log"] if e["ts"][:10] == today and e.get("auto"))


def normalize(t: str) -> str:
    t = t.upper().strip()
    if t in C.SEED_SE or t in C.SEED_US or t.endswith(".ST"):
        return t
    if t + ".ST" in C.SEED_SE:
        return t + ".ST"
    return t


def check(t: str) -> dict:
    """Finns tickern på Yahoo, handlas den i Stockholm eller USA, och är den likvid nog?"""
    mkt = C.market_of(t)
    hist = yf.Ticker(t).history(period="1mo", interval="1d", auto_adjust=False)
    if hist is None or len(hist) < 10:
        raise ValueError(f"{t}: hittar ingen kurshistorik på Yahoo")
    turnover = float((hist["Close"] * hist["Volume"]).tail(20).mean())
    if turnover < C.WATCH_MIN_TURNOVER[mkt]:
        cur = C.MARKETS[mkt]["currency"]
        raise ValueError(f"{t}: snittomsättning {turnover / 1e6:.0f} M {cur}/dag, kravet är "
                         f"{C.WATCH_MIN_TURNOVER[mkt] / 1e6:.0f} M (för illikvid)")
    try:
        info = yf.Ticker(t).get_fast_info()
        exch = (getattr(info, "exchange", None) or "").upper()
    except Exception:
        exch = ""
    if mkt == "US" and exch and exch not in ("NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS", "NASDAQ", "NYSE"):
        raise ValueError(f"{t}: handlas på {exch}, bara NYSE/Nasdaq är tillåtet")
    return {"market": mkt, "turnover": round(turnover), "last": float(hist["Close"].iloc[-1])}


def add(t: str, words: list[str], reason: str, auto: bool = False, by: str = "main", held=()) -> str:
    """`auto`: tillagd på prov av kandidatsökningen (bot/discover.py), inte av en beslutsrunda. `held`: det som någon
    bot äger eller väntar på, så att förslagen på vad som kan bytas ut går att ta bort."""
    t = normalize(t)
    d = load()
    cur = current()
    now = datetime.now(C.TZ).replace(microsecond=0).isoformat()
    full = len(cur) >= C.WATCH_MAX
    if auto and t in cur:
        raise ValueError(f"{t} bevakas redan")
    if auto and full:
        raise ValueError(f"listan är full ({C.WATCH_MAX})")
    if t in cur and by in owners(d, t):
        raise ValueError(f"{t} bevakas redan av dig")
    if not auto and slots_used(d, by) >= C.WATCH_SLOTS:
        raise ValueError(f"dina {C.WATCH_SLOTS} platser är fulla. Ta bort en egen först med `trade.py watch drop`")
    changes = changes_today(d, by)
    if changes >= C.WATCH_MAX_CHANGES_PER_DAY:
        raise ValueError(f"redan {C.WATCH_MAX_CHANGES_PER_DAY} ändringar idag")
    if t in cur:                                    # bevakas redan: ta den på en egen plats, så att ingen annan tar bort den
        d["follow"].setdefault(t, {})[by] = {"added": now, "reason": reason}
        d["log"].append({"ts": now, "op": "add", "ticker": t, "reason": reason, "by": by})
        _save(d)
        return f"{t} (fanns redan på listan, nu på en egen plats)"
    who = {} if auto else {"by": by}
    words = [w.strip().lower() for w in words if w.strip()]
    if not words or any(len(w) < 3 for w in words):
        raise ValueError("ange sökord för nyhetsmatchning, minst 3 tecken var (t.ex. \"volvo cars,volvo car\")")
    info = check(t)
    if full:                                        # prövas sist: byt inte ut något för en aktie som ändå nekas
        if changes + 2 > C.WATCH_MAX_CHANGES_PER_DAY:
            raise ValueError(f"listan är full ({C.WATCH_MAX}), och ett byte kräver två ändringar men du har bara en kvar idag")
        raise ValueError(f"listan är full ({C.WATCH_MAX}). {t} går att bevaka, men byt ut en gemensam aktie först med "
                         f"`trade.py watch drop`, till exempel {', '.join(shared(d, held)[:8]) or 'ingen är ledig just nu'}")
    if t in d["removed"]:
        d["removed"].pop(t)
    if t not in C.SEED_SE and t not in C.SEED_US:
        d["added"][t] = {"words": words, "added": now, "reason": reason, "turnover": info["turnover"], **({"auto": True} if auto else {}), **who}
    elif not auto:
        d["follow"].setdefault(t, {})[by] = {"added": now, "reason": reason}
    d["log"].append({"ts": now, "op": "add", "ticker": t, "reason": reason, **({"auto": True} if auto else {}), **who})
    _save(d)
    cur_ = C.MARKETS[info["market"]]["currency"]
    return f"{t} ({C.MARKETS[info['market']]['name']}, {info['turnover'] / 1e6:.0f} M {cur_}/dag)"


def drop(t: str, reason: str, held: set[str], by: str = "main") -> str:
    """Lämnar botens egen plats, eller tar bort en gemensam aktie. Aktien ligger kvar på listan om den är gemensam eller
    om en annan bot har den på en plats. `held`: det som någon bot äger eller väntar på, som aldrig försvinner."""
    t = normalize(t)
    d = load()
    if t not in current():
        raise ValueError(f"{t} bevakas inte")
    own = owners(d, t)
    others = [b for b in own if b != by]
    if others and by not in own:
        raise ValueError(f"{t} bevakas av en annan förvaltare och tas bara bort av den")
    a = d["added"].get(t)
    stays = by in own and (others or not a or a.get("auto"))
    if not stays and t in held:
        raise ValueError(f"{t} ägs eller har en väntande order eller ett derivat. Den kan inte tas bort nu")
    if changes_today(d, by) >= C.WATCH_MAX_CHANGES_PER_DAY:
        raise ValueError(f"redan {C.WATCH_MAX_CHANGES_PER_DAY} ändringar idag")
    now = datetime.now(C.TZ).replace(microsecond=0).isoformat()
    follow = d["follow"].get(t, {})
    follow.pop(by, None)
    if stays:
        if a and not a.get("auto") and a.get("by", "main") == by:      # nästa bot tar över raden, med sitt eget skäl
            a.update(follow.pop(others[0]), by=others[0])
    elif a:
        d["added"].pop(t)
    else:
        d["removed"][t] = {"date": now, "reason": reason}
    if not follow:
        d["follow"].pop(t, None)
    d["log"].append({"ts": now, "op": "drop", "ticker": t, "reason": reason, "by": by})
    _save(d)
    return t

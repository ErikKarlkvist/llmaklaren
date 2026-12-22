"""Bevakningslistan som botarna själva bygger vidare på. Startlistan står i config (SEED_SE, SEED_US).
Ändringar görs bara via `trade.py watch add|drop` och sparas i data/watchlist.json. Listan är gemensam: varje
LLM-bot får lägga till, och `by` säger vem som gjorde det (utan `by`: Termy, som var ensam om listan förut).
Varje LLM-bot har C.WATCH_SLOTS egna platser. Startlistan och de automatiska tilläggen är gemensamma: de tar ingen
bots plats, och en bot som har platser kvar när listan är full byter ut en av dem."""
import json
from datetime import datetime

import yfinance as yf

from . import config as C


def load() -> dict:
    try:
        d = json.loads(C.WATCH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    for k in ("added", "removed", "log"):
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


def slots_used(d, by: str) -> int:
    """Botens egna platser: det den själv lagt till. Det en annan bot bevakar syns för alla och kostar ingen plats."""
    return sum(1 for v in d["added"].values() if not v.get("auto") and v.get("by", "main") == by)


def shared(d, held=()) -> list[str]:
    """Gemensamma aktier som går att byta ut när listan är full: först de på prov, sedan startlistans."""
    auto = [t for t, v in d["added"].items() if v.get("auto")]
    seed = [t for t in (*C.SEED_SE, *C.SEED_US) if t not in d["removed"]]
    return [t for t in auto + seed if t not in held]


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
    if t in cur:
        raise ValueError(f"{t} bevakas redan, och du ser samma data. Den tar ingen av dina platser")
    if not auto and t not in C.SEED_SE and t not in C.SEED_US and slots_used(d, by) >= C.WATCH_SLOTS:
        raise ValueError(f"dina {C.WATCH_SLOTS} platser är fulla. Ta bort en egen först med `trade.py watch drop`")
    if len(cur) >= C.WATCH_MAX:
        raise ValueError(f"listan är full ({C.WATCH_MAX}). Byt ut en gemensam aktie först med `trade.py watch drop`, "
                         f"till exempel {', '.join(shared(d, held)[:8]) or 'ingen är ledig just nu'}")
    if changes_today(d, by) >= C.WATCH_MAX_CHANGES_PER_DAY:
        raise ValueError(f"redan {C.WATCH_MAX_CHANGES_PER_DAY} ändringar idag")
    who = {} if auto else {"by": by}
    words = [w.strip().lower() for w in words if w.strip()]
    if not words or any(len(w) < 3 for w in words):
        raise ValueError("ange sökord för nyhetsmatchning, minst 3 tecken var (t.ex. \"volvo cars,volvo car\")")
    info = check(t)
    now = datetime.now(C.TZ).replace(microsecond=0).isoformat()
    if t in d["removed"]:
        d["removed"].pop(t)
    if t not in C.SEED_SE and t not in C.SEED_US:
        d["added"][t] = {"words": words, "added": now, "reason": reason, "turnover": info["turnover"], **({"auto": True} if auto else {}), **who}
    d["log"].append({"ts": now, "op": "add", "ticker": t, "reason": reason, **({"auto": True} if auto else {}), **who})
    _save(d)
    cur_ = C.MARKETS[info["market"]]["currency"]
    return f"{t} ({C.MARKETS[info['market']]['name']}, {info['turnover'] / 1e6:.0f} M {cur_}/dag)"


def drop(t: str, reason: str, held: set[str], by: str = "main") -> str:
    """`held`: det som någon bot äger eller väntar på. En annan bots tillägg tas bara bort av den boten."""
    t = normalize(t)
    d = load()
    if t not in current():
        raise ValueError(f"{t} bevakas inte")
    if t in held:
        raise ValueError(f"{t} ägs eller har en väntande order eller ett derivat. Den kan inte tas bort nu")
    a = d["added"].get(t)
    if a and not a.get("auto") and a.get("by", "main") != by:
        raise ValueError(f"{t} är tillagd av en annan förvaltare och tas bara bort av den")
    if changes_today(d, by) >= C.WATCH_MAX_CHANGES_PER_DAY:
        raise ValueError(f"redan {C.WATCH_MAX_CHANGES_PER_DAY} ändringar idag")
    now = datetime.now(C.TZ).replace(microsecond=0).isoformat()
    if t in d["added"]:
        d["added"].pop(t)
    else:
        d["removed"][t] = {"date": now, "reason": reason}
    d["log"].append({"ts": now, "op": "drop", "ticker": t, "reason": reason, "by": by})
    _save(d)
    return t

"""Villkorade köp som ticken sköter mellan rundorna (data/conds.json), på samma sätt som utgångarna i bot/exits.py:
en köporder som ligger och väntar tills underliggande aktie uppfyller villkoren, och som makuleras om de inte
slår in i tid. Riskreglerna prövas när ordern läggs, precis som för en vanlig order.

  --vwap          kursen på rätt sida om dagens VWAP (över för köp, bull och long, under för bear och short)
  --håller        kursen på rätt sida om gårdagens stängning (dag två efter en kvällstrigger: rörelsen håller)
  --efter 20:30   tidigast det klockslaget, svensk tid, varje dag ordern gäller
  --över 250      underliggande kurs minst så hög
  --under 240     underliggande kurs högst så låg
  --dagar 1       gäller idag och så många handelsdagar till (standard 1, högst 5). Sedan makuleras ordern

Villkoren prövas bara när ordern går att fylla (instrumentet handlas och underliggande har en kurs från idag), och
ordern fylls i samma tick som de är uppfyllda. Ett certifikat på en amerikansk aktie som läggs 19:00 prövas alltså
först 15:30 nästa handelsdag. Filen håller en rad per order-id."""
import json
from datetime import datetime, timedelta

from . import config as C, hours, instruments as I, ledger as L

FILE = C.BotPath("conds.json")
BOOL = {"--vwap": "vwap", "--håller": "holds", "--haller": "holds"}
VALUE = {"--efter": "after", "--över": "over", "--over": "over", "--under": "under", "--dagar": "days"}
MAX_DAYS = 5
USAGE = "Villkor: --vwap, --håller, --efter HH:MM, --över KURS, --under KURS, och --dagar N för hur länge ordern gäller"


def load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(conds):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(conds, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def take(args):
    """Plockar villkorsflaggorna ur kommandoraden. Ger (resten, villkor eller None). ValueError när något inte går att läsa."""
    rest, c, i = [], {}, 0
    while i < len(args):
        a = args[i].lower() if args[i].startswith("--") else args[i]
        if a in BOOL:
            c[BOOL[a]] = True
        elif a in VALUE:
            if i + 1 >= len(args):
                raise ValueError(f"{a} saknar värde. {USAGE}")
            key, raw = VALUE[a], args[i + 1]
            i += 1
            try:
                if key == "after":
                    c[key] = datetime.strptime(raw.replace(".", ":"), "%H:%M").strftime("%H:%M")
                elif key == "days":
                    c[key] = int(raw)
                    if not 0 <= c[key] <= MAX_DAYS:
                        raise ValueError
                else:
                    c[key] = float(raw.replace(",", "."))
                    if c[key] <= 0:
                        raise ValueError
            except ValueError:
                raise ValueError(f"förstår inte {a} {raw}. {USAGE}") from None
        else:
            rest.append(args[i])
        i += 1
    if c and not any(k in c for k in ("vwap", "holds", "after", "over", "under")):
        raise ValueError(f"--dagar ensamt är inget villkor. {USAGE}")
    return rest, c or None


MARK = "villkorat"                    # står i orderns note från att den skapas: utan villkorsrad väntar den, fylls inte
HELD = "väntar på villkor"
ORPHAN_DAYS = 7                       # en märkt order utan villkorsrad makuleras efter så många dagar


def expiry(market, days, now=None) -> str:
    """Sista dagen ordern gäller: första handelsdagen ordern kan fyllas (idag om börsen inte stängt än) plus
    `days` handelsdagar på underliggandes börs."""
    now = now or datetime.now(C.TZ)
    m = C.MARKETS[market]
    local = now.astimezone(m["tz"])
    d = local.date()
    if hours.is_trading_day(market, d) and local.time() >= m["close"]:
        d += timedelta(days=1)                      # lagd efter stängning: dagen räknas inte
    while not hours.is_trading_day(market, d):
        d += timedelta(days=1)                      # lagd en helg: första dagen är nästa handelsdag
    left = days
    while left > 0:
        d += timedelta(days=1)
        left -= hours.is_trading_day(market, d)
    return d.isoformat()


def add(order, und, direction, cond, now=None):
    c = {k: v for k, v in cond.items() if k != "days"}
    c.update(und=und, dir=direction, ticker=order["ticker"],
             expires=expiry(C.market_of(und), cond.get("days", 1), now))
    conds = load()
    conds[order["id"]] = c
    save(conds)
    return c


def describe(c) -> str:
    und, up = c["und"].removesuffix(".ST"), c.get("dir", 1) > 0
    parts = []
    if c.get("vwap"):
        parts.append(f"{'över' if up else 'under'} VWAP")
    if c.get("holds"):
        parts.append(f"{'över' if up else 'under'} gårdagens stängning")
    if c.get("over") is not None:
        parts.append(f"över {c['over']:g}")
    if c.get("under") is not None:
        parts.append(f"under {c['under']:g}")
    text = f"om {und} " + " och ".join(parts) if parts else f"{und}"
    if c.get("after"):
        text += f", tidigast {c['after']}"
    return f"{text} · gäller t.o.m. {c['expires']}"


def met(c, st, now) -> bool:
    """Är villkoren uppfyllda nu? `st`: underliggandes läge idag {"last", "chg", "vs_vwap"} (data.day_stats)."""
    if not st:
        return False
    d = c.get("dir", 1)
    if c.get("after") and now.astimezone(C.TZ).strftime("%H:%M") < c["after"]:
        return False
    if c.get("vwap") and not d * st["vs_vwap"] > 0:
        return False
    if c.get("holds") and not d * st["chg"] > 0:
        return False
    if c.get("over") is not None and st["last"] < c["over"]:
        return False
    if c.get("under") is not None and st["last"] > c["under"]:
        return False
    return True


def sweep(stats, live, now=None):
    """Körs av ticken före fyllningen, för den bot som gäller. Ger (order-id som ska vänta, loggrader).
    Order vars sista dag har passerat makuleras, och rader för order som inte längre väntar städas bort."""
    conds = load()
    now = now or datetime.now(C.TZ)
    waiting = {o["id"]: o for o in L.orders() if o["status"] == "väntar"}
    marked = {oid: o for oid, o in waiting.items() if o.get("note") in (MARK, HELD)}
    if not conds and not marked:
        return set(), []
    reg = I.load()
    hold, lines, expired = set(), [], []
    # en order som märkts som villkorad men saknar villkorsrad (filen tom, trasig eller aldrig skriven) får aldrig
    # fyllas utan villkor: den väntar, och makuleras när den legat för länge
    old = (now - timedelta(days=ORPHAN_DAYS)).astimezone(C.TZ).strftime("%Y-%m-%d %H:%M")
    for oid, o in marked.items():
        if oid in conds:
            continue
        if o["created"] < old:
            expired.append(oid)
            lines.append(f"VILLKOR saknas för {o['ticker']} ({oid}): makulerad")
        else:
            hold.add(oid)
            lines.append(f"VILLKOR saknas för {o['ticker']} ({oid}): ordern väntar och fylls inte")
    for oid, c in list(conds.items()):
        o = waiting.get(oid)
        if o is None:
            del conds[oid]
            continue
        if now.astimezone(C.TZ).strftime("%Y-%m-%d") > c["expires"]:
            expired.append(oid)
            lines.append(f"VILLKOR förföll {o['ticker']} ({oid}): {describe(c)}")
            del conds[oid]
            continue
        spec = reg.get(o["ticker"])
        can_fill = I.tradable(spec, hours.is_open) if spec else hours.is_open(C.market_of(o["ticker"]))
        if can_fill and c["und"] in live and met(c, stats.get(c["und"]), now):
            lines.append(f"VILLKOR uppfyllt {o['ticker']} ({oid}): {describe(c)}")
        else:
            hold.add(oid)
    if expired:
        L.cancel_orders(expired, "villkoret slog inte in i tid")
    if conds != load():
        save(conds)
    return hold, lines

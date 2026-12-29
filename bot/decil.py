"""Forskningsmomentum: köpbenet i Jegadeesh och Titman (1993) på Stockholmsbörsens större bolag.

Regeln är låst och har ingen AI i sig:
  - Universum: aktier på Stockholmsbörsen med börsvärde över MIN_CAP (gränsen för Mid Cap, ca 150 miljoner euro),
    ett aktieslag per bolag (det mest omsatta) och minst MIN_TURN kronor i daglig omsättning (median över ett år).
    Källan är Yahoos screener, som inte skiljer huvudlistan från First North: stora bolag på First North följer
    därför med. Det är en känd avvikelse från "Large och Mid Cap", eftersom Nasdaqs egen lista inte går att hämta.
  - Rankning: avkastningen de senaste 252 handelsdagarna utom de senaste 21 (12-1 månader), på kurser justerade för
    utdelning och split, räknat på senaste hela handelsdag. En aktie med en dagsrörelse över +100 % eller under
    −60 % i fönstret räknas som datafel och rankas inte.
  - Urval: de TOP bästa, lika stora poster. Det som ligger kvar på listan rörs inte vid månadsskiftet (ingen
    trimning till exakt lika vikt: på ett litet konto äter minimicourtaget upp den).
  - Trendfilter: ligger OMXS30 under sitt 200-dagarssnitt vid månadsskiftet säljs allt och inget köps den månaden.
  - Ombalansering: vid månadens första tick då Stockholm är öppet. Försäljningar först, köp när de är klara.
  - Start: ingenting händer förrän Erik har kopplat Momos konto (`trade.py --bot momo connected`). Skuggan börjar
    samma dag, så att de två går att jämföra.

Två botar kör regeln (`engine` i bot/bots.py). Skuggan följer listan exakt, på papper, i ticken. Momo handlar på ett
riktigt konto: hennes LLM-runda får stryka en aktie ur månadens lista (veto), och platsen går då till nästa aktie i
rankningen, aldrig till något utanför den. Ett veto gäller månaden ut och går inte att ta tillbaka. Skillnaden
mellan Momo och Skuggan är vad LLM-lagret tillför, och varje veto mäts mot aktien som ersatte den (`review`).

Rankningen är gemensam (data/decil.json), vetona är botens egna (vetoes.json i botens mapp).
"""
import json
import math
import re
from datetime import datetime, timedelta

from . import bots as B, config as C, ledger as L, rulebots as RB

RANK = C.DATA / "decil.json"
VETO = C.BotPath("vetoes.json")
TOP, KEEP = 10, 30                     # tio innehav, och så många rankade sparas som reserver för veton
LOOKBACK, SKIP, SMA = 252, 21, 200     # handelsdagar
MIN_CAP = 1.7e9                        # kr: ungefär gränsen för Mid Cap
MIN_TURN = 1e6                         # kr per dag, median över ett år (samma golv som i bakåträkningen)
MIN_ELIGIBLE = 60                      # färre rankade än så: Yahoo har inte svarat ordentligt, ticken försöker igen
WEIGHT = 0.098                         # per post: tio poster och 2 % över till avgifter
INDEX = C.MARKETS["SE"]["benchmark"]
BAD_UP, BAD_DOWN = 1.0, -0.6           # dagsrörelser utanför det här är nästan alltid fel i Yahoos historik
SKIP_CLASS = re.compile(r"-(PREF|D|R|SDB-PREF)\.ST$|PREF")


def month(now=None) -> str:
    return (now or datetime.now(C.TZ)).strftime("%Y-%m")


def load() -> dict:
    try:
        return json.loads(RANK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def current(now=None) -> dict:
    """Månadens rankning, eller tomt om den inte är räknad än."""
    rk = load()
    return rk if rk.get("month") == month(now) else {}


# --- universum och historik (nätverk) ---------------------------------------------------------------------------

def screen() -> list[dict]:
    """Alla aktier i Stockholm över MIN_CAP hos Yahoo: ticker, namn och ungefärlig dagsomsättning i kronor."""
    import yfinance as yf
    from yfinance import EquityQuery as Q
    q = Q("and", [Q("eq", ["exchange", "STO"]), Q("gt", ["intradaymarketcap", MIN_CAP])])
    rows, off = [], 0
    while True:
        r = yf.screen(q, sortField="intradaymarketcap", sortAsc=False, size=250, offset=off)
        qs = r.get("quotes", [])
        rows += [{"ticker": x["symbol"], "name": x.get("shortName") or x.get("longName") or x["symbol"],
                  "turn": (x.get("averageDailyVolume3Month") or 0) * (x.get("regularMarketPrice") or 0)} for x in qs]
        off += len(qs)
        if not qs or off >= r.get("total", 0):
            return rows


def one_class(rows: list[dict]) -> list[dict]:
    """Ett aktieslag per bolag: det mest omsatta av A, B och C. Preferensaktier och D-aktier är inte stamaktier."""
    best = {}
    for x in rows:
        if SKIP_CLASS.search(x["ticker"]):
            continue
        base = re.sub(r"-[ABC]\.ST$", "", x["ticker"]).removesuffix(".ST")
        if base not in best or x["turn"] > best[base]["turn"]:
            best[base] = x
    return sorted(best.values(), key=lambda x: x["ticker"])


def history(tickers: list[str], today=None) -> dict[str, dict]:
    """Dagliga stängningskurser (justerade) och volym drygt ett år bakåt, bara hela handelsdagar före idag."""
    import yfinance as yf
    today = today or datetime.now(C.TZ).strftime("%Y-%m-%d")
    df = yf.download(tickers, period="14mo", interval="1d", auto_adjust=True, progress=False, threads=True)
    df = df[df.index.strftime("%Y-%m-%d") < today]
    out = {}
    for t in tickers:
        if t in df["Close"]:
            both = df["Close"][t].to_frame("c").join(df["Volume"][t].rename("v")).dropna(subset=["c"])
            out[t] = {"c": [float(x) for x in both["c"]], "v": [float(x) if x == x else 0.0 for x in both["v"]],
                      "last": both.index[-1].strftime("%Y-%m-%d") if len(both) else None}
    return out


# --- rankningen (ren räkning, testas utan nätverk) --------------------------------------------------------------

def momentum(c: list[float]) -> float | None:
    """12-1 månaders avkastning, eller None när historiken är för kort eller ser trasig ut."""
    if len(c) <= LOOKBACK:
        return None
    win = c[-1 - LOOKBACK:]
    if any(not (BAD_DOWN <= b / a - 1 <= BAD_UP) for a, b in zip(win, win[1:]) if a > 0):
        return None
    m = c[-1 - SKIP] / c[-1 - LOOKBACK] - 1
    return m if math.isfinite(m) else None


def turnover(h: dict) -> float:
    """Median av kurs gånger volym över det senaste året."""
    xs = sorted(c * v for c, v in zip(h["c"][-LOOKBACK:], h["v"][-LOOKBACK:]))
    return xs[len(xs) // 2] if xs else 0.0


def rank(hist: dict[str, dict], names: dict[str, str], now=None) -> dict:
    """Månadens rankning ur historiken. Kastar RuntimeError när underlaget inte duger: då sparas inget."""
    idx = hist.get(INDEX, {}).get("c", [])
    if len(idx) < SMA:
        raise RuntimeError(f"ingen historik för {C.MARKETS['SE']['bench_name']}")
    sma = sum(idx[-SMA:]) / SMA
    rows = []
    for t, name in names.items():
        h = hist.get(t)
        if not h:
            continue
        m, turn = momentum(h["c"]), turnover(h)
        if m is not None and turn >= MIN_TURN:
            rows.append({"ticker": t, "name": name, "mom": round(m, 4), "close": round(h["c"][-1], 4), "turn": round(turn)})
    if len(rows) < MIN_ELIGIBLE:
        raise RuntimeError(f"bara {len(rows)} aktier gick att ranka av {len(names)}")
    rows.sort(key=lambda r: (-r["mom"], r["ticker"]))
    now = now or datetime.now(C.TZ)
    return {"month": month(now), "computed": now.strftime("%Y-%m-%d %H:%M"), "asof": hist[INDEX].get("last"),
            "trend": idx[-1] >= sma, "index": round(idx[-1], 2), "sma": round(sma, 2),
            "universe": len(names), "eligible": len(rows), "ranking": rows[:KEEP]}


def refresh(now=None, force=False) -> dict:
    """Månadens rankning: den sparade om den är räknad, annars räknas den nu (två anrop till Yahoo)."""
    rk = current(now)
    if rk and not force:
        return rk
    uni = one_class(screen())
    names = {x["ticker"]: x["name"] for x in uni}
    rk = rank(history(sorted(names) + [INDEX]), names, now)
    RANK.write_text(json.dumps(rk, ensure_ascii=False, indent=1), encoding="utf-8")
    return rk


def started(bot=None) -> bool:
    """Har boten börjat? Ett riktigt konto börjar när Erik har slagit på mäklarens koppling (`trade.py connected`),
    och en skugga börjar samtidigt som boten den skuggar, så att de två går att jämföra från samma dag."""
    bot = bot or B.current()
    ref = B.BOTS[bot].get("shadow_of", bot)
    if not B.live(ref):
        return True
    with B.use(ref):
        return B.renewal() is not None


def wanted() -> set:
    """Aktierna på månadens lista. Ticken hämtar kurser för dem, så att köpen räknas på dagens kurs."""
    return {r["ticker"] for r in current().get("ranking", [])}


NEWS_STAMP = C.DATA / "decil_news.json"
NEWS_EVERY_MIN, NEWS_EXTRA, NEWS_PER, NEWS_DAYS = 55, 5, 4, 3


def news_tickers() -> dict:
    """Aktierna som LLM-lagret behöver läsa om: månadens tio, några reserver och det motorns botar äger. ticker -> namn."""
    rk = current()
    out = {r["ticker"]: r["name"] for r in rk.get("ranking", [])[:TOP + NEWS_EXTRA]}
    names = {r["ticker"]: r["name"] for r in rk.get("ranking", [])}
    for b in B.ENGINE_BOTS:
        try:
            with B.use(b):
                out.update({t: names.get(t, t) for t in L.state()[1]} | {v: names.get(v, v) for v in vetoed()})
        except Exception:
            continue
    return out


def news(nordic=(), force=False) -> int:
    """Rubriker för listans aktier, högst en gång i timmen: bolagets pressmeddelanden på MFN och Yahoos rubriker,
    sparade som nyheter på aktiens ticker (`q.py news TICKER`, `q.py read ID`). Nyheter hämtas annars bara för
    bevakningslistan. Ger antalet nya."""
    from . import data as D, discover, health, store
    try:
        last = json.loads(NEWS_STAMP.read_text(encoding="utf-8")).get("ts", "")
    except (OSError, ValueError):
        last = ""
    now = datetime.now(C.TZ)
    if not force and last and (now - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ)).total_seconds() < NEWS_EVERY_MIN * 60:
        return 0
    tks = {t: n for t, n in news_tickers().items() if t not in C.WATCHLIST}       # bevakade aktier får redan sina nyheter
    items, failed = [], 0
    for tk, name in tks.items():
        words = discover.words_for(name, tk)
        found = [n for n in nordic if n.get("link") and n.get("source") != "Yahoo"
                 and (D._has_word(words, n["title"].lower()) or D.mfn_slug(n["link"]) in words)]
        for fetch in (lambda: D.fetch_company_releases(words, NEWS_DAYS), lambda: D.fetch_ticker_news(tk, NEWS_DAYS)):
            try:
                known = {n["link"] for n in found}
                found += [n for n in fetch() if n["link"] not in known]
            except Exception:
                failed += 1
        items += [{**n, "ticker": tk} for n in found[:NEWS_PER]]
    seen = store.seen_news(n["link"] for n in items)
    new = [n for n in items if n["link"] not in seen]
    store.put_news(now.strftime("%Y-%m-%d %H:%M"), new)
    NEWS_STAMP.write_text(json.dumps({"ts": now.strftime("%Y-%m-%d %H:%M"), "tickers": len(tks), "new": len(new)}), encoding="utf-8")
    health.report("momentumlistans nyheter", len(items), failed, 2 * len(tks))
    return len(new)


# --- veton (bara för en bot med LLM-runda) -----------------------------------------------------------------------

def vetoes() -> list[dict]:
    try:
        return json.loads(VETO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def vetoed(now=None) -> dict:
    """Månadens veton för den bot som gäller: ticker -> skäl."""
    return {v["ticker"]: v["reason"] for v in vetoes() if v["month"] == month(now)}


def targets(rk: dict, out=()) -> list[dict]:
    """De TOP bästa på listan som inte är strukna. Tomt när trendfiltret slagit till."""
    if not rk or not rk.get("trend"):
        return []
    return [r for r in rk["ranking"] if r["ticker"] not in out][:TOP]


def resolve(ticker: str, rk: dict) -> str:
    """BOL eller BOL.ST -> tickern som den står på listan."""
    t = ticker.upper()
    on = {r["ticker"] for r in rk.get("ranking", [])}
    return t if t in on or t + ".ST" not in on else t + ".ST"


def veto(ticker: str, reason: str, prices: dict, now=None, own=True) -> dict:
    """Stryker en aktie ur månadens tio. Loggas med skäl, tid, kurs och ersättare innan utfallet är känt."""
    rk = current(now)
    if not rk:
        raise ValueError("månadens lista är inte räknad än")
    if not rk.get("trend"):
        raise ValueError("trendfiltret har slagit till: inget ägs och inget köps den här månaden, så det finns inget att stryka")
    reason = " ".join(reason.split())
    if len(reason) < 15:
        raise ValueError("skriv skälet (minst 15 tecken): vad du har läst och varför det talar emot aktien")
    tk = resolve(ticker, rk)
    out = vetoed(now)
    if tk in out:
        raise ValueError(f"{tk} är redan struken den här månaden")
    before = targets(rk, out)
    if tk not in {r["ticker"] for r in before}:
        raise ValueError(f"{tk} står inte bland månadens tio. Bara de går att stryka")
    after = targets(rk, set(out) | {tk})
    repl = next((r for r in after if r not in before), None)
    row = next(r for r in before if r["ticker"] == tk)
    _, pos = L.state()
    v = {"month": rk["month"], "ticker": tk, "ts": (now or datetime.now(C.TZ)).strftime("%Y-%m-%d %H:%M"),
         "reason": reason[:400], "own": bool(own), "rank": rk["ranking"].index(row) + 1, "held": tk in pos,
         "price": prices.get(tk) or row["close"],
         "replaced_by": repl["ticker"] if repl else None,
         "repl_price": (prices.get(repl["ticker"]) or repl["close"]) if repl else None}
    VETO.parent.mkdir(parents=True, exist_ok=True)
    VETO.write_text(json.dumps(vetoes() + [v], ensure_ascii=False, indent=1), encoding="utf-8")
    return v


# --- ombalanseringen ---------------------------------------------------------------------------------------------

def step(prices: dict, fx: dict, open_mkts, now=None) -> list[str]:
    """Lägger de order som saknas för att den bot som gäller ska äga månadens lista. Gör inget två gånger: det som
    redan väntar lämnas, och köp väntar tills försäljningarna är klara. På ett riktigt konto är varje order ett
    förslag som Erik godkänner."""
    if "SE" not in open_mkts or not started():
        return []
    rk = refresh(now)
    out_now = vetoed(now) if B.BOTS[B.current()]["kind"] != "regel" else {}
    want = targets(rk, out_now)
    names = {r["ticker"] for r in want}
    cash, pos, waiting, pending_cost = RB._book(prices, fx)
    lines = []
    stale = [o for o in waiting if o["side"] == "KÖP" and o["ticker"] not in names]
    if stale:                                       # ett köp som väntar på en aktie som strukits eller fallit ur listan
        L.cancel_orders({o["id"] for o in stale}, "inte längre på månadens lista")
        lines += [f"makulerar köpet av {o['ticker']}" for o in stale]
        cash, pos, waiting, pending_cost = RB._book(prices, fx)
    pending = {(o["ticker"], o["side"]) for o in waiting}
    for tk, p in pos.items():
        if tk in names or (tk, "SÄLJ") in pending:
            continue
        if not B.live() and tk not in prices:
            continue                                # papper: ticken fyller på dagens kurs, så den måste finnas
        why = (f"Veto: {out_now[tk]}" if tk in out_now else
               f"Trendfilter: {C.MARKETS['SE']['bench_name']} under sitt 200-dagarssnitt, allt säljs" if not rk["trend"] else
               f"Momentum: utanför månadens {TOP} i {rk['month']}")
        L.add_order(tk, "SÄLJ", p["qty"], why[:300])
        RB.journal(f"SÄLJ {p['qty']} {tk}: {why[:200]}")
        pending.add((tk, "SÄLJ"))
        lines.append(f"säljer {tk}")
    if any(side == "SÄLJ" for _, side in pending):
        return lines                                # köpen läggs när försäljningarna är bokförda och kassan finns
    eq = cash + L.value(pos, prices, fx)
    slots = [r for r in want if r["ticker"] not in pos and (r["ticker"], "KÖP") not in pending]
    for n, r in enumerate(slots):
        tk, px = r["ticker"], prices.get(r["ticker"])
        if px is None:
            continue
        amount = min(eq * WEIGHT, (cash - pending_cost) / (len(slots) - n))
        qty = RB.qty_for(tk, amount, px, fx)
        if qty <= 0:
            continue                                # en hel aktie kostar mer än posten: platsen står i kassa
        place = rk["ranking"].index(r) + 1
        L.add_order(tk, "KÖP", qty, f"[momentum] 12-1 mån {r['mom']:+.0%}, plats {place} på listan {rk['month']}")
        pending_cost += qty * px * 1.01
        RB.journal(f"KÖP {qty} {tk} (~{px:.2f}): 12-1 mån {r['mom']:+.0%}, plats {place} på listan.")
        lines.append(f"köper {qty} {tk}")
    return lines


def status(prices: dict, fx: dict, now=None) -> list[str]:
    """Månadens lista som den bot som gäller ser den: vad som ägs, väntar, är struket och står i reserv."""
    rk = current(now)
    if not rk:
        return ["Månadens lista är inte räknad än. Den räknas vid månadens första tick då Stockholm är öppet."]
    out_now = vetoed(now) if B.BOTS[B.current()]["kind"] != "regel" else {}
    want = {r["ticker"] for r in targets(rk, out_now)}
    cash, pos, waiting, _ = RB._book(prices, fx)
    wait = {(o["ticker"], o["side"]): o for o in waiting}
    eq = cash + L.value(pos, prices, fx)
    head = (f"Listan {rk['month']} (räknad {rk['computed']} på kurser till och med {rk.get('asof') or '?'}): "
            f"{rk['eligible']} rankade av {rk['universe']} bolag. {C.MARKETS['SE']['bench_name']} {rk['index']:.0f} mot "
            f"200-dagarssnittet {rk['sma']:.0f}: " + ("trendfiltret är av, listan gäller." if rk["trend"]
                                                    else "TRENDFILTRET HAR SLAGIT TILL, allt säljs och inget köps."))
    lines = [head]
    for i, r in enumerate(rk["ranking"], 1):
        tk = r["ticker"]
        px = prices.get(tk)
        if tk in out_now:
            st = f"STRUKEN: {out_now[tk][:70]}"
        elif (tk, "SÄLJ") in wait:
            st = f"säljs, order {wait[(tk, 'SÄLJ')]['id']} väntar"
        elif tk in pos:
            st = f"äger {pos[tk]['qty']} st"
        elif (tk, "KÖP") in wait:
            st = f"köp av {wait[(tk, 'KÖP')]['qty']} st, order {wait[(tk, 'KÖP')]['id']} väntar"
        elif tk in want:
            st = ("ska köpas, men kursen saknas (kör tick.py --force)" if not px else
                  "ska köpas" if RB.qty_for(tk, eq * WEIGHT, px, fx) > 0 else "ska köpas, men en aktie kostar mer än posten")
        elif not rk["trend"]:
            st = "–"
        else:
            st = "reserv"
        lines.append(f"  {i:2}. {tk.removesuffix('.ST'):12} {r['name'][:26]:26} {r['mom']:+7.0%}  {st}")
        if i >= TOP + len(out_now) + NEWS_EXTRA and not any(r2["ticker"] in pos for r2 in rk["ranking"][i:]):
            break
    off = [t for t in pos if t not in {r["ticker"] for r in rk["ranking"]}]
    if off:
        lines.append("  Äger utanför listan (säljs vid nästa plan): " + ", ".join(t.removesuffix(".ST") for t in off))
    return lines


# --- uppföljning: varje veto mot aktien som ersatte den ----------------------------------------------------------

def month_end(m: str) -> str:
    y, mo = int(m[:4]), int(m[5:])
    first_next = datetime(y + (mo == 12), mo % 12 + 1, 1)
    return (first_next - timedelta(days=1)).strftime("%Y-%m-%d")


def series(tickers: list[str], start: str) -> dict[str, list]:
    """Dagliga stängningskurser från `start`: ticker -> [(datum, kurs)]. Ett anrop till Yahoo."""
    import yfinance as yf
    df = yf.download(tickers, start=start, interval="1d", auto_adjust=False, progress=False, threads=True)["Close"]
    return {t: [(d.strftime("%Y-%m-%d"), float(x)) for d, x in df[t].dropna().items()] for t in tickers if t in df}


def review(closes: dict[str, list] | None = None) -> dict:
    """Varje veto mot ersättaren, från vetots kurs till månadens slut (då vetot slutar gälla) eller senaste kurs.
    `gain` är ersättarens avkastning minus den struknas: över noll var vetot rätt."""
    vs = vetoes()
    if not vs:
        return {"rows": [], "n": 0}
    if closes is None:
        tks = sorted({v["ticker"] for v in vs} | {v["replaced_by"] for v in vs if v["replaced_by"]})
        closes = series(tks, min(v["ts"] for v in vs)[:10])

    def end(tk, v):
        pts = [x for d, x in closes.get(tk, []) if v["ts"][:10] <= d <= month_end(v["month"])]
        return pts[-1] if pts else None

    rows = []
    for v in vs:
        a, b = end(v["ticker"], v), end(v["replaced_by"], v) if v["replaced_by"] else None
        ra = a / v["price"] - 1 if a and v["price"] else None
        rb = b / v["repl_price"] - 1 if b and v["repl_price"] else (0.0 if not v["replaced_by"] else None)
        rows.append({**v, "ret": ra, "repl_ret": rb, "gain": rb - ra if ra is not None and rb is not None else None,
                     "open": month_end(v["month"]) >= datetime.now(C.TZ).strftime("%Y-%m-%d")})
    done = [r["gain"] for r in rows if r["gain"] is not None and r.get("own", True)]   # praktiska hinder är inget omdöme
    return {"rows": rows, "n": len(rows), "measured": len(done), "right": sum(g > 0 for g in done),
            "avg_gain": sum(done) / len(done) if done else None}

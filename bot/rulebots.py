"""Regelbotarna, som ticken kör utan AI (bot/bots.py). Ordrarna fylls vid nästa tick, precis som allas.

Trendy (momentum, hette Momo till 2026-12-29): en gång i månaden rangordnas bevakningslistans aktier på avkastningen de senaste tolv månaderna
utom den sista (12-1, Jegadeesh & Titman). De fem bästa med positiv avkastning och kurs över sitt 200-dagarssnitt
köps med ca 19 % var. En börs vars index ligger under sitt 200-dagarssnitt får inga köp alls den månaden (trendfilter).
Aktier som faller ur topp fem säljs vid månadsskiftet. Stoppet är 15 % från inköp. En aktie som har sålts köps inte
tillbaka samma månad (det som ägs vid månadsskiftet räknas som köpt). Saknas historik för ett index eller för mer än
30 % av listan sparas inga mål, och nästa tick försöker igen.

Skuggan kör forskningsmomentum (bot/decil.py): samma regel som Momo på det riktiga kontot, utan veton.

Indy (index): köper XACT OMXS30 och SPYM för 49 % var av startkapitalet och behåller dem. SPYM (SPDR Portfolio
S&P 500, ca 80 USD per andel, så att 4 900 kr räcker till hela andelar) står för en S&P 500-fond: svenska småsparare
köper en UCITS-fond i stället, men kursen följer samma index. Golvet efter courtage och växling.

Tillståndet ligger i botens rules.json (data/bots/<id>/rules.json).
"""
import json
import math
from datetime import datetime

from . import bots as B, config as C, ledger as L, rotate

STATE = C.BotPath("rules.json")
INDEX_FUNDS = {"XACT-OMXS30.ST": 0.49, "SPYM": 0.49}
EXTRA = tuple(INDEX_FUNDS)              # tickern hämtar kurser på dem fast de inte bevakas
MOM_TOP, MOM_WEIGHT = 5, 0.19
MOM_LOOKBACK, MOM_SKIP, MOM_SMA = 252, 21, 200     # handelsdagar
MOM_MIN_COVER = 0.7                     # så stor del av listan måste ha ett års historik, annars försöker ticken igen


def load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(st: dict):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def journal(text: str):
    rotate.journal()
    p = C.bot_dir() / "journal.md"
    with p.open("a", encoding="utf-8") as f:
        f.write(f"\n**{datetime.now(C.TZ):%Y-%m-%d %H:%M}** {text}\n")


def run(bot: str, prices: dict, fx: dict, open_mkts: list) -> list[str]:
    """En tick för en regelbot. prices: bara dagens kurser (live). Gör inget när båda börserna är stängda."""
    if not open_mkts:
        return []
    if B.engine(bot) == "decil":                 # forskningsmomentum (bot/decil.py), importeras här: decil använder den här modulen
        from . import decil
        return decil.step(prices, fx, open_mkts)
    return {"momentum": momentum, "index": index}[bot](prices, fx, open_mkts)


def _rate(tk, fx):
    return L.fx_rate(C.MARKETS[C.market_of(tk)]["currency"], fx)


def qty_for(tk, sek, px, fx) -> int:
    """Antal aktier för ett belopp i kronor, med plats för slippage, courtage och växling."""
    rate = _rate(tk, fx)
    unit = px * (1 + C.SLIPPAGE) * rate
    qty = int(sek // unit)
    while qty > 0 and qty * unit + sum(L.costs(C.market_of(tk), px * qty, rate)) > sek:
        qty -= 1
    return qty


def _book(prices, fx):
    cash, pos = L.state()
    waiting = [o for o in L.orders() if o["status"] == "väntar"]
    pending_cost = sum(int(o["qty"] or 0) * prices.get(o["ticker"], 0) * _rate(o["ticker"], fx) * 1.01
                       for o in waiting if o["side"] == "KÖP")
    return cash, pos, waiting, pending_cost


# --- Indy -----------------------------------------------------------------------------------------------------

def index(prices, fx, open_mkts):
    cash, pos, waiting, pending_cost = _book(prices, fx)
    busy = set(pos) | {o["ticker"] for o in waiting}
    out = []
    for tk, share in INDEX_FUNDS.items():
        if tk in busy or C.market_of(tk) not in open_mkts or tk not in prices:
            continue
        qty = qty_for(tk, min(C.START_CASH * share, cash - pending_cost), prices[tk], fx)
        if qty <= 0:
            continue
        what = "OMXS30" if C.market_of(tk) == "SE" else "S&P 500 (SPYM som kurs för en indexfond)"
        L.add_order(tk, "KÖP", qty, f"[övrigt] Indexbot: köp och behåll {what}, {share:.0%} av startkapitalet")
        pending_cost += qty * prices[tk] * _rate(tk, fx) * 1.01
        journal(f"KÖP {qty} {tk} (~{prices[tk]:.2f}): köp och behåll {what}.")
        out.append(f"köper {qty} {tk}")
    return out


# --- Trendy -----------------------------------------------------------------------------------------------------

def daily_closes(tickers: list[str]) -> dict[str, list[float]]:
    """Dagliga stängningskurser drygt ett år bakåt, en lista per ticker (äldst först). Ett anrop till Yahoo."""
    import yfinance as yf
    df = yf.download(tickers, period="14mo", interval="1d", auto_adjust=True, progress=False, threads=True)["Close"]
    return {t: [float(x) for x in df[t].dropna()] for t in tickers if t in df}


def _above_sma(c):
    return len(c) >= MOM_SMA and c[-1] >= sum(c[-MOM_SMA:]) / MOM_SMA


def complete(closes: dict[str, list[float]], universe) -> str:
    """Tomt om historiken duger. Annars varför inte: då sparas inga mål, och nästa tick hämtar igen. Ett index som
    saknas i svaret får aldrig tolkas som en börs under sitt 200-dagarssnitt (det skulle sälja allt i en månad)."""
    missing = [C.MARKETS[m]["bench_name"] for m in C.MARKETS if len(closes.get(C.MARKETS[m]["benchmark"], [])) < MOM_SMA]
    if missing:
        return "ingen historik för " + ", ".join(missing)
    have = sum(len(closes.get(t, [])) > MOM_LOOKBACK for t in universe)
    if have < MOM_MIN_COVER * len(universe):
        return f"historik för bara {have} av {len(universe)} aktier"
    return ""


def rank(closes: dict[str, list[float]], universe) -> tuple[list[dict], dict]:
    """Månadens topp fem: 12-1 månaders avkastning, positiv, över 200-dagarssnittet, och bara på börser vars index
    ligger över sitt eget 200-dagarssnitt."""
    trend = {m: _above_sma(closes.get(C.MARKETS[m]["benchmark"], [])) for m in C.MARKETS}
    rows = []
    for tk in universe:
        c = closes.get(tk, [])
        if len(c) <= MOM_LOOKBACK or not trend[C.market_of(tk)] or not _above_sma(c):
            continue
        mom = c[-1 - MOM_SKIP] / c[-1 - MOM_LOOKBACK] - 1
        if mom > 0 and math.isfinite(mom):
            rows.append({"ticker": tk, "mom": round(mom, 4)})
    rows.sort(key=lambda r: -r["mom"])
    return rows[:MOM_TOP], trend


def momentum(prices, fx, open_mkts):
    st = load()
    month = datetime.now(C.TZ).strftime("%Y-%m")
    out = []
    if st.get("month") != month:
        universe = sorted(C.WATCHLIST)
        closes = daily_closes(universe + [C.MARKETS[m]["benchmark"] for m in C.MARKETS])
        why = complete(closes, universe)
        if why:
            raise RuntimeError(f"{B.name()} väntar med ombalanseringen: {why}")
        top, trend = rank(closes, universe)
        _, held = L.state()
        # det som redan ägs räknas som köpt den här månaden: stoppas det köps det inte tillbaka förrän nästa månad
        st = {"month": month, "computed": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), "targets": top,
              "trend": trend, "bought": sorted(held)}
        save(st)
        off = [C.MARKETS[m]["bench_name"] for m, ok in trend.items() if not ok]
        journal(f"Ombalansering {month}: " + (", ".join(f"{r['ticker']} {r['mom']:+.0%}" for r in top) or "inga aktier klarar villkoren")
                + (f". Under 200-dagarssnittet, inga köp: {', '.join(off)}." if off else "."))
        out.append("ny månad: " + (", ".join(r["ticker"] for r in top) or "inga mål"))
    targets = {r["ticker"]: r["mom"] for r in st.get("targets", [])}
    cash, pos, waiting, pending_cost = _book(prices, fx)
    pending = {(o["ticker"], o["side"]) for o in waiting}
    for tk, p in pos.items():
        if tk not in targets and (tk, "SÄLJ") not in pending and C.market_of(tk) in open_mkts and tk in prices:
            L.add_order(tk, "SÄLJ", p["qty"], f"Momentum: utanför topp {MOM_TOP} i {month}")
            journal(f"SÄLJ {p['qty']} {tk}: utanför månadens topp {MOM_TOP}.")
            out.append(f"säljer {tk}")
    eq = cash + L.value(pos, prices, fx)
    changed = False
    for i, (tk, mom) in enumerate(targets.items(), 1):
        if tk in pos or (tk, "KÖP") in pending or tk in st.get("bought", []):
            continue
        if C.market_of(tk) not in open_mkts or tk not in prices:
            continue
        free = cash - pending_cost
        want = eq * MOM_WEIGHT
        if free < want * 0.5:                    # väntar på att säljorder fylls
            continue
        qty = qty_for(tk, min(want, free), prices[tk], fx)
        if qty <= 0:
            continue
        L.add_order(tk, "KÖP", qty, f"[momentum] 12-1 mån {mom:+.0%}, över 200-dagarssnittet, plats {i} av {len(targets)} i {month}")
        pending_cost += qty * prices[tk] * _rate(tk, fx) * 1.01
        st.setdefault("bought", []).append(tk)
        changed = True
        journal(f"KÖP {qty} {tk} (~{prices[tk]:.2f}): 12-1 mån {mom:+.0%}, plats {i} av {len(targets)}.")
        out.append(f"köper {qty} {tk}")
    if changed:
        save(st)
    return out

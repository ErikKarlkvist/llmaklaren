"""Utvärderar mina egna beslut: varje position mot vad index gjorde under samma tid, per verktyg och per skäl,
varje beslut att avstå (`trade.py skip`) mot vad som hände sedan, och varje försäljning mot vad underliggande gjorde
efteråt (sålde jag för tidigt?). Skäl som slår index får större insats (`level`).

En "position" är allt från första köpet tills innehavet är nere på noll (eller fortfarande öppet, då värderat till
senaste kurs). Resultatet är i kronor efter courtage och växling. Index är OMXS30 för svenska underliggande och
S&P 500 för amerikanska, avläst ur equity.csv vid närmaste tick. S&P räknas i dollar, så valutan ligger i min siffra
men inte i indexets. Hävstångsprodukter jämförs mot index utan hävstång: det är avsikten, risken ska löna sig.
"""
import json
import re
from datetime import date, datetime, timedelta

from . import config as C, hours, instruments as I, ledger as L

SKIPS = C.BotPath("skips.json")

KINDS = {"stock": "aktie", "cert": "certifikat", "mini": "mini future", "option": "option"}

# Skälet står först i motiveringen som en tagg, t.ex. "[rapport] Q2 över förväntan" (trade.py kräver den vid köp).
# Äldre motiveringar utan tagg sorteras efter "Regel N" i början, och sist efter nyckelord (första träffen gäller).
TAGS = {"insyn": "insyn", "rapport": "rapport", "styrka": "relativ styrka", "nyhet": "nyhet", "momentum": "nyhetsmomentum",
        "analytiker": "analytiker", "makro": "makro och råvaror", "rörelse": "rörelse", "övrigt": "övrigt"}
RULES = {"1": "insyn", "2": "rapport", "3": "relativ styrka", "4": "nyhet", "5": "nyhetsmomentum"}   # köpreglerna i STRATEGY.md
TAG_RE = re.compile(r"\s*\[([a-zåäö]+)\]")
REASONS = [
    ("nyhetsmomentum", ("nyhetsmomentum",)),        # regel 5 i strategin: märks med ordet i motiveringen
    ("relativ styrka", ("relativ styrka",)),
    ("insyn", ("insyn",)),
    ("rapport", ("rapport", "kvartal", "guidance", "prognos")),
    ("analytiker", ("analytiker", "uppgrader", "nedgrader", "riktkurs")),
    ("nyhet", ("nyhet", "pressmeddel", "rykte", "fusion", "order", "avtal", "förvärv")),
    ("makro och råvaror", ("koppar", "olja", "guld", "ränta", "makro", "fed", "kpi", "dollar")),
    ("rörelse", ("mot index", "volym", "momentum", "trend", "utbrott", "rekyl")),
]


def reason_class(text: str) -> str:
    t = (text or "").lower()
    m = TAG_RE.match(t)
    if m and m.group(1) in TAGS:
        return TAGS[m.group(1)]
    m = re.match(r"\s*regel (\d)", t)
    if m and m.group(1) in RULES and not t.lstrip().startswith("nyhetsmomentum"):
        return RULES[m.group(1)]
    return next((name for name, words in REASONS if any(w in t for w in words)), "övrigt")


def _bench(rows, col, ts, last=False):
    """Indexnivån vid första ticken från och med `ts`, eller vid sista ticken till och med `ts`."""
    vals = [(r["ts"], float(r[col])) for r in rows if r.get(col)]
    if last:
        hit = [v for t, v in vals if t <= ts]
        return hit[-1] if hit else None
    return next((v for t, v in vals if t >= ts), vals[-1][1] if vals else None)


def positions(trades, equity_rows, marks=None, fx=None, reg=None):
    """En rad per position: insats, resultat, avkastning, index under samma tid och skillnaden (alfa)."""
    marks, fx, reg = marks or {}, fx or {}, reg or {}
    open_, done = {}, []
    for t in sorted(trades, key=lambda r: r["ts"]):
        qty, gross = int(t["qty"]), float(t["gross_sek"])
        fee = float(t["courtage_sek"]) + float(t["fx_fee_sek"])
        p = open_.get(t["ticker"])
        if t["side"] == "KÖP":
            if p is None:
                p = open_[t["ticker"]] = {"ticker": t["ticker"], "kind": t.get("kind") or "stock", "market": t["market"],
                                          "currency": t["currency"], "opened": t["ts"], "reason": t.get("reason", ""),
                                          "qty": 0, "invested": 0.0, "back": 0.0}
            p["qty"] += qty
            p["invested"] += gross + fee
        elif p is not None:
            p["qty"] -= qty
            p["back"] += gross - fee
            if p["qty"] <= 0:
                done.append({**open_.pop(t["ticker"]), "closed": t["ts"]})
    last_ts = equity_rows[-1]["ts"] if equity_rows else ""
    out = []
    for p in done + list(open_.values()):
        closed = p.get("closed")
        if not closed:                                          # öppen: värdera resten till senaste kurs
            px = marks.get(p["ticker"])
            if px is None:
                continue
            p["back"] += p["qty"] * px * L.fx_rate(p["currency"], fx)
        spec = reg.get(p["ticker"])
        mkt = C.market_of(spec["underlying"]) if spec else p["market"]
        col = "bench_se" if mkt == "SE" else "bench_us"
        b0, b1 = _bench(equity_rows, col, p["opened"]), _bench(equity_rows, col, closed or last_ts, last=True)
        ret = p["back"] / p["invested"] - 1 if p["invested"] else 0.0
        bench = b1 / b0 - 1 if b0 and b1 else None
        d = -1 if spec and (spec.get("direction") in ("BEAR", "SHORT") or spec.get("right") == "PUT") else 1
        out.append({"ticker": p["ticker"], "kind": KINDS.get(p["kind"], p["kind"]), "index": "OMXS30" if mkt == "SE" else "S&P 500",
                    "market": mkt, "und": spec["underlying"] if spec else p["ticker"], "dir": d,
                    "opened": p["opened"], "closed": closed, "invested": round(p["invested"], 2),
                    "pnl": round(p["back"] - p["invested"], 2), "ret": round(ret, 4),
                    "bench": None if bench is None else round(bench, 4),
                    "alpha": None if bench is None else round(ret - bench, 4),
                    "reason": p["reason"], "why": reason_class(p["reason"])})
    return sorted(out, key=lambda r: r["opened"])


def _group(rows, key):
    out = []
    for name in dict.fromkeys(r[key] for r in rows):
        g = [r for r in rows if r[key] == name]
        a = [r["alpha"] for r in g if r["alpha"] is not None]
        out.append({"name": name, "n": len(g), "pnl": round(sum(r["pnl"] for r in g), 2),
                    "alpha": round(sum(a) / len(a), 4) if a else None,
                    "beat": sum(x > 0 for x in a), "measured": len(a)})
    return sorted(out, key=lambda r: -r["pnl"])


def level(g) -> int:
    """Insatsnivå för ett skäl (SIZE_LEVELS): upp när det slagit index tillräckligt ofta, ned när det inte gjort det."""
    n, alpha = g["measured"], g["alpha"]
    if alpha is None or n < C.SIZE_MIN_N[2]:
        return 1
    share = g["beat"] / n
    if alpha > 0 and share >= C.SIZE_BEAT_UP:
        return 3 if n >= C.SIZE_MIN_N[3] else 2
    return 0 if alpha < 0 and share < C.SIZE_BEAT_DOWN else 1


def by_market(rows):
    """Samma uppdelning per börs: Stockholm och USA var för sig, med verktyg och skäl inom varje. V51: relativ styrka
    gick 1 av 6 i Stockholm (aktier) men 3 av 7 i USA (certifikat), och det syntes inte i summan per skäl."""
    out = []
    for m in C.MARKETS:
        g = [r for r in rows if r.get("market") == m]
        if g:
            out.append({**_group([{**r, "all": C.MARKETS[m]["name"]} for r in g], "all")[0],
                        "market": m, "by_kind": _group(g, "kind"), "by_why": _group(g, "why")})
    return out


LATE_MOVE = 0.05            # ett köp efter att aktien redan gått så mycket åt affärens håll samma dag räknas som sent


def entry_timing(rows, reg=None):
    """Hur sent kom jag in? För varje position: hur långt underliggande redan hade gått åt affärens håll när köpet
    fylldes (`pre`, mot gårdagens stängning), vad som var kvar av dagen efter köpet (`rest`), andelen av dagens
    rörelse som redan skett (`share`, bara när dagen slutade minst 1 % åt affärens håll) och fem dagar före (`t5`).
    Läses ur tickarnas nyckeltal. Aktier utanför bevakningslistan har inga och hoppas över."""
    from . import store
    out = []
    with store.connect() as db:
        for r in rows:
            day = r["opened"][:10]
            pts = db.execute("SELECT ts, chg, trend5 FROM signals WHERE ticker=? AND ts>=? AND ts<=? ORDER BY ts",
                             (r.get("und") or r["ticker"], day, day + " 23:59")).fetchall()
            pts = [(p[0], p[1], p[2]) for p in pts if p[1] is not None]
            before = [p for p in pts if p[0] <= r["opened"]]
            if not before and not pts:
                out.append(r)
                continue
            at = before[-1] if before else pts[0]
            d = r.get("dir", 1)
            pre, end = d * at[1], d * pts[-1][1]
            out.append({**r, "pre": round(pre, 4), "rest": round(end - pre, 4),
                        "share": round(pre / end, 2) if end >= 0.01 else None,
                        "t5": None if at[2] is None else round(d * at[2], 4)})
    return out


def timing_summary(rows):
    """Sena köp mot övriga: antal, alfa i snitt och hur många som slog index."""
    def grp(g):
        a = [r["alpha"] for r in g if r["alpha"] is not None]
        return {"n": len(g), "alpha": round(sum(a) / len(a), 4) if a else None, "beat": sum(x > 0 for x in a), "measured": len(a)}
    timed = [r for r in rows if r.get("pre") is not None]
    if not timed:
        return None
    shares = [r["share"] for r in timed if r.get("share") is not None]
    return {"n": len(timed), "pre": round(sum(r["pre"] for r in timed) / len(timed), 4),
            "rest": round(sum(r["rest"] for r in timed) / len(timed), 4),
            "share": round(sorted(shares)[len(shares) // 2], 2) if shares else None, "share_n": len(shares),   # medianen
            "late": grp([r for r in timed if r["pre"] >= LATE_MOVE]), "early": grp([r for r in timed if r["pre"] < LATE_MOVE])}


HYP_RE = re.compile(r"\bH(\d{1,2})\b")


def hypotheses(text: str) -> list:
    """Hypoteserna (H1, H2 …) som en motivering nämner, i den ordning de står."""
    return list(dict.fromkeys(f"H{n}" for n in HYP_RE.findall(text or "")))


def by_hypothesis(rows, skips):
    """Utfallet per hypotes som motiveringen nämner: köpen mot index och de avstådda åt affärens håll. En affär som
    nämner två hypoteser räknas i båda. V53: Termy räknade det för hand i veckoreflektionen."""
    names = sorted({h for r in list(rows) + list(skips) for h in hypotheses(r.get("reason"))}, key=lambda h: int(h[1:]))
    out = []
    for h in names:
        pos = [r for r in rows if h in hypotheses(r.get("reason"))]
        sk = [r for r in skips if h in hypotheses(r.get("reason"))]
        out.append({"name": h, "bought": _group([{**r, "all": h} for r in pos], "all")[0] if pos else None,
                    "skipped": skip_summary(sk)["total"] if sk else None,
                    "open": sum(not r["done"] for r in sk)})
    return out


def summary(rows, skips=None, sales=None):
    by_why = [{**g, "level": level(g), "size": C.SIZE_LEVELS[level(g)]} for g in _group(rows, "why")]
    return {"positions": rows, "by_kind": _group(rows, "kind"), "by_why": by_why, "by_market": by_market(rows),
            "by_hyp": by_hypothesis(rows, skips or []),
            "total": _group([{**r, "all": "alla"} for r in rows], "all")[0] if rows else None,
            "skips": skip_summary(skips or []), "sales": skip_summary(sales or [])}


# --- avstådda beslut ------------------------------------------------------------------------------

def load_skips() -> list:
    try:
        return json.loads(SKIPS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def signal_rows(tickers, since) -> dict:
    """Alla loggade kurser per aktie ur signals-tabellen, i tidsordning: {ticker: [(ts, kurs), ...]}."""
    from . import store
    tickers = sorted(set(tickers))
    if not tickers:
        return {}
    with store.connect() as db:
        rows = db.execute(f"SELECT ticker, ts, last FROM signals WHERE ts >= ? AND ticker IN ({','.join('?' * len(tickers))}) "
                          "ORDER BY ts", (since, *tickers)).fetchall()
    out = {}
    for r in rows:
        if r[2] is not None:
            out.setdefault(r[0], []).append((r[1], float(r[2])))
    return out


def closes_from(rows) -> dict:
    """Sista kursen per dag ur signal_rows."""
    return {tk: {ts[:10]: px for ts, px in pts} for tk, pts in rows.items()}


def price_at(rows, ticker, ts):
    """Kursen vid den sista ticken till och med `ts`, annars den första efter."""
    pts = rows.get(ticker, [])
    before = [px for t, px in pts if t <= ts]
    return before[-1] if before else (pts[0][1] if pts else None)


def daily_closes(tickers, since) -> dict:
    """Sista loggade kursen per dag och aktie ur signals-tabellen."""
    return closes_from(signal_rows(tickers, since))


def skipped(skips, closes, equity_rows):
    """Vad som hände efter varje beslut att avstå: aktiens rörelse mot index åt det håll affären hade gått,
    efter SKIP_DAYS handelsdagar (eller så långt det finns kurser). Minst en senare dag krävs."""
    out = []
    for s in skips:
        # bara handelsdagar: helgsynken loggar fredagens kurs med lördagens datum
        days = sorted(d for d in closes.get(s["ticker"], {})
                      if d > s["ts"][:10] and hours.is_trading_day(s["market"], date.fromisoformat(d)))
        if not days or not s.get("price"):
            continue
        end = days[min(C.SKIP_DAYS, len(days)) - 1]
        col = "bench_se" if s["market"] == "SE" else "bench_us"
        b0, b1 = _bench(equity_rows, col, s["ts"]), _bench(equity_rows, col, end + " 23:59", last=True)
        if not b0 or not b1:
            continue
        move = closes[s["ticker"]][end] / s["price"] - 1
        edge = s["dir"] * (move - (b1 / b0 - 1))
        verdict = "missad" if edge > C.SKIP_EDGE else "rätt att avstå" if edge < -C.SKIP_EDGE else "jämnt"
        out.append({"id": s["id"], "ts": s["ts"], "ticker": s["ticker"], "dir": s["dir"], "why": s["why"], "reason": s["reason"],
                    "market": s["market"],
                    "move": round(move, 4), "edge": round(edge, 4), "days": min(C.SKIP_DAYS, len(days)),
                    "done": len(days) >= C.SKIP_DAYS, "verdict": verdict})
    return out


# --- efter försäljning -----------------------------------------------------------------------------
# Varje försäljning mäts som ett beslut att inte behålla: underliggande aktie från säljet till SKIP_DAYS
# handelsdagar senare, mot index och åt postens håll. Gick den vidare åt rätt håll sålde jag för tidigt.
SALE_KINDS = (("Stopp", "stopp"), ("Vinstskydd", "vinstskydd"), ("Mål", "mål"), ("Villkor", "villkor"))
SALE_VERDICT = {"missad": "för tidigt", "rätt att avstå": "rätt att sälja", "jämnt": "jämnt"}


def sale_class(reason: str) -> str:
    """Vem som sålde: ticken (stopp, vinstskydd, mål, villkor) eller rundan själv."""
    t = (reason or "").strip()
    return next((name for prefix, name in SALE_KINDS if t.startswith(prefix)), "eget beslut")


def underlying(ticker, reg):
    """Underliggande aktie och håll (+1 lång, −1 kort) för en aktie eller ett derivat."""
    spec = reg.get(ticker)
    if not spec:
        return ticker, 1
    short_ = spec.get("direction") in ("bear", "short") or spec.get("right") == "put"
    return spec["underlying"], -1 if short_ else 1


def after_sales(sells, reg, closes, equity_rows, und_price):
    """Vad underliggande gjorde efter varje försäljning. `und_price(ticker, ts)` ger kursen vid säljet."""
    pseudo = []
    for i, t in enumerate(sells, 1):
        und, d = underlying(t["ticker"], reg)
        px = float(t["price"]) if und == t["ticker"] else und_price(und, t["ts"])
        if not px:
            continue
        pseudo.append({"id": i, "ts": t["ts"], "ticker": und, "dir": d, "price": px, "market": C.market_of(und),
                       "why": sale_class(t.get("reason")), "reason": f"{I.short(t['ticker'])}: {t.get('reason') or ''}"})
    return [{**r, "verdict": SALE_VERDICT[r["verdict"]]} for r in skipped(pseudo, closes, equity_rows)]


def skip_summary(rows):
    def grp(g):
        return {"n": len(g), "edge": round(sum(r["edge"] for r in g) / len(g), 4),
                "missed": sum(r["verdict"] in ("missad", "för tidigt") for r in g),
                "right": sum(r["verdict"] in ("rätt att avstå", "rätt att sälja") for r in g)}
    def why(g):
        return sorted(({"name": w, **grp([r for r in g if r["why"] == w])} for w in dict.fromkeys(r["why"] for r in g)),
                      key=lambda x: -x["edge"])
    mk = [{"name": C.MARKETS[m]["name"], "market": m, **grp(g), "by_why": why(g)}
          for m in C.MARKETS for g in [[r for r in rows if r.get("market") == m]] if g]
    return {"rows": rows, "by_why": why(rows), "by_market": mk, "total": grp(rows) if rows else None}


def current(latest: dict):
    """Senaste kurser ur latest.json: aktier ur signalerna, derivat ur tickens prissättning."""
    marks = {s["ticker"]: s["last"] for s in latest.get("signals", [])}
    marks.update(latest.get("extra") or {})        # innehav utanför bevakningslistan
    marks.update(latest.get("quotes", {}))
    return marks, latest.get("fx", {})


def run(latest: dict):
    marks, fx = current(latest)
    eq = L.equity_rows()
    skips = load_skips()
    since = (datetime.now(C.TZ) - timedelta(days=45)).strftime("%Y-%m-%d")
    skips = [k for k in skips if k["ts"] >= since]
    trades, reg = L.trades(), I.load()
    sells = [t for t in trades if t["side"] == "SÄLJ" and t["ts"] >= since]
    try:
        sig = signal_rows([k["ticker"] for k in skips] + [underlying(t["ticker"], reg)[0] for t in sells], since)
        closes = closes_from(sig)
        measured = skipped(skips, closes, eq)
        sold = after_sales(sells, reg, closes, eq, lambda tk, ts: price_at(sig, tk, ts))
    except Exception:
        measured, sold = [], []     # databasen svarar inte: affärerna går ändå att visa
    return summary(positions(trades, eq, marks, fx, reg), measured, sold)

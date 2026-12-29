"""Optionsflöde för de amerikanska bolagen (Yahoos optionskedjor): put/call-kvot och enskilda kontrakt där dagens
volym är mycket större än det som redan var öppet. Det kan vara första tecknet på att någon positionerar sig.
Hämtas högst en gång i timmen och cachas i data/optflow.json. Dagssummor sparas i databasen för jämförelse över tid.

Begränsningar: Yahoo ligger 15 minuter efter, öppna kontrakt (OI) är gårdagens siffra, och volymen säger inte
om någon köpte eller sålde kontraktet. En stor post kan vara en säkring. Det är en ledtråd, inte ett bevis."""
import json
import statistics
from datetime import date, datetime, timedelta

from . import config as C, files, store

FLOW = C.DATA / "optflow.json"
SCHEMA = "CREATE TABLE IF NOT EXISTS optflow (date TEXT, ticker TEXT, call_vol REAL, put_vol REAL, PRIMARY KEY (ticker, date)) WITHOUT ROWID;"


def _chains(ticker, today):
    """[(förfall, calls, puts)] för de närmaste förfallen inom fönstret. Egen funktion så att testerna kan ersätta den."""
    import yfinance as yf
    tk = yf.Ticker(ticker)
    out = []
    for exp in tk.options:
        days = (date.fromisoformat(exp) - today).days
        if days < C.OPT_MIN_DAYS:
            continue
        if days > C.OPT_MAX_DAYS or len(out) >= C.OPT_EXPIRIES:
            break
        ch = tk.option_chain(exp)
        cols = ["strike", "lastPrice", "volume", "openInterest", "lastTradeDate"]
        out.append((exp, ch.calls[cols].to_dict("records"), ch.puts[cols].to_dict("records")))
    return out


def _n(v):
    try:
        return 0.0 if v is None or v != v else float(v)
    except (TypeError, ValueError):
        return 0.0


def summarize(chains):
    """Summerar kedjorna för en aktie: volym per sida, kvot, och ovanliga kontrakt sorterade på premie."""
    vol = {"C": 0.0, "P": 0.0}
    unusual, day, with_oi = [], "", 0
    for exp, calls, puts in chains:
        for right, rows in (("C", calls), ("P", puts)):
            for r in rows:
                v, oi, px = _n(r.get("volume")), _n(r.get("openInterest")), _n(r.get("lastPrice"))
                vol[right] += v
                with_oi += oi > 0
                day = max(day, str(r.get("lastTradeDate") or "")[:10])
                if v >= C.OPT_MIN_VOL and oi >= C.OPT_MIN_OI and v >= C.OPT_VOL_OI * oi:
                    unusual.append({"right": right, "strike": _n(r.get("strike")), "expiry": exp, "vol": int(v),
                                    "oi": int(oi), "premium": round(v * px * 100)})
    unusual.sort(key=lambda u: -u["premium"])
    return {"call_vol": int(vol["C"]), "put_vol": int(vol["P"]), "date": day,
            "pc": round(vol["P"] / vol["C"], 2) if vol["C"] else None, "unusual": unusual[:3],
            "oi_seen": with_oi > 0}          # Yahoo visar ibland 0 öppna kontrakt överallt: då går ovanliga kontrakt inte att se


def _history(con, ticker, day):
    rows = con.execute("SELECT call_vol + put_vol FROM optflow WHERE ticker=? AND date<? ORDER BY date DESC LIMIT 20",
                       (ticker, day)).fetchall()
    return [r[0] for r in rows]


def flow(force=False, now=None):
    """Optionsflödet per amerikansk aktie. Misslyckas en aktie hoppas den över."""
    now = now or datetime.now(C.TZ)
    old = json.loads(FLOW.read_text(encoding="utf-8")) if FLOW.exists() else {}
    if not force and old.get("ts") and now - datetime.fromisoformat(old["ts"]) < timedelta(minutes=55):
        return old
    out = {}
    with store.connect() as con:
        con.executescript(SCHEMA)
        for t in C.WATCHLIST_US:
            try:
                s = summarize(_chains(t, now.date()))
            except Exception:
                continue
            if not s["date"] or not (s["call_vol"] + s["put_vol"]):
                continue
            con.execute("INSERT OR REPLACE INTO optflow VALUES (?,?,?,?)", (s["date"], t, s["call_vol"], s["put_vol"]))
            hist = _history(con, t, s["date"])
            base = statistics.median(hist) if len(hist) >= 5 else None
            s["vol_ratio"] = round((s["call_vol"] + s["put_vol"]) / base, 2) if base else None
            out[t] = s
    block = {"ts": now.replace(microsecond=0).isoformat(), "tickers": out}
    files.write(FLOW, json.dumps(block, ensure_ascii=False, indent=1))
    return block


def describe(u):
    """Ett kontrakt i klartext: 12 000 st 160C 19/12 mot 2 100 öppna, ca 1,6 MUSD."""
    d = date.fromisoformat(u["expiry"])
    sv = lambda n: f"{n:,}".replace(",", " ")
    return (f"{sv(u['vol'])} st {u['strike']:g}{u['right']} {d.day}/{d.month} mot {sv(u['oi'])} öppna, "
            + f"ca {u['premium'] / 1e6:.1f} MUSD".replace(".", ","))


def triggers(block):
    """En trigger per aktie: ett ovanligt kontrakt med premie över tröskeln, eller total volym långt över aktiens egen median."""
    out = []
    for t, s in (block or {}).get("tickers", {}).items():
        big = [u for u in s.get("unusual", []) if u["premium"] >= C.OPT_TRIG_PREMIUM]
        pc = f", P/C {s['pc']:.2f}".replace(".", ",") if s.get("pc") is not None else ""
        if big:
            side = "köpoptioner" if big[0]["right"] == "C" else "säljoptioner"
            out.append({"ticker": t, "why": f"optioner: ovanlig volym i {side}, {describe(big[0])}{pc}"})
        elif (s.get("vol_ratio") or 0) >= C.OPT_TRIG_RATIO:
            out.append({"ticker": t, "why": f"optioner: volym {s['vol_ratio']:.1f}x normalt".replace(".", ",") + pc})
    return out

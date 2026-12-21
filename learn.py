#!/usr/bin/env python3
"""Mäter vad som hände med kursen efter varje typ av signal.
- 1h och eod: rå rörelse från kursen vid signalen till en timme senare och till dagens stängning.
- 1d och 3d: från signaldagens stängning till 1 och 3 handelsdagar senare, minus indexets rörelse (OMXS30 eller
  S&P 500), så att en allmän börsuppgång inte räknas som träff.
Varje typ räknas en gång per aktie och dag (`first_per_day`), så att många rubriker om samma bolag inte väger tyngst.
Resultatet skrivs till data/learn.json och visas i panelen. Ju längre systemet kör, desto säkrare blir siffrorna.

  python learn.py
"""
import json
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

import yfinance as yf

from bot import config as C, store


# En händelse vars kurs ligger längre än så från aktiens stängning samma dag är ett datafel och mäts inte.
# Kandidatsökningen loggade BLUE.ST på 78,50 kr fem dagar i rad (7–11 december 2026) när aktien stod i 1,15:
# det gav kandidat −12,5 % till stängning (n=39) fast de riktiga händelserna låg nära noll.
MAX_SAME_DAY = 0.5


def first_per_day(events):
    """En händelse per typ, aktie och dag (den första). Samma pressmeddelande kommer ofta från tre källor, och ett
    bolag i hetluften får tiotals rubriker på en dag: utan detta väger några få aktier tyngst i snittet."""
    seen, out = set(), []
    for e in events:
        k = (e["type"], e["ticker"], e["date"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def main():
    con = store.connect()
    events = [dict(r) for r in con.execute("SELECT * FROM events ORDER BY ts")]
    if not events:
        print("Inga händelser loggade än.")
        (C.DATA / "learn.json").write_text(json.dumps({"generated": str(date.today()), "n_events": 0, "types": []}), encoding="utf-8")
        return
    n_all = len(events)
    events = first_per_day(events)
    sig = defaultdict(list)                     # ticker -> [(ts, last)]
    for r in con.execute("SELECT ts, ticker, last FROM signals WHERE ts >= ? ORDER BY ts",
                         (min(e["date"] for e in events),)):
        sig[r["ticker"]].append((r["ts"], float(r["last"])))
    tickers = sorted({e["ticker"] for e in events})
    start = min(date.fromisoformat(e["date"]) for e in events) - timedelta(days=5)
    benches = {m: C.MARKETS[m]["benchmark"] for m in C.MARKETS}
    raw = yf.download(tickers + list(benches.values()), start=start.isoformat(), interval="1d", progress=False,
                      group_by="ticker", auto_adjust=False)

    def closes(tk):
        try:
            c = raw[tk]["Close"].dropna()
            return [(i.date(), float(v)) for i, v in c.items()]
        except Exception:
            return []

    daily = {t: closes(t) for t in tickers + list(benches.values())}

    def close_on(tk, d, offset=0):
        rows = daily.get(tk, [])
        idx = next((i for i, (dd, _) in enumerate(rows) if dd >= d), None)
        if idx is None or rows[idx][0] != d or idx + offset >= len(rows):
            return None
        return rows[idx + offset][1]

    def fwd_intraday(tk, ts, hours):
        t0 = datetime.strptime(ts, "%Y-%m-%d %H:%M")
        lo = (t0 + timedelta(hours=hours, minutes=-10)).strftime("%Y-%m-%d %H:%M")   # minst ca en timme senare
        hi = (t0 + timedelta(hours=hours, minutes=20)).strftime("%Y-%m-%d %H:%M")
        later = [p for t, p in sig.get(tk, []) if lo <= t <= hi]
        return later[0] if later and hi[:10] == ts[:10] else None

    out = defaultdict(lambda: defaultdict(list))
    bad = []
    for e in events:
        tk, d0, p0 = e["ticker"], date.fromisoformat(e["date"]), float(e["price"])
        b = benches[C.market_of(tk)]
        ref = close_on(tk, d0)
        if ref and abs(ref / p0 - 1) > MAX_SAME_DAY:        # händelsens kurs är inte aktiens: mäts inte alls
            bad.append(f"{tk} {e['date']} {p0:g} mot stängning {ref:g}")
            continue
        out[e["type"]]["n"].append(1)
        h1 = fwd_intraday(tk, e["ts"], 1)
        if h1:
            out[e["type"]]["1h"].append(h1 / p0 - 1)                      # rå rörelse en timme efter
        c0 = close_on(tk, d0) if d0 < date.today() else None          # dagens stängning finns först i morgon
        if c0:
            out[e["type"]]["eod"].append(c0 / p0 - 1)                      # rå rörelse till dagens stängning
        for label, n in [("1d", 1), ("3d", 3)]:                             # köp vid stängning, mot index
            s0, s1, b0, b1 = close_on(tk, d0), close_on(tk, d0, n), close_on(b, d0), close_on(b, d0, n)
            if None not in (s0, s1, b0, b1):
                out[e["type"]][label].append((s1 / s0 - 1) - (b1 / b0 - 1))

    types = []
    for t, d in out.items():
        row = {"type": t, "n": len(d["n"])}
        for k in ("1h", "eod", "1d", "3d"):
            v = d.get(k, [])
            row[k] = {"n": len(v), "avg": round(statistics.mean(v), 4) if v else None,
                      "hit": round(sum(x > 0 for x in v) / len(v), 2) if v else None}
        types.append(row)
    types.sort(key=lambda r: -r["n"])
    res = {"generated": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), "n_events": n_all, "n_measured": len(events) - len(bad),
           "skipped": bad[-20:], "types": types}
    (C.DATA / "learn.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if bad:
        print(f"{len(bad)} händelser med orimlig kurs mäts inte: " + ", ".join(bad[:5]))
    for r in types:
        cells = "  ".join(f"{k}: {r[k]['avg']:+.2%} ({r[k]['n']} st, {r[k]['hit']:.0%} upp)" if r[k]["avg"] is not None else f"{k}: –" for k in ("1h", "eod", "1d", "3d"))
        print(f"{r['type']:14} {r['n']:>4} händelser   {cells}")


if __name__ == "__main__":
    main()

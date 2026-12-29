"""Hittar kandidater utanför bevakningslistan: Yahoos screener för Stockholm och USA, plus insynsköp i
obevakade svenska bolag (FI). Skriver data/candidates.json. Boten avgör själv om något ska in i listan.

Varje börs har egna platser (CAND_SLOTS) och söks om vid varje tick medan den är öppen, annars var tredje timme.
Volymen jämförs med normal volym så här långt in på dagen och rörelsen mäts mot index. En obevakad aktie med
extrem rörelse (CAND_REL_MOVE på CAND_VOLUME_RATIO) blir en trigger och läggs på bevakning på prov: `promote`."""
import json
import re
from datetime import datetime, timedelta

import yfinance as yf
from yfinance import EquityQuery as Q

from . import config as C, files, hours, store, watchlist as W

OUT = C.DATA / "candidates.json"
TTL_OPEN_MIN = 10                       # öppen börs: ny sökning vid varje tick (ticken går var 15:e minut)
TTL_CLOSED_H = 3                        # stängd börs och insyn: var tredje timme
MIN_CAP = {"SE": 5e9, "US": 10e9}       # börsvärde i lokal valuta
MIN_FRAC = 0.06                         # första halvtimmen räknas som en halvtimme, annars blir volymkvoten orimlig
US_EXCH = ("NMS", "NYQ", "NGM", "NCM")


def quote_day_ok(q, mkt, live, now=None) -> bool:
    """Är screenerns kurs aktuell? Öppen börs: kursen ska vara från idag. Stängd: från senaste handelsdagen.
    En aktie som inte handlats (stoppad, avnoterad, fel notering hos Yahoo) låg annars kvar med samma rörelse och
    volym dag efter dag: BLUE.ST 7–11 december 2026. Utan tidsstämpel går det inte att avgöra, och raden behålls."""
    qt = q.get("regularMarketTime")
    if not isinstance(qt, (int, float)) or qt <= 0:
        return True
    tz = C.MARKETS[mkt]["tz"]
    today = (now or datetime.now(tz)).astimezone(tz).date()
    day = datetime.fromtimestamp(qt, tz).date()
    if live:
        return day >= today
    last = today - timedelta(days=1)
    while not hours.is_trading_day(mkt, last):
        last -= timedelta(days=1)
    return day >= last


def _rows(quotes, mkt, why, live, bench):
    out = []
    for q in quotes:
        px, avgv = q.get("regularMarketPrice") or 0, q.get("averageDailyVolume3Month") or 0
        turnover = px * avgv
        if turnover < C.WATCH_MIN_TURNOVER[mkt] or not quote_day_ok(q, mkt, live):
            continue
        frac = 1.0
        if live:        # Yahoo ligger efter (15 min i Stockholm): räkna andelen av dagen vid kursens klockslag
            qt = q.get("regularMarketTime")
            at = datetime.fromtimestamp(qt, C.TZ) if isinstance(qt, (int, float)) and qt > 0 else None
            frac = max(MIN_FRAC, hours.session_fraction(mkt, at))
        vol = (q.get("regularMarketVolume") or 0) / (avgv * frac) if avgv else 0
        chg = (q.get("regularMarketChangePercent") or 0) / 100
        out.append({"ticker": q["symbol"], "name": q.get("shortName") or q.get("longName") or "", "market": mkt,
                    "chg": round(chg, 4), "rel": round(chg - bench, 4), "vol_ratio": round(vol, 2), "price": px,
                    "turnover_m": round(turnover / 1e6), "cap_b": round((q.get("marketCap") or 0) / 1e9, 1),
                    "why": why, "live": live})
    return out


def screen(mkt, live=False, bench=0.0):
    """En börs i taget. `live`: börsen är öppen, så volymen räknas om till andel av dagen och raderna gäller idag."""
    rows = []
    if mkt == "SE":
        se = Q("and", [Q("eq", ["exchange", "STO"]), Q("gt", ["intradaymarketcap", MIN_CAP["SE"]])])
        for field, asc, size, why in (("percentchange", False, 25, "stark dag Stockholm"),
                                      ("dayvolume", False, 25, "hög volym Stockholm"),
                                      ("percentchange", True, 15, "svag dag Stockholm")):
            try:
                r = yf.screen(se, sortField=field, sortAsc=asc, size=size)
                rows += _rows(r.get("quotes", []), "SE", why, live, bench)
            except Exception:
                pass
    else:
        for name, why in (("day_gainers", "stark dag USA"), ("most_actives", "mest handlad USA"), ("day_losers", "svag dag USA")):
            try:
                r = yf.screen(name, count=25)
                rows += _rows([q for q in r.get("quotes", []) if (q.get("marketCap") or 0) >= MIN_CAP["US"]
                               and q.get("exchange") in US_EXCH], "US", why, live, bench)
            except Exception:
                pass
    return rows


def score(r) -> float:
    """Störst rörelse mot index väger tyngst, och mer med hög volym."""
    return abs(r.get("rel", r.get("chg", 0))) * (1 + min(r.get("vol_ratio", 0), 3))


def insider_unwatched():
    """Stora insynsköp hos emittenter som inte matchar listan, kopplade till en Stockholmsticker via Yahoos sökning."""
    cache = C.DATA / "insider_all.json"
    try:
        from . import data as D
        rows = D.fetch_insider(days_back=3)
        files.write(cache, json.dumps(rows, ensure_ascii=False))
    except Exception:
        rows = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else []
    matched = {r["issuer"] for r in D.match_insider(rows)} if rows else set()
    # nettoköp i SEK per person, utan makulerade poster och programtilldelningar (samma regler som för listans bolag)
    clean = D.insider_clean([{**r, "ticker": r["issuer"]} for r in rows if r["issuer"] not in matched and r.get("currency") == "SEK"], {}, {})
    # interna köp (en annan insynsperson sålde lika mycket) räknas för sig: de syns, men sist och med egen text
    big, intern, people = {}, {}, {}
    for e in D.insider_net_buys(clean):
        if e["flag"] in ("", "intern"):
            tot = intern if e["flag"] else big
            tot[e["ticker"]] = tot.get(e["ticker"], 0) + e["value"]
            people.setdefault(e["ticker"], []).append({"who": D.insider_who(e), "kr": round(e["value"]),
                                                       **({"sellers": e["sellers"]} if e["flag"] else {})})
    out = []
    # de sex största köpen, och högst tre som bara var interna, så att de varken trängs ut eller tränger ut
    only = [k for k in intern if big.get(k, 0) < C.TRIG_INSIDER_KR]
    order = sorted((k for k in big if k not in only), key=lambda k: -big[k])[:6] + sorted(only, key=lambda k: -intern[k])[:3]
    for issuer in order:
        val, inside = big.get(issuer, 0), intern.get(issuer, 0)
        if max(val, inside) < C.TRIG_INSIDER_KR:
            continue
        why = f"insynsköp {val / 1e6:.1f} MSEK senaste 3 dagarna" + (f", och {inside / 1e6:.1f} MSEK internt" if inside else "")
        if val < C.TRIG_INSIDER_KR:
            why = f"internaffär {inside / 1e6:.1f} MSEK, lika mycket såldes" + (f", och insynsköp {val / 1e6:.1f} MSEK" if val else "")
        try:
            hit = next((q for q in yf.Search(issuer, max_results=5).quotes if q.get("exchange") == "STO"), None)
        except Exception:
            hit = None
        if not hit:
            continue        # ingen Stockholmsticker hittad, kan inte bevakas
        try:
            W.check(hit["symbol"])
        except Exception:
            continue        # för illikvid eller okänd, kan ändå inte bevakas
        try:                # posterna sparas på tickern, så att köpet går att slå upp (q.py ticker, q.py sql)
            store.put_insider([{**r, "ticker": hit["symbol"]} for r in rows if r["issuer"] == issuer])
        except Exception:
            pass
        out.append({"ticker": hit["symbol"], "name": issuer, "market": "SE",
                    "why": why, "insider_kr": round(val), "intern_kr": round(inside),
                    "people": sorted(people.get(issuer, []), key=lambda p: -p["kr"])[:4]})
    return out


def stale_added():
    """Tillagda aktier utan loggade händelser på WATCH_STALE_DAYS dagar (CAND_PROBATION_DAYS för dem som lagts
    på prov av kandidatsökningen): förslag på borttag."""
    d = W.load()
    out = []
    with store.connect() as db:
        for t, v in d["added"].items():
            days = C.CAND_PROBATION_DAYS if v.get("auto") and not W.owners(d, t) else C.WATCH_STALE_DAYS
            if (datetime.now(C.TZ) - datetime.fromisoformat(v["added"])).days < days:
                continue
            since = (datetime.now(C.TZ) - timedelta(days=days)).date().isoformat()
            n = db.execute("SELECT COUNT(*) FROM events WHERE ticker=? AND date >= ?", (t, since)).fetchone()[0]
            if n == 0:
                out.append({"ticker": t, "why": ("på prov, " if v.get("auto") else "") + f"inga händelser på {days} dagar"})
    return out


def _load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _due(part, ttl_min, now, is_open=None) -> bool:
    if not part or (is_open is not None and part.get("open") != is_open):
        return True         # första gången, eller börsen har öppnat eller stängt sedan sist
    try:
        return (now - datetime.fromisoformat(part["ts"])).total_seconds() >= ttl_min * 60
    except (KeyError, ValueError):
        return True


def run(force=False, open_mkts=None, bench_chg=None) -> dict:
    """Söker om det som är gammalt och skriver candidates.json. `bench_chg`: indexens rörelse idag per börs.
    Returnerar filens innehåll plus `fresh`: börserna som söktes om nu (bara de får bli triggers, se `promote`)."""
    now = datetime.now(C.TZ)
    open_mkts = [m for m in C.MARKETS if hours.is_open(m)] if open_mkts is None else list(open_mkts)
    bench_chg = bench_chg or {}
    old = _load()
    parts = dict(old.get("parts") or {})
    fresh = []
    for m in C.MARKETS:
        is_open = m in open_mkts
        if not force and not _due(parts.get(m), TTL_OPEN_MIN if is_open else TTL_CLOSED_H * 60, now, is_open):
            continue
        rows = screen(m, live=is_open, bench=bench_chg.get(m, 0.0) if is_open else 0.0)
        if rows or m not in parts:      # ett tomt svar (Yahoo nere) skriver inte över det som fanns
            parts[m] = {"ts": now.isoformat(timespec="seconds"), "open": is_open, "rows": rows}
            fresh.append(m)
    insider_new = force or _due(parts.get("insider"), TTL_CLOSED_H * 60, now)
    if insider_new:
        parts["insider"] = {"ts": now.isoformat(timespec="seconds"), "rows": insider_unwatched()}
    watched = W.current()
    cands, seen = [], set()
    for r in parts["insider"]["rows"]:
        if r["ticker"] not in watched and r["ticker"] not in seen:
            seen.add(r["ticker"])
            cands.append(r)
    # öppna börser först, och egna platser per börs: gårdagens färdiga rörelser i USA får inte tränga ut Stockholm
    for m in sorted(C.MARKETS, key=lambda m: m not in open_mkts):
        best = {}
        for r in (parts.get(m) or {}).get("rows", []):
            if r["ticker"] in watched or r["ticker"] in seen:
                continue
            if r["ticker"] not in best or score(r) > score(best[r["ticker"]]):
                best[r["ticker"]] = r
        cands += sorted(best.values(), key=lambda r: -score(r))[:C.CAND_SLOTS]
    out = {"ts": now.strftime("%Y-%m-%d %H:%M"), "candidates": cands, "stale": stale_added(), "parts": parts}
    files.write(OUT, json.dumps(out, ensure_ascii=False, indent=1))
    return {**out, "fresh": fresh, "insider_fresh": insider_new}


def words_for(name: str, ticker: str) -> list[str]:
    """Sökord för nyhetsmatchning ur bolagsnamnet. Boten kan byta dem senare (watch drop och add)."""
    low = re.sub(r"\btelefonaktiebolaget lm\b", "", name.lower())
    full = " ".join(re.sub(r"\(publ\)|[().,]", " ", low).split())
    if m := re.match(r"investment (?:ab|aktiebolaget) (.{3,})", full):      # Investment AB Latour: hela namnet, och Latour
        return [full, m.group(1)]
    w = re.sub(r"\(publ\)|\b(ab|aktiebolaget|aktiebolag|publ|inc|corp|corporation|holdings?|group|plc|ltd|n\.?v|s\.?a|co|company|class [a-c]|ser\.? ?[a-d])\b|[().,]",
               " ", low)
    w = " ".join(w.split())
    return [w if len(w) >= 3 else ticker.split(".")[0].split("-")[0].lower()]


def headlines(disc: dict, nordic=()) -> int:
    """Rubriker för de främsta kandidaterna på de börser som just söktes om, sparade som nyheter på kandidatens
    ticker, så att `q.py candidates` visar varför en obevakad aktie rör sig och `q.py read` ger brödtexten.
    Stockholm: också pressmeddelanden ur de nordiska flödena (`nordic`, redan hämtade) som nämner bolagsnamnet.
    Insynskandidaterna får rubriker längre bakåt, eftersom orsaken till köpet (ett ras, ett besked) kommer före köpet."""
    from . import data as D, store
    items, cands = [], disc.get("candidates", [])
    groups = [(m, [c for c in cands if "chg" in c and c["market"] == m][:C.CAND_NEWS_TOP], C.CAND_NEWS_PER, C.CAND_NEWS_DAYS)
              for m in disc.get("fresh", [])]
    if disc.get("insider_fresh"):
        groups.append(("SE", [c for c in cands if "chg" not in c], C.CAND_INSIDER_NEWS_PER, C.CAND_INSIDER_NEWS_DAYS))
    for m, rows, per, days in groups:
        for c in rows:
            found = []
            if m == "SE":
                words = words_for(c["name"], c["ticker"])
                found = [n for n in nordic if n.get("link") and n["source"] != "Yahoo"
                         and (D._has_word(words, n["title"].lower()) or D.mfn_slug(n["link"]) in words)]
                try:
                    known = {n["link"] for n in found}
                    found += [n for n in D.fetch_company_releases(words, days) if n["link"] not in known]
                except Exception:
                    pass
            try:
                found += D.fetch_ticker_news(c["ticker"], days)
            except Exception:
                pass
            items += [{**n, "ticker": c["ticker"]} for n in found[:per]]
    seen = store.seen_news(n["link"] for n in items)
    new = [n for n in items if n["link"] not in seen]
    store.put_news(datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), new)
    return len(new)


def today_bars(tickers) -> dict:
    """Kandidaternas egna 15-minutersstaplar: {ticker: {"live", "last", "vol_ratio"}}. `live`: aktien har handlats idag.
    `vol_ratio` är volymen mot normal volym vid samma klockslag, räknad precis som för bevakade aktier (`data.signals`).
    Screenerns kvot är grövre: den antar jämn handel över dagen och blir för hög efter öppning."""
    from . import data as D
    if not tickers:
        return {}
    bars = D.fetch_bars(tickers)
    live = D.live_tickers(bars)
    ratio = {s["ticker"]: s["vol_ratio"] for s in D.signals(bars, {})}
    return {t: {"live": t in live, "last": float(df["Close"].iloc[-1]), "vol_ratio": ratio.get(t) if t in live else None}
            for t, df in bars.items() if len(df)}


def exact_volume(tickers) -> dict:
    return {t: b["vol_ratio"] for t, b in today_bars(tickers).items() if b["vol_ratio"]}


def promote(disc: dict) -> list[dict]:
    """Extrema kandidater på en öppen börs blir triggers av typen `kandidat`, och de främsta läggs på bevakning
    på prov (högst CAND_AUTO_PER_DAY per dag) så att de får kurser varje tick, nyhetssökning och mäts av learn.
    Bara de som läggs till är starka triggers: resten syns i läget men väcker ingen runda."""
    rows = [r for r in disc.get("candidates", [])
            if r.get("live") and r["market"] in disc.get("fresh", []) and r.get("price")
            and abs(r["rel"]) >= C.CAND_REL_MOVE and r["vol_ratio"] >= C.CAND_VOLUME_RATIO]
    try:
        own = today_bars([r["ticker"] for r in rows])
    except Exception:
        own = {}            # Yahoo svarar inte: screenerns kvot får duga
    out = []
    for r in rows:
        b = own.get(r["ticker"])
        # screenern mot aktiens egna staplar: ingen handel idag, eller en kurs som inte är aktiens (BLUE.ST: 78,50 hos
        # screenern, 1,15 i staplarna), ger ingen trigger. Utan staplar gäller screenern som förut.
        if b and (not b["live"] or abs(b["last"] / r["price"] - 1) > C.CAND_PRICE_BAND):
            continue
        vol = (b or {}).get("vol_ratio") or r["vol_ratio"]
        if vol < C.CAND_VOLUME_RATIO:
            continue
        why = f"kandidat utanför listan: {r['rel']:+.1%} mot index på {vol:.1f}x volym ({r['name']})"
        added = False
        if W.auto_today(W.load()) >= C.CAND_AUTO_PER_DAY:
            note = f"ej tillagd, redan {C.CAND_AUTO_PER_DAY} på prov idag"
        else:
            try:
                W.add(r["ticker"], words_for(r["name"], r["ticker"]), "På prov: " + why, auto=True)
                added, note = True, "bevakas på prov"
            except Exception as ex:
                note = f"ej tillagd: {ex}"
        out.append({"ticker": r["ticker"], "why": f"{why}, {note}", "strong": added, "price": r["price"]})
    return out


if __name__ == "__main__":
    import sys
    r = run(force="--force" in sys.argv)
    print(r["ts"], len(r["candidates"]), "kandidater")
    for c in r["candidates"]:
        print(" ", c)

"""Gratis tilläggsdata: artikeltext, rapportdatum (Yahoo) och blankning (FI). Allt cachas i data/."""
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import requests
import yfinance as yf
from bs4 import BeautifulSoup

from . import config as C, files, health, hours

EARNINGS = C.DATA / "earnings.json"
SHORTS = C.DATA / "shorts.json"
EPS = C.DATA / "eps.json"
EPS_RECENT_DAYS = 4          # så länge efter rapportdagen räknas utfallet som nytt (trigger) och hämtas om varje timme
EPS_MAX_FETCH = 15           # högst så många bolag hämtas om per körning, så att en tick aldrig blir lång
FI_SHORT_URL = "https://www.fi.se/sv/vara-register/blankningsregistret/GetBlankningsregisterAggregat/"


def _fresh(path, hours):
    """Cachen gäller i `hours` timmar, men inte om bevakningslistan ändrats sedan den skrevs."""
    if not path.exists():
        return False
    mt = path.stat().st_mtime
    if C.WATCH_FILE.exists() and C.WATCH_FILE.stat().st_mtime > mt:
        return False
    return datetime.now().timestamp() - mt < hours * 3600


# --- artikeltext -----------------------------------------------------------------------------------

def article_text(url: str, max_chars: int = 6000) -> str:
    """Hämtar och rensar brödtexten från ett pressmeddelande eller en artikel. Sparas i databasen av tick."""
    r = requests.get(url, timeout=20, headers={"User-Agent": C.USER_AGENT})
    r.raise_for_status()
    soup = BeautifulSoup(r.content, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        tag.decompose()
    root = (soup.select_one(".mfn-content, .release-body, article, main, [itemprop=articleBody]") or soup.body or soup)
    text = re.sub(r"\n\s*\n+", "\n\n", root.get_text("\n", strip=True))
    return text[:max_chars]


# --- rapportdatum ----------------------------------------------------------------------------------

def earnings(force=False) -> dict[str, str]:
    """Nästa (eller senaste) rapportdatum per ticker. Hämtas från Yahoo högst två gånger per dag."""
    if not force and _fresh(EARNINGS, 12):
        return json.loads(EARNINGS.read_text(encoding="utf-8"))
    try:
        old = json.loads(EARNINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    out, failed = {}, 0
    for t in C.WATCHLIST:
        try:
            cal = yf.Ticker(t).calendar
            if not isinstance(cal, dict) or not cal:              # Yahoo svarade inte: inget besked, alltså ett fel
                raise ValueError("inget svar")
            dates = cal.get("Earnings Date")
            if dates:
                out[t] = min(dates).isoformat()
        except Exception:
            failed += 1
            if t in old:                                          # det vi visste förut gäller tills Yahoo svarar igen
                out[t] = old[t]
    files.write(EARNINGS, json.dumps(out, indent=1))
    if health.report("rapportdatum", len(out), failed, len(C.WATCHLIST)):
        health.retry_soon(EARNINGS, 12)
    return out


def upcoming_earnings(days: int = 4) -> list[dict]:
    today = date.today()
    rows = []
    for t, d in earnings().items():
        dd = date.fromisoformat(d)
        if today <= dd <= today + timedelta(days=days):
            rows.append({"ticker": t, "date": d, "days": (dd - today).days})
    return sorted(rows, key=lambda r: r["date"])


# --- rapportutfall -----------------------------------------------------------------------------------

def _eps_frame(ticker):
    """Yahoos rapporthistorik för ett bolag: väntad och rapporterad vinst per aktie och överraskningen i procent."""
    return yf.Ticker(ticker).earnings_dates


def eps_rows(df, market) -> list[dict]:
    """Yahoos tabell till rader, nyaste först: {"date", "est", "actual", "surprise"} med datum på bolagets börs.
    Överraskningen räknas ut när Yahoo utelämnat den. `actual` är None för en rapport som inte kommit (eller inte
    hunnit in hos Yahoo). `after` är sant när rapporten kom efter börsens stängning, så att kursen reagerar först dagen efter."""
    def num(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return None if v != v else round(v, 4)
    rows = []
    for when, r in df.iterrows():
        est, act, sup = num(r.get("EPS Estimate")), num(r.get("Reported EPS")), num(r.get("Surprise(%)"))
        if sup is None and est and act is not None:
            sup = round((act - est) / abs(est) * 100, 2)
        after = False
        try:
            local = when.tz_convert(C.MARKETS[market]["tz"])
            day, after = local.date().isoformat(), local.time() >= hours.close_time(market, local.date())
        except (TypeError, AttributeError):
            day = str(when)[:10]
        rows.append({"date": day, "est": est, "actual": act, "surprise": sup, **({"after": True} if after else {})})
    return sorted(rows, key=lambda x: x["date"], reverse=True)


def eps_results(now=None) -> dict[str, dict]:
    """Senaste rapportens utfall mot konsensus per bevakad aktie (Yahoo): {"last": rad, "hist": tre rader före,
    "next": kommande rad, "new": dagen utfallet först syntes, "fetched"}. Ett bolag hämtas om en gång per dygn, och
    varje timme medan en rapport väntas eller just har kommit. Högst EPS_MAX_FETCH bolag per körning."""
    now = now or datetime.now(C.TZ)
    try:
        out = json.loads(EPS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out = {}
    known = bool(out)                                            # inte allra första körningen, då vore allt nytt
    today = now.date().isoformat()
    soon = (now.date() - timedelta(days=EPS_RECENT_DAYS)).isoformat()

    def due(e):
        if not e:
            return 1                                             # aldrig hämtad
        age = (now - datetime.fromisoformat(e["fetched"])).total_seconds() / 3600
        waiting = (e.get("next") or {}).get("date", "9") <= today  # rapportdagen är här men utfallet saknas: först
        return 0 if (waiting and age >= 1) else 2 if age >= 24 else None
    todo = sorted(((due(out.get(t)), t) for t in C.WATCHLIST if due(out.get(t)) is not None))[:EPS_MAX_FETCH]
    for _, t in todo:
        try:
            df = _eps_frame(t)
            rows = eps_rows(df, C.market_of(t)) if df is not None and len(df) else []
        except Exception:
            # Yahoo svarar inte för bolaget: försök igen om ett dygn, inte varje tick
            out[t] = {**(out.get(t) or {"last": None, "hist": [], "next": None, "new": None}), "fetched": now.isoformat(timespec="seconds")}
            continue
        done = [r for r in rows if r["actual"] is not None]
        ahead = sorted((r for r in rows if r["actual"] is None and r["date"] >= soon), key=lambda r: r["date"])
        old = out.get(t) or {}
        e = {"last": done[0] if done else None, "hist": done[1:4], "next": ahead[0] if ahead else None,
             "fetched": now.isoformat(timespec="seconds"), "new": old.get("new")}
        # nytt utfall: rapporten är färsk och vi har inte sett den förut. Ett bolag som just lagts på listan räknas också:
        # det är ofta rapporten som fört dit det (JBL 2026-12-16: rapport före öppning, på bevakning 15:33)
        if done and known and (old.get("last") or {}).get("date") != done[0]["date"] and done[0]["date"] >= soon:
            e["new"] = today
        out[t] = e
    if todo:
        files.write(EPS, json.dumps({t: v for t, v in out.items() if t in C.WATCHLIST}, ensure_ascii=False, indent=1))
    return out


def eps_text(r) -> str:
    """"EPS 39,93 mot väntat 38,44 (+3,9 %)" för en rapportrad."""
    if not r or r.get("actual") is None:
        return ""
    def f(v):
        return f"{v:.2f}".replace(".", ",")
    if r.get("est") is None:
        return f"EPS {f(r['actual'])} (ingen konsensus hos Yahoo)"
    sup = f" ({r['surprise']:+.1f} %)".replace(".", ",") if r.get("surprise") is not None else ""
    return f"EPS {f(r['actual'])} mot väntat {f(r['est'])}{sup}"


def eps_triggers(results, held=(), now=None) -> list[dict]:
    """Ett utfall som kommit in idag blir en trigger av typen `rapportutfall`, stark om vi äger aktien."""
    today = (now or datetime.now(C.TZ)).date().isoformat()
    out = []
    for t, e in results.items():
        if e.get("new") != today or not e.get("last") or t not in C.WATCHLIST:
            continue
        tr = {"ticker": t, "why": f"rapportutfall {e['last']['date']}: {eps_text(e['last'])}"}
        if t in held:
            tr.update(strong=True, held=True, why=tr["why"] + ", och vi har en position")
        out.append(tr)
    return out


def eps_insider_triggers(results, net_buys, now=None) -> list[dict]:
    """Ledningen köper efter en stark rapport: ett insynsköp över TRIG_INSIDER_KR inom EPS_INSIDER_DAYS dagar efter ett
    utfall minst EPS_BEAT procent över väntat blir en stark trigger av typen `rapport+insyn`. Poster som är osäkra,
    interna eller hör till ett aktieprogram räknas inte: de säger inget om vad ledningen tror. `net_buys` kommer från
    data.insider_net_buys. Samma köp har samma nyckel varje dag (store.event_key), så ticken känner igen det."""
    from . import data as D
    today = (now or datetime.now(C.TZ)).date()
    out = []
    for i in net_buys:
        r = (results.get(i["ticker"]) or {}).get("last") or {}
        if i.get("flag") or not i.get("last") or (i.get("value_sek") or 0) < C.TRIG_INSIDER_KR or (r.get("surprise") or 0) < C.EPS_BEAT \
                or r.get("est") is None or r.get("actual") is None:
            continue
        if not 0 <= (date.fromisoformat(i["last"]) - date.fromisoformat(r["date"])).days <= C.EPS_INSIDER_DAYS or r["date"] > today.isoformat():
            continue
        def f(v):
            return f"{v:.2f}".replace(".", ",")
        beat = f"{r['surprise']:+.1f}".replace(".", ",")
        amount = f"{i['value']:,.0f}".replace(",", " ")
        out.append({"ticker": i["ticker"], "strong": True,
                    "why": f"rapport+insyn: EPS {beat} % ({r['date']}), {amount} {i['currency']} köpt {i['last']} av {D.insider_who(i)}, "
                           f"EPS {f(r['actual'])} mot väntat {f(r['est'])}"})
    return out


def closes(tickers, start: str) -> dict[str, list]:
    """Stängningskurser per dag från Yahoo, {ticker: [(datum, kurs)]}: för aktier som inte bevakades kring rapporten."""
    df = yf.download(list(tickers), start=start, interval="1d", auto_adjust=False, progress=False)["Close"]
    return {t: [(i.date().isoformat(), float(v)) for i, v in df[t].dropna().items()] for t in tickers if t in df}


def move_since(rows, r, market, price, now=None) -> dict | None:
    """Kursrörelsen sedan en rapport: {"move", "base"}. Utgår från sista kursen före den första handel som kände till
    rapporten: dagen före, eller rapportdagen själv när rapporten kom efter stängning. `rows` är (ts, kurs, dagens
    rörelse) ur signals i tidsordning. Kom aktien på bevakning samma dag räknas gårdagens stängning ut ur dagens rörelse.
    None när kurser saknas eller börsen inte har öppnat sedan rapporten."""
    first = date.fromisoformat(r["date"]) + timedelta(days=1 if r.get("after") else 0)
    while not hours.is_trading_day(market, first):
        first += timedelta(days=1)
    prev = first - timedelta(days=1)
    while not hours.is_trading_day(market, prev):
        prev -= timedelta(days=1)
    m = C.MARKETS[market]
    opens = datetime.combine(first, m["open"], m["tz"]).astimezone(C.TZ).strftime("%Y-%m-%d %H:%M")
    if not price or (now or datetime.now(C.TZ)).strftime("%Y-%m-%d %H:%M") < opens:
        return None
    before = [x[1] for x in rows if prev.isoformat() <= x[0] < opens and x[1]]
    if before:
        base = before[-1]
    else:
        day = [x for x in rows if x[0][:10] == first.isoformat() and x[1] and x[2] is not None
               and hours.is_open(market, datetime.strptime(x[0], "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ))]
        if not day:
            return None
        base = day[-1][1] / (1 + day[-1][2])
    return {"move": price / base - 1, "base": prev.isoformat()}


# --- blankning ---------------------------------------------------------------------------------------

_T, _O, _TX = ("{urn:oasis:names:tc:opendocument:xmlns:%s:1.0}" % n for n in ("table", "office", "text"))


def ods_rows(content: bytes) -> list[list]:
    """Raderna i första bladet i en ODS-fil: tal som float, datum som text (ÅÅÅÅ-MM-DD...), tomma celler som None.
    Läses med standardbiblioteket, eftersom odfpy inte går att bygga i Claudes molnmiljö."""
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(content)).read("content.xml"))
    out = []
    for row in root.find(f".//{_T}table").iter(f"{_T}table-row"):
        cells = []
        for c in row:
            if c.tag not in (f"{_T}table-cell", f"{_T}covered-table-cell"):
                continue
            kind = c.get(f"{_O}value-type")
            if kind in ("float", "percentage", "currency"):
                v = float(c.get(f"{_O}value"))
            elif kind == "date":
                v = c.get(f"{_O}date-value")
            else:
                v = "\n".join("".join(par.itertext()) for par in c.iter(f"{_TX}p")) or None
            cells.extend([v] * min(int(c.get(f"{_T}number-columns-repeated", 1)), 50))   # tomma svansar upprepas i tusental
        out.append(cells)
    return out


def shorts(force=False) -> dict[str, dict]:
    """Aggregerad blankning (% av aktierna) per bevakad svensk aktie, från FI. Hämtas högst var sjätte timme.
    Sparar föregående värde så att förändringar syns."""
    old = json.loads(SHORTS.read_text(encoding="utf-8")) if SHORTS.exists() else {}
    if not force and _fresh(SHORTS, 6):
        return old
    r = requests.get(FI_SHORT_URL, timeout=60, headers={"User-Agent": C.USER_AGENT})
    r.raise_for_status()
    out = {}
    for row in ods_rows(r.content):
        issuer, _lei, pct, day = (row + [None] * 4)[:4]
        if not isinstance(issuer, str) or not isinstance(pct, float):
            continue                                        # rubrikrader och tomma rader
        name = issuer.lower()
        for t, words in C.WATCHLIST_SE.items():
            if any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", name) for w in words):
                prev, today = old.get(t, {}), date.today().isoformat()
                if prev and prev.get("pct") != pct:                 # ändrad nu: syns som trigger resten av dagen
                    out[t] = {"pct": pct, "date": str(day)[:10], "issuer": issuer, "prev_pct": prev.get("pct"), "changed": today}
                else:                                               # oförändrad: förra ändringen gäller bara samma dag
                    keep = prev.get("changed") == today
                    out[t] = {"pct": pct, "date": str(day)[:10], "issuer": issuer,
                              "prev_pct": prev.get("prev_pct") if keep else None, "changed": prev.get("changed")}
    files.write(SHORTS, json.dumps(out, ensure_ascii=False, indent=1))
    return out

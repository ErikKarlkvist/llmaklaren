"""Det en vanlig trader inte orkar: logga allt, bevaka brett och mäta efteråt vad som fungerade.

- history: varje tick sparar alla aktiers nyckeltal och alla triggers med kurs vid tillfället (data/yolobot.db).
  learn.py använder det för att räkna ut hur kursen faktiskt rörde sig efter varje typ av signal.
- macro: terminer, VIX, Asien, Europa och råvaror, så att jag vet stämningen innan börserna öppnar.
- analyst: analytikers upp- och nedgraderingar för de amerikanska bolagen (Yahoo).
- attention: Wikipedia-sidvisningar per bolag. En plötslig ökning betyder att något händer.
"""
import json
import statistics
import time
from datetime import date, datetime, timedelta

import requests
import yfinance as yf

from . import config as C, files, health

WIKI_PAUSE, WIKI_MAX = 0.5, 8      # sekunder mellan anropen till Wikimedia, och högst så många sidor per körning

ANALYST = C.DATA / "analyst.json"
ATTENTION = C.DATA / "attention.json"

MACRO = {
    "ES=F": "S&P 500-termin", "NQ=F": "Nasdaq-termin", "^VIX": "VIX (oro i USA)", "^STOXX50E": "Euro Stoxx 50",
    "^N225": "Nikkei", "^HSI": "Hang Seng", "CL=F": "Olja (WTI)", "HG=F": "Koppar", "GC=F": "Guld",
    "^TNX": "USA 10 år ränta", "EURSEK=X": "EUR/SEK",
}

WIKI = {
    "AAPL": "en/Apple_Inc.", "MSFT": "en/Microsoft", "NVDA": "en/Nvidia", "AMZN": "en/Amazon_(company)",
    "GOOGL": "en/Alphabet_Inc.", "META": "en/Meta_Platforms", "TSLA": "en/Tesla,_Inc.", "AVGO": "en/Broadcom",
    "AMD": "en/AMD", "NFLX": "en/Netflix", "JPM": "en/JPMorgan_Chase", "LLY": "en/Eli_Lilly_and_Company",
    "V": "en/Visa_Inc.", "COST": "en/Costco", "XOM": "en/ExxonMobil", "ORCL": "en/Oracle_Corporation",
    "CRM": "en/Salesforce", "PLTR": "en/Palantir_Technologies", "UBER": "en/Uber", "COIN": "en/Coinbase",
    "ABB.ST": "en/ABB", "ALFA.ST": "en/Alfa_Laval", "ASSA-B.ST": "en/Assa_Abloy", "AZN.ST": "en/AstraZeneca",
    "ATCO-A.ST": "en/Atlas_Copco", "BOL.ST": "en/Boliden_AB", "EPI-A.ST": "en/Epiroc", "EQT.ST": "en/EQT_AB",
    "ERIC-B.ST": "en/Ericsson", "ESSITY-B.ST": "en/Essity", "EVO.ST": "en/Evolution_AB", "GETI-B.ST": "en/Getinge",
    "HM-B.ST": "en/H&M", "HEXA-B.ST": "en/Hexagon_AB", "INVE-B.ST": "en/Investor_AB", "NDA-SE.ST": "en/Nordea",
    "NIBE-B.ST": "en/Nibe_Industrier", "SAAB-B.ST": "en/Saab_AB", "SAND.ST": "en/Sandvik",
    "SEB-A.ST": "en/Skandinaviska_Enskilda_Banken", "SHB-A.ST": "en/Handelsbanken", "SKF-B.ST": "en/SKF",
    "SWED-A.ST": "en/Swedbank", "TEL2-B.ST": "en/Tele2", "TELIA.ST": "en/Telia_Company", "VOLV-B.ST": "en/Volvo",
}


def _fresh(path, hours):
    if not path.exists() or (C.WATCH_FILE.exists() and C.WATCH_FILE.stat().st_mtime > path.stat().st_mtime):
        return False
    return datetime.now().timestamp() - path.stat().st_mtime < hours * 3600


# --- historik ------------------------------------------------------------------------------------------

def event_type(why: str) -> str:
    w = why.lower()
    for prefix, t in [("kandidat", "kandidat"), ("förhandel", "förhandel"), ("nyhet", "nyhet"), ("insynsköp", "insyn"), ("insynskluster", "insynskluster"), ("insynsprogram", "insynsprogram"), ("internaffär", "internaffär"), ("blankning", "blankning"), ("rapportutfall", "rapportutfall"),
                      ("rapport+insyn", "rapport+insyn"), ("rapport", "rapport"),
                      ("analytiker", "analytiker"), ("uppmärksamhet", "uppmärksamhet"), ("optioner", "optioner"), ("sec", "sec"), ("volym", "volym")]:
        if w.startswith(prefix):
            return t
    if "mot index på" in w:
        return "rörelse+volym"
    if "mot index" in w:
        return "rörelse"
    return "övrigt"


def log_history(ts, signals, triggers, prices):
    """Sparar alla aktiers nyckeltal och varje ny trigger (med kurs) i databasen. Returnerar antal nya händelser."""
    from . import store
    store.put_signals(ts, signals)
    rows = [{"ts": ts, "date": ts[:10], "ticker": t["ticker"], "type": event_type(t["why"]),
             "strong": int(bool(t.get("strong"))), "price": prices[t["ticker"]], "why": t["why"]}
            for t in triggers if t["ticker"] in prices]
    return store.put_events(rows)


# --- makro ---------------------------------------------------------------------------------------------

def macro():
    # en månad, inte fem dagar: kring nyår 2026 gav Yahoo inga staplar alls för terminerna (koppar, olja, guld,
    # S&P- och Nasdaq-terminen) med period 5d, fast 7d och längre svarade. Bara de två sista stängningarna används
    raw = yf.download(list(MACRO), period="1mo", interval="1d", progress=False, group_by="ticker", auto_adjust=False)
    out = {}
    for tk, name in MACRO.items():
        try:
            c = raw[tk]["Close"].dropna()
            out[tk] = {"name": name, "last": round(float(c.iloc[-1]), 3), "chg": round(float(c.iloc[-1] / c.iloc[-2] - 1), 4)}
        except Exception:
            continue
    return out


# --- analytiker ----------------------------------------------------------------------------------------

def analyst(days=3, force=False):
    if not force and _fresh(ANALYST, 6):
        return json.loads(ANALYST.read_text(encoding="utf-8"))
    since = datetime.now() - timedelta(days=days)
    try:
        old = json.loads(ANALYST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    out, failed = [], 0
    for t in C.WATCHLIST_US:
        try:
            df = yf.Ticker(t).upgrades_downgrades
            if df is None or df.empty:            # varje bevakat USA-bolag har en historik: tomt betyder att Yahoo inte svarade
                raise ValueError("inget svar")
        except Exception:
            failed += 1                           # Yahoo svarade inte: det vi visste om bolaget står kvar
            out += [r for r in old if r["ticker"] == t and r["date"] >= since.strftime("%Y-%m-%d %H:%M")]
            continue
        if df is None or df.empty:
            continue
        for when, r in df[df.index >= since].iterrows():
            out.append({"ticker": t, "date": when.strftime("%Y-%m-%d %H:%M"), "firm": r.get("Firm", ""),
                        "action": r.get("Action", ""), "from": r.get("FromGrade", ""), "to": r.get("ToGrade", ""),
                        "target": float(r.get("currentPriceTarget") or 0), "prev_target": float(r.get("priorPriceTarget") or 0)})
    out.sort(key=lambda r: r["date"], reverse=True)
    files.write(ANALYST, json.dumps(out, ensure_ascii=False, indent=1))
    if health.report("analytiker", len(out), failed, len(C.WATCHLIST_US)):
        health.retry_soon(ANALYST, 6)
    return out


# --- uppmärksamhet -------------------------------------------------------------------------------------

def attention(force=False):
    """Gårdagens Wikipedia-visningar mot medianen för de 30 dagarna innan. Wikimedia släpper igenom ett tjugotal anrop
    i minuten, och färre från GitHubs delade adresser: därför hämtas högst WIKI_MAX sidor per körning, de som saknar
    gårdagens siffra, och en körning slutar vid första 429. Alla sidor är inne efter några tickar."""
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=31)
    day = end.isoformat()
    try:
        out = json.loads(ATTENTION.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out = {}
    out = {t: v for t, v in out.items() if t in WIKI}
    todo = [t for t in WIKI if force or out.get(t, {}).get("day") != day][:None if force else WIKI_MAX]
    tried = failed = 0
    for i, t in enumerate(todo):
        if i:
            time.sleep(WIKI_PAUSE)
        lang, art = WIKI[t].split("/", 1)
        url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{lang}.wikipedia/all-access/user/"
               f"{requests.utils.quote(art, safe='')}/daily/{start:%Y%m%d}/{end:%Y%m%d}")
        tried += 1
        try:
            r = requests.get(url, headers={"User-Agent": "Yolobot paper-trading hobby script"}, timeout=10)
            if getattr(r, "status_code", 200) == 429:             # strypt: resten tas i nästa körning
                failed += 1
                break
            views = [x["views"] for x in r.json().get("items", [])]
        except Exception:
            failed += 1                                           # det vi visste om sidan står kvar
            continue
        if len(views) < 10:
            out[t] = {"yesterday": views[-1] if views else 0, "median30": 0, "ratio": 0, "day": day}
            continue
        base = statistics.median(views[:-1]) or 1
        out[t] = {"yesterday": views[-1], "median30": base, "ratio": round(views[-1] / base, 2), "day": day}
    if tried:
        files.write(ATTENTION, json.dumps(out, indent=1))
        health.report("wikipedia", sum(v.get("day") == day for v in out.values()), failed, tried)
    return {t: v for t, v in out.items() if v.get("day") == day}        # en gammal siffra ger ingen trigger

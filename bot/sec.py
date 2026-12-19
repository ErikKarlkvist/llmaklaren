"""SEC EDGAR för de amerikanska bolagen på listan: 8-K (väsentliga händelser) och Form 4 (insynshandel).

SEC kräver en kontaktuppgift i User-Agent. Den läses från miljövariabeln STOCKBOT_SEC_UA eller från filen
~/.config/stockbot/sec_ua (en rad), utanför repot, och skrivs aldrig till data/. Utan den görs inga anrop.

En gång i timmen hämtas varje bolags senaste inlämningar (`data.sec.gov/submissions`). Nya 8-K blir triggertypen
`sec` med punkterna i klartext (2.02 = resultat). Nya Form 4 läses som XML: köp på öppna marknaden (kod P) över
SEC_BUY_MIN_USD blir triggertypen `insyn`. Försäljningar, tilldelningar och optionslösen sparas men ger ingen
trigger, eftersom de mest är rutin. Pressmeddelandet i en 8-K (bilaga 99.1) läses med `q.py sec TICKER N`.
Tillståndet ligger i `data/sec.json`: CIK per ticker, sedda inlämningar, och de senaste 8-K och Form 4."""
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from bot import config as C

FILE = C.DATA / "sec.json"
UAFILE = Path.home() / ".config" / "stockbot" / "sec_ua"
RECENT_DAYS = 4            # äldre inlämningar än så är inga nyheter
KEEP_DAYS = 45
MAX_FORM4 = 25             # högst så många Form 4 läses per körning
BUDGET_S = 90              # hela körningen får ta så lång tid. Ticken har tio minuter på sig för allt
TIMEOUT_S = 8
ITEMS = {"1.01": "nytt väsentligt avtal", "1.02": "avtal avslutat", "1.03": "konkurs", "1.05": "cyberincident",
         "2.01": "förvärv eller avyttring klar", "2.02": "resultat", "2.03": "ny skuld", "2.05": "omstrukturering",
         "2.06": "nedskrivning", "3.01": "risk för avnotering", "3.02": "riktad emission", "4.01": "byte av revisor",
         "4.02": "tidigare rapporter inte tillförlitliga", "5.02": "ändring i ledning eller styrelse", "5.03": "ändrad bolagsordning",
         "5.07": "stämmobeslut", "7.01": "information till marknaden", "8.01": "övrig händelse", "9.01": "bilagor"}
HEAVY = {"1.01", "1.03", "1.05", "2.01", "2.02", "2.05", "2.06", "3.01", "4.02", "5.02"}
CODES = {"P": "köp", "S": "sälj", "A": "tilldelning", "M": "optionslösen", "F": "skatteavdrag", "G": "gåva"}


def agent():
    """User-Agent med kontaktuppgift, eller None när den inte är satt."""
    ua = os.environ.get("STOCKBOT_SEC_UA") or (UAFILE.read_text(encoding="utf-8").strip() if UAFILE.exists() else "")
    return ua or None


def _get(url, ua):
    r = requests.get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}, timeout=TIMEOUT_S)
    r.raise_for_status()
    return r


def _ciks(ua):
    """{ticker: cik} för alla bolag hos SEC."""
    return {v["ticker"].upper(): int(v["cik_str"]) for v in _get("https://www.sec.gov/files/company_tickers.json", ua).json().values()}


def _submissions(cik, ua):
    return _get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua).json()


def _doc(cik, acc, name, ua):
    return _get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{name}", ua)


def filings(sub, since):
    """Inlämningarna i ett bolags submissions-svar från och med datumet `since`, nyaste först."""
    r = sub.get("filings", {}).get("recent", {})
    out = []
    for i, form in enumerate(r.get("form", [])):
        if r["filingDate"][i] < since:
            continue
        out.append({"acc": r["accessionNumber"][i], "form": form, "date": r["filingDate"][i],
                    "time": (r.get("acceptanceDateTime") or [""] * (i + 1))[i][:16].replace("T", " "),
                    "doc": r["primaryDocument"][i], "items": [x for x in (r.get("items") or [""] * (i + 1))[i].split(",") if x]})
    return out


def items_text(items):
    names = [ITEMS.get(i, i) for i in items if i != "9.01"]
    return ", ".join(names) or "utan angiven punkt"


def _f(node, path):
    el = node.find(path)
    try:
        return float(el.text) if el is not None and el.text else 0.0
    except ValueError:
        return 0.0


def parse_form4(xml):
    """Affärerna i en Form 4: [{"name", "role", "code", "shares", "price", "value", "date"}]. Bara vanliga aktier
    (inte derivattabellen), summerade per person och kod."""
    root = ET.fromstring(xml)
    owner = root.find("reportingOwner")
    if owner is None:
        return []
    name = (owner.findtext("reportingOwnerId/rptOwnerName") or "").strip().title()
    rel = owner.find("reportingOwnerRelationship")
    role = ""
    if rel is not None:
        role = (rel.findtext("officerTitle") or "").strip() or ("styrelseledamot" if rel.findtext("isDirector") in ("1", "true") else
                                                                "storägare" if rel.findtext("isTenPercentOwner") in ("1", "true") else "")
    out = {}
    for tx in root.iter("nonDerivativeTransaction"):
        code = tx.findtext("transactionCoding/transactionCode") or ""
        shares, price = _f(tx, "transactionAmounts/transactionShares/value"), _f(tx, "transactionAmounts/transactionPricePerShare/value")
        o = out.setdefault(code, {"name": name, "role": role, "code": code, "shares": 0.0, "value": 0.0,
                                  "date": tx.findtext("transactionDate/value") or ""})
        o["shares"] += shares
        o["value"] += shares * price
    for o in out.values():
        o["price"] = round(o["value"] / o["shares"], 2) if o["shares"] else 0.0
        o["value"] = round(o["value"])
    return list(out.values())


def load():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


def run(force=False, now=None):
    """Hämtar nya 8-K och Form 4 för USA-bolagen på listan. Returnerar {"ts", "new": [...]} där `new` är det som
    kom i den här körningen (det som ger triggers). Utan kontaktuppgift: inga anrop."""
    now = now or datetime.now(C.TZ)
    st = load()
    ua = agent()
    fresh = st.get("ts") and now - datetime.fromisoformat(st["ts"]) < timedelta(minutes=55)
    if not ua or (fresh and not force):
        return {"ts": st.get("ts"), "new": []}
    ciks = st.get("cik", {})
    missing = [t for t in C.WATCHLIST_US if t not in ciks]
    if missing:
        try:
            allc = _ciks(ua)
            ciks.update({t: allc[t.replace(".", "-")] for t in missing if t.replace(".", "-") in allc})
        except Exception:
            pass
    since = (now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    # ett bolag vi ser för första gången (första körningen, eller nytt på listan) larmar inte om det som redan
    # ligger hos SEC: dess inlämningar sparas som sedda, och Form 4 läses inte
    known = set(st.get("known", []))
    seen, new, quiet, read4, missed = set(st.get("seen", [])), [], [], 0, []
    start = time.monotonic()
    for t in C.WATCHLIST_US:
        if t not in ciks:
            continue
        if time.monotonic() - start > BUDGET_S:
            missed.append(t)                        # SEC svarar långsamt: resten tas nästa timme
            continue
        try:
            fs = filings(_submissions(ciks[t], ua), since)
        except Exception:
            missed.append(t)                        # ett bolag som inte svarar stoppar inte de andra
            continue
        for f in fs:
            if f["acc"] in seen or f["form"] not in ("8-K", "4"):
                continue
            row = {"ticker": t, "cik": ciks[t], **f}
            if t not in known:
                seen.add(f["acc"])
                quiet.append(row)
                continue
            if f["form"] == "4":
                if read4 >= MAX_FORM4 or time.monotonic() - start > BUDGET_S:
                    continue                        # tas nästa timme
                read4 += 1
                try:
                    row["tx"] = parse_form4(_doc(ciks[t], f["acc"], f["doc"].split("/")[-1], ua).content)
                except Exception:
                    continue
            seen.add(f["acc"])
            new.append(row)
        known.add(t)
    if missed:
        print(f"SEC: {len(missed)} bolag hämtades inte den här timmen ({', '.join(missed[:8])}{' …' if len(missed) > 8 else ''})")
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    rows = [r for r in new + quiet + st.get("filings", []) if r["date"] >= cutoff]
    rows.sort(key=lambda r: (r["date"], r.get("time", "")), reverse=True)
    st.update({"ts": now.replace(microsecond=0).isoformat(), "cik": ciks, "filings": rows,
               "seen": [r["acc"] for r in rows], "known": sorted(known & set(C.WATCHLIST_US))})
    FILE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    return {"ts": st["ts"], "new": new, "missed": missed}


def usd(v):
    return f"{v / 1e6:.1f} MUSD".replace(".", ",") if v >= 1e6 else f"{v / 1e3:.0f} kUSD"


def tx_text(x):
    who = x["name"] + (f" ({x['role']})" if x["role"] else "")
    shares = f"{x['shares']:,.0f}".replace(",", " ")                 # bara antalet: namn och roll kan innehålla komma
    return f"{who} {CODES.get(x['code'], x['code'])} {shares} st" + (f" à {x['price']:g} USD, {usd(x['value'])}" if x["value"] else "")


def triggers(result, held=()):
    """8-K blir `sec`, stark när punkten är tung och vi äger aktien. Insynsköp över SEC_BUY_MIN_USD blir `insyn`."""
    out = []
    for r in (result or {}).get("new", []):
        own = r["ticker"] in held
        if r["form"] == "8-K":
            heavy = bool(HEAVY & set(r["items"]))
            out.append({"ticker": r["ticker"], "strong": heavy and own, "held": own,
                        "why": f"sec 8-K {r['date']}: {items_text(r['items'])}" + (", och vi har en position" if own else "")})
        for x in r.get("tx", []):
            if x["code"] == "P" and x["value"] >= C.SEC_BUY_MIN_USD:
                out.append({"ticker": r["ticker"], "strong": own, "held": own,
                            "why": f"insynsköp (SEC Form 4): {tx_text(x)}" + (", och vi har en position" if own else "")})
    return out


def recent(ticker, days=30, now=None):
    """Bolagets 8-K och Form 4 de senaste dagarna, nyaste först (ur data/sec.json)."""
    cutoff = ((now or datetime.now(C.TZ)) - timedelta(days=days)).strftime("%Y-%m-%d")
    return [r for r in load().get("filings", []) if r["ticker"] == ticker and r["date"] >= cutoff]


def lines(ticker, days=30, now=None):
    out = []
    for n, r in enumerate(recent(ticker, days, now), 1):
        if r["form"] == "8-K":
            out.append(f"  {n}. {r['date']} 8-K: {items_text(r['items'])}")
        else:
            out.append(f"  {n}. {r['date']} Form 4: " + ("; ".join(tx_text(x) for x in r.get("tx", [])) or "inga aktieaffärer"))
    return out


def press_release(row, max_chars=4000):
    """Texten i en 8-K: bilaga 99.1 (pressmeddelandet) om den finns, annars huvuddokumentet."""
    ua = agent()
    if not ua:
        return "Ingen kontaktuppgift för SEC är satt (STOCKBOT_SEC_UA eller ~/.config/stockbot/sec_ua)."
    name = row["doc"].split("/")[-1]
    try:
        idx = _doc(row["cik"], row["acc"], "index.json", ua).json()
        names = [i["name"] for i in idx.get("directory", {}).get("item", [])]
        ex = [n for n in names if re.search(r"ex[-_]?99", n, re.I) and n.lower().endswith((".htm", ".html"))]
        name = sorted(ex)[0] if ex else name
    except Exception:
        pass
    soup = BeautifulSoup(_doc(row["cik"], row["acc"], name, ua).content, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = re.sub(r"[ \t\xa0]+", " ", soup.get_text("\n"))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:max_chars]

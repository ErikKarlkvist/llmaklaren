"""Substansvärde och rabatt för svenska investmentbolag, ur bolagens egna pressmeddelanden på MFN.

Bolagen redovisar substansvärdet per aktie på olika sätt och olika ofta: Svolder varje vecka, Industrivärden, Creades,
Öresund och Linc varje månad, Investor, Kinnevik, Latour, Lundbergs, Bure med flera i kvartalsrapporten. Ingen gratis
källa samlar dem med historik, så vi läser siffran ur pressmeddelandets text och sparar varje mätning med aktiens
stängningskurs samma dag (`data/nav.json`). Rabatten är kursen mot substansvärdet: −12 % är rabatt, +5 % premie.

Det är fakta om bolaget, ingen signal: ingen trigger skapas. Värdet är historiken, som växer för varje rapport.

Läsningen är försiktig. Ett tal räknas bara om det står som kronor per aktie i samma mening som ordet substansvärde,
har ett datum (i meningen, i rubriken eller rapportens kvartalsslut) och ligger rimligt mot aktiens kurs den dagen
(`RATIO`). Förändringar ("ökade med 13 kronor per aktie"), jämförelsetal ("jämfört med 587 kronor") och andra tal per
aktie i samma stycke (börskurs, utdelning, resultat) hoppas över. Hellre en missad mätning än en fel.
Svolder har brutet räkenskapsår, så dess rapporter dateras aldrig efter kalenderkvartal (`OWN_YEAR`): veckovärdena räcker.
Bolagens egna definitioner skiljer sig (Investor: justerat värde, Lundbergs: efter uppskjuten skatt), så jämför
ett bolag med sin egen historik hellre än bolagen med varandra.

MFN frågas högst var CHECK_HOURS:e timme, ett anrop per bolag. Svarar inte ett bolags flöde står dess förra värden kvar,
och faller mer än 30 % bort syns det i `q.py health` och nästa försök görs efter en timme."""
import calendar
import html
import json
import re
from datetime import date, datetime, timedelta

import requests

from bot import config as C, health

FILE = C.DATA / "nav.json"
URL = "https://mfn.se/all/a/{}.json"
CHECK_HOURS = 6
BACKFILL = 80              # pressmeddelanden per bolag första gången (ett par år), sedan RECENT
RECENT = 12
RATIO = (0.4, 4.0)         # substansvärde/kurs utanför det här är ett felläst tal
MAX_POINTS = 400
NEW_DAYS = 3               # så länge visas en ny mätning i översikten
OWN_YEAR = {"SVOL-B.ST"}    # brutet räkenskapsår: rapportens kvartal är inte kalenderns

# Yahoo-ticker: (bolagets namn i MFN:s adress, kortnamn)
COMPANIES = {
    "INVE-B.ST": ("investor", "Investor"),
    "INDU-C.ST": ("industrivarden", "Industrivärden"),
    "LUND-B.ST": ("lundbergforetagen", "Lundbergs"),
    "LATO-B.ST": ("latour", "Latour"),
    "KINV-B.ST": ("kinnevik", "Kinnevik"),
    "BURE.ST": ("bure-equity", "Bure"),
    "ORES.ST": ("oresund", "Öresund"),
    "CRED-A.ST": ("creades", "Creades"),
    "SVOL-B.ST": ("svolder", "Svolder"),
    "TRAC-B.ST": ("traction", "Traction"),
    "LINC.ST": ("linc", "Linc"),
    "VNV.ST": ("vnv-global", "VNV Global"),
    "NAXS.ST": ("naxs", "NAXS"),
    "FLAT-B.ST": ("flat-capital", "Flat Capital"),
}

MONTHS = {m: i + 1 for i, m in enumerate(("januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
                                          "september", "oktober", "november", "december"))}
_MON = "|".join(MONTHS)
_NUM = r"(?<![\d,.])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
_UNIT = r"(?:kr|kronor|SEK)\b\.?"
# "513 kronor per aktie", "308 (281) kr/aktie"
_PER_SHARE = re.compile(_NUM + r"\s*(?:\([^)]{0,14}\)\s*)?" + _UNIT + r"\s*(?:per\s+aktie|/\s*aktie)", re.I)
# "Substansvärde per aktie: 34,20 SEK"
_AFTER_LABEL = re.compile(r"^(?:t|n)?\s+per\s+aktie[^\d]{0,40}?" + _NUM + r"\s*(?:\([^)]{0,14}\)\s*)?" + _UNIT, re.I)
_DATE_ISO = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
_DATE_SV = re.compile(r"(?:(\d{1,2})\s+)?(" + _MON + r")(?:\s+(20\d\d))?", re.I)
_CHANGE = re.compile(r"\bmed\s+(?:cirka\s+|ca\s+)?$", re.I)
# "17 procent, motsvarande 74 kr" är en förändring, medan "3 659 535 tSEK, motsvarande 7,35 SEK" är värdet
_EQUALS = re.compile(r"(?:procent|%)\W{0,3}motsvarande\s+(?:cirka\s+|ca\s+)?$", re.I)
_PAREN = re.compile(r"\([^)]*\)")                                       # jämförelsetal: "(5.284 Mkr den 31 december 2025)"
_EFFECT = re.compile(r"påverkan|effekt", re.I)                          # "påverkan på substansvärdet om ..."
_OTHER = re.compile(r"börskurs|aktiekurs|utdelning|resultat|\bfrån\b", re.I)      # ett annat tal per aktie, eller "från X till Y"
_BREAK = re.compile(r"jämfört|\.\s+(?=[A-ZÅÄÖ])|\s[*•■▪|]\s|\s[–—]\s")          # meningen eller punkten i en lista tar slut
_QUARTER = {"första": 3, "andra": 6, "tredje": 9, "fjärde": 12, "tremånaders": 3, "sexmånaders": 6, "niomånaders": 9,
            "halvårs": 6, "bokslutskommunik": 12}
_REPORT = re.compile(r"delårs|bokslut|halvårs|kvartal|årsredovisning", re.I)


def _num(s: str) -> float:
    return float(re.sub(r"[ \u00a0\u202f]", "", s).replace(",", "."))


def _dates(text: str, pub: date, bare_month=False) -> list[tuple[int, date]]:
    """Datum i en text som (position, datum). "30 november" utan år får året före publiceringen. "september 2026" utan
    dag blir månadens sista dag, men bara med `bare_month` (rubriken): i löptext är det oftast något annat."""
    out = []
    for m in _DATE_ISO.finditer(text):
        try:
            out.append((m.start(), date(int(m[1]), int(m[2]), int(m[3]))))
        except ValueError:
            pass
    for m in _DATE_SV.finditer(text):
        day, mon, year = m[1], MONTHS[m[2].lower()], m[3]
        if not day and not (year and bare_month):
            continue                                  # bara ett månadsnamn säger inget
        y = int(year) if year else pub.year
        d_ = int(day) if day else calendar.monthrange(y, mon)[1]
        try:
            d = date(y, mon, d_)
            if not year and d > pub:
                d = date(y - 1, mon, d_)
        except ValueError:
            continue
        out.append((m.start(), d))
    return sorted(out)


def _title_date(title: str, pub: date, quarters=True):
    """Dagen ett pressmeddelande gäller, ur rubriken: sista datumet, annars kvartalet ("tredje kvartalet 2026"),
    annars senaste kvartalsslutet före publiceringen om det är en rapport. Utan `quarters` bara rubrikens datum."""
    ds = [d for _, d in _dates(title, pub, bare_month=True) if d <= pub]
    if ds:
        return ds[-1]
    if not quarters:
        return None
    low = title.lower()
    for word, mon in _QUARTER.items():
        if word in low:
            y = re.search(r"20\d\d", title)
            y = int(y[0]) if y else pub.year
            d = date(y, mon, calendar.monthrange(y, mon)[1])
            return d if d <= pub else date(y - 1, mon, calendar.monthrange(y - 1, mon)[1])
    if _REPORT.search(title):
        m = (pub.month - 1) // 3 * 3                  # senaste avslutade kvartalet
        return date(pub.year - 1, 12, 31) if m == 0 else date(pub.year, m, calendar.monthrange(pub.year, m)[1])
    return None


def parse(title: str, text: str, pub: date, quarters=True) -> list[tuple[str, float]]:
    """Mätningarna i ett pressmeddelande: [(datum, substansvärde per aktie)], äldst först. Tomt om inget säkert finns.
    `quarters=False` för bolag med brutet räkenskapsår: då gissas aldrig ett kvartalsslut."""
    doc = re.sub(r"\s+", " ", f"{title}. {text}")
    found, first = {}, True
    for m in re.finditer(r"substansvärde", doc, re.I):
        tail = doc[m.end(): m.end() + 220]
        tail = _BREAK.split(tail)[0]
        hit = _AFTER_LABEL.search(tail) or _PER_SHARE.search(tail)
        if not hit:
            continue
        was_first, first = first, False
        before = tail[:hit.start(1)]
        head = doc[max(0, m.start() - 45): m.start()]
        if _CHANGE.search(before) or _OTHER.search(before) or _EFFECT.search(head) or _EQUALS.search(before):
            continue                                  # "ökade med 13 kronor per aktie", eller börskursen i samma mening
        try:
            nav = _num(hit[1])
        except ValueError:
            continue
        # närmaste datum före talet: i meningen, eller strax före ordet ("Den 30 november 2026 var substansvärdet ...")
        ds = [d for _, d in _dates(head + doc[m.start(): m.end()] + _PAREN.sub(" ", before), pub) if d <= pub]
        asof = ds[-1] if ds else (_title_date(title, pub, quarters) if was_first else None)
        if nav > 0 and asof and asof.isoformat() not in found:
            found[asof.isoformat()] = nav
    return sorted(found.items())


def _items(slug: str, limit: int) -> list[dict]:
    """Bolagets senaste pressmeddelanden på svenska från MFN: [{"title", "text", "pub", "url"}], nyast först."""
    r = requests.get(URL.format(slug), params={"limit": limit, "lang": "sv"}, timeout=20, headers={"User-Agent": C.USER_AGENT})
    r.raise_for_status()
    out = []
    for i in r.json().get("items") or []:
        c = i.get("content") or {}
        if (i.get("properties") or {}).get("lang") not in (None, "sv"):
            continue
        body = c.get("text") or re.sub(r"<[^>]+>", " ", html.unescape(c.get("html") or ""))
        out.append({"title": c.get("title") or "", "text": body, "pub": (c.get("publish_date") or "")[:10], "url": i.get("url") or ""})
    return out


def _closes(tickers: list[str]) -> dict[str, dict[str, float]]:
    """Stängningskurser per dag tre år bakåt, {ticker: {datum: kurs}}. Ojusterade, så att rabatten blir den som gällde."""
    import yfinance as yf
    df = yf.download(tickers, period="3y", interval="1d", auto_adjust=False, progress=False, threads=True)["Close"]
    return {t: {i.date().isoformat(): float(v) for i, v in df[t].dropna().items()} for t in tickers if t in df}


def _price_on(closes: dict[str, float], day: str):
    """Stängningen den dagen, eller närmast föregående handelsdag (högst en vecka bak)."""
    for back in range(8):
        d = (date.fromisoformat(day) - timedelta(days=back)).isoformat()
        if d in closes:
            return closes[d]
    return None


def disc(price, nav):
    """Kursen mot substansvärdet i procent: negativt är rabatt, positivt premie."""
    return round((price / nav - 1) * 100, 1) if price and nav else None


def load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refresh(force=False, now=None) -> dict:
    """Hämtar nya mätningar för alla bolag om det gått CHECK_HOURS sedan sist. Returnerar hela blocket."""
    now = now or datetime.now(C.TZ)
    block = load()
    ts = block.get("ts")
    if not force and ts and now - datetime.fromisoformat(ts) < timedelta(hours=CHECK_HOURS):
        return block
    comp = block.get("companies") or {}
    fresh, failed = {}, 0
    for t, (slug, name) in COMPANIES.items():
        c = comp.get(t) or {"name": name, "points": []}
        try:
            items = _items(slug, RECENT if c["points"] else BACKFILL)
        except Exception:
            fresh[t], failed = c, failed + 1
            continue                                  # flödet svarar inte: de gamla värdena står kvar
        have = {p["date"]: p for p in c["points"]}
        for it in reversed(items):                    # äldst först, så att en rättelse skriver över
            try:
                pub = date.fromisoformat(it["pub"])
            except ValueError:
                continue
            for day, nav in parse(it["title"], it["text"], pub, quarters=t not in OWN_YEAR):
                old = have.get(day)
                if old is None or (old["nav"] != nav and it["pub"] >= old.get("pub", "")):
                    have[day] = {"date": day, "nav": nav, "pub": it["pub"], "url": it["url"]}
        # Samma värde i två pressmeddelanden samma dag med olika datum är en rättelse av datumet ("ska vara per ..."):
        # det senare datumet gäller.
        latest = {}
        for q in have.values():
            k = (q.get("pub"), q["nav"])
            if k not in latest or q["date"] > latest[k]["date"]:
                latest[k] = q
        have = {d: q for d, q in have.items()
                if latest[(q.get("pub"), q["nav"])] is q or latest[(q.get("pub"), q["nav"])].get("url") == q.get("url")}
        c["points"] = sorted(have.values(), key=lambda p: p["date"])[-MAX_POINTS:]
        c["name"] = name
        fresh[t] = c
    try:
        closes = _closes(list(COMPANIES))
    except Exception:
        closes = {}
    today = now.date().isoformat()
    for t, c in fresh.items():
        cl = closes.get(t) or {}
        keep = []
        for p in c["points"]:
            if "price" not in p and cl and p["date"] < today:        # dagens stapel är inte en stängning än
                px = _price_on(cl, p["date"])
                if px:
                    p["price"], p["disc"] = round(px, 2), disc(px, p["nav"])
                elif p["date"] < min(cl):
                    continue                          # äldre än kurshistoriken: går aldrig att pröva mot kursen
            if "price" in p and not RATIO[0] <= p["nav"] / p["price"] <= RATIO[1]:
                continue                              # orimligt mot kursen: felläst tal
            keep.append(p)
        c["points"] = keep
        if cl:
            last = max(cl)
            c["last"], c["last_date"] = round(cl[last], 2), last
    C.DATA.mkdir(parents=True, exist_ok=True)
    ts = now
    if health.report("substansvärde (MFN)", len(COMPANIES) - failed, failed, len(COMPANIES)):
        ts = now - timedelta(hours=CHECK_HOURS) + timedelta(minutes=health.RETRY_MIN)     # försök igen om en timme
    block = {"ts": ts.isoformat(timespec="minutes"), "companies": fresh}
    FILE.write_text(json.dumps(block, ensure_ascii=False, indent=1), encoding="utf-8")
    return block


def find(t: str):
    """Bolagets ticker så som den står i COMPANIES, för "INVE-B", "inve-b.st" eller "INVE-B.ST". None om okänt."""
    t = t.upper()
    return t if t in COMPANIES else t + ".ST" if t + ".ST" in COMPANIES else None


def status(t: str, price=None, block=None) -> dict:
    """Läget för ett bolag: senaste mätningen, rabatten då och mot kursen nu, och hur rabatten sett ut i historiken."""
    c = ((block or load()).get("companies") or {}).get(t) or {}
    pts = [p for p in c.get("points", []) if p.get("disc") is not None]
    if not pts:
        return {}
    p = pts[-1]
    px = price or c.get("last")
    hist = [q["disc"] for q in pts]
    return {"ticker": t, "name": c.get("name", t), "date": p["date"], "nav": p["nav"], "pub": p.get("pub"), "url": p.get("url"),
            "then": p["disc"], "price": px, "now": disc(px, p["nav"]), "age": (date.today() - date.fromisoformat(p["date"])).days,
            "n": len(hist), "mean": round(sum(hist) / len(hist), 1), "low": min(hist), "high": max(hist),
            "since": pts[0]["date"]}


def _f(v, d=1):
    return f"{v:+.{d}f}".replace(".", ",").replace("-", "−")


def text(s: dict) -> str:
    """En rad om ett bolag: "substansvärde 513 kr (2026-11-30): −6,1 % då, +5,3 % mot kursen nu 540,40 · ..."."""
    if not s:
        return ""
    nav = f"{s['nav']:g}".replace(".", ",")
    out = f"substansvärde {nav} kr ({s['date']}): {_f(s['then'])} % då"
    if s.get("now") is not None:
        out += f", {_f(s['now'])} % mot kursen nu ({s['age']} d gammalt värde)"
    if s["n"] >= 3:
        out += f" · {s['n']} mätningar sedan {s['since']}: snitt {_f(s['mean'])} %, {_f(s['low'])} till {_f(s['high'])} %"
    return out


def recent(block=None, days=NEW_DAYS, today=None) -> list[dict]:
    """Bolag vars senaste mätning publicerades de senaste dagarna, nyast först."""
    block = block or load()
    cut = ((today or date.today()) - timedelta(days=days)).isoformat()
    rows = [status(t, block=block) for t in block.get("companies") or {}]
    return sorted((s for s in rows if s and (s.get("pub") or "") >= cut), key=lambda s: s["pub"], reverse=True)

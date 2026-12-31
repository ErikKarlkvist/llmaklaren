"""Gratis datakällor: Yahoo (kurser), RSS (pressmeddelanden/nyheter), FI (insynshandel)."""
import csv
import io
import re
from datetime import date, datetime, timedelta

import feedparser
import pandas as pd
import requests
import yfinance as yf

from . import config as C


def _download(tickers, period, interval, threads=True) -> dict[str, pd.DataFrame]:
    raw = yf.download(list(tickers), period=period, interval=interval, progress=False,
                      group_by="ticker", auto_adjust=False, threads=threads)
    out = {}
    for t in tickers:
        try:
            df = raw[t].dropna(subset=["Close"])
        except KeyError:
            continue
        if not df.empty:
            df.index = df.index.tz_convert(C.TZ)
            out[t] = df
    return out


def fetch_bars(tickers, period="7d", interval="15m") -> dict[str, pd.DataFrame]:
    """15-minutersstaplar per ticker. Det som faller bort i den parallella hämtningen (på en ny maskin låser
    yfinance ibland sin egen cache: "database is locked") hämtas en gång till, en i taget."""
    tickers = list(tickers)
    out = _download(tickers, period, interval)
    missing = [t for t in tickers if t not in out]
    if missing and len(missing) < len(tickers):
        out.update(_download(missing, period, interval, threads=False))
    return out


def live_tickers(bars: dict[str, pd.DataFrame], now=None) -> set[str]:
    """Aktier och index vars senaste stapel är från idag. Före dagens första stapel ger Yahoo gårdagens stängning."""
    today = (now or datetime.now(C.TZ)).date()
    return {t for t, df in bars.items() if len(df) and df.index[-1].date() == today}


def clock() -> datetime:
    return datetime.now(C.TZ)


def frozen(bars: dict[str, pd.DataFrame], live: set[str], open_mkts, now=None) -> tuple[set[str], dict[str, str]]:
    """Kurser som stannat fast börsen är öppen: Yahoos Stockholmskurser stod stilla från kl. 13 den 23 december 2026.
    En börs räknas som frusen när mer än hälften av dess aktier har en senaste stapel äldre än FROZEN_MIN, så att en
    enskild aktie utan avslut inte räknas. Då faller de aktier bort som själva är gamla. Index bedöms för sig.
    Ger tickers som inte duger till fyllning, och klockslaget för den senaste gamla stapeln per börs."""
    now = now or clock()
    limit = now - timedelta(minutes=C.FROZEN_MIN)
    out, since = set(), {}
    for m in open_mkts:
        mine = [t for t in live if C.market_of(t) == m]
        stocks = [t for t in mine if not t.startswith("^")]
        old = {t for t in stocks if bars[t].index[-1] < limit}
        if len(old) * 2 > len(stocks):
            out |= old
            since[m] = max(bars[t].index[-1] for t in old).strftime("%H:%M")
        out |= {t for t in mine if t.startswith("^") and bars[t].index[-1] < limit}
    return out, since


def capped_volume(today: pd.DataFrame, prev: pd.DataFrame, k: float | None = None):
    """Volymen per stapel, kapad vid `k` gånger aktiens normala stapel vid samma klockslag (medianen över tidigare dagar).
    Yahoos servrar är inte överens om enstaka staplar: en del räknar in en blockaffär på en miljon aktier, andra inte
    (uppmätt 2026-12-02 från GitHub). En enda sådan stapel ska inte se ut som tre gånger normal volym hela dagen.
    Öppning och stängning har egna, högre medianer, så de kapas inte i onödan."""
    k = k or C.VOL_BAR_CAP
    cap = prev["Volume"].groupby(prev.index.time).median() * k
    cap = cap[cap > 0]

    def clip(df):
        upper = pd.Series(df.index.time, index=df.index).map(cap)       # klockslag utan historik: ingen kapning
        return df["Volume"].clip(upper=upper)
    return clip(today), clip(prev)


def signals(bars: dict[str, pd.DataFrame], benches: dict[str, pd.DataFrame]) -> list[dict]:
    """Dagens nyckeltal per aktie, beräknat på 15-minutersstaplar. Relativ rörelse mäts mot aktiens eget index."""
    bench_chg = {m: day_change(df) if df is not None and not df.empty else 0.0 for m, df in benches.items()}
    bench_t5 = {m: trend5(df) if df is not None and not df.empty else None for m, df in benches.items()}
    rows = []
    for t, df in bars.items():
        mkt = C.market_of(t)
        today = df[df.index.date == df.index[-1].date()]
        prev = df[df.index.date < df.index[-1].date()]
        if today.empty or prev.empty:
            continue
        last = float(today["Close"].iloc[-1])
        prev_close = float(prev["Close"].iloc[-1])
        chg = last / prev_close - 1
        vwap = float((today["Close"] * today["Volume"]).sum() / max(today["Volume"].sum(), 1))
        if not vwap > 0:  # ingen volym ännu (t.ex. första baren i New York)
            vwap = last
        # normal volym fram till samma klockslag tidigare dagar, med jättestaplar kapade (se capped_volume)
        n = len(today)
        past_days = [g for _, g in prev.groupby(prev.index.date)]
        tv, pv = capped_volume(today, prev)
        past_vol = [pv[g.index].iloc[:n].sum() for g in past_days if len(g) >= n]
        vol_ratio = float(tv.sum() / (sum(past_vol) / len(past_vol))) if past_vol and sum(past_vol) else None
        t5, b5 = trend5(df), bench_t5.get(mkt)
        rows.append({
            "ticker": t, "market": mkt, "currency": C.MARKETS[mkt]["currency"],
            "last": round(last, 2), "chg": round(chg, 4), "rel": round(chg - bench_chg.get(mkt, 0.0), 4),
            "vwap": round(vwap, 2), "vs_vwap": round(last / vwap - 1, 4),
            "vol_ratio": round(vol_ratio, 2) if vol_ratio else None,
            "trend5": round(t5, 4) if t5 is not None else None,
            "rel5": round(t5 - b5, 4) if t5 is not None and b5 is not None else None,   # 5 dagar mot index (köpregel 3)
            "high": round(float(today["High"].max()), 2), "low": round(float(today["Low"].min()), 2),
            "bar_time": today.index[-1].strftime("%Y-%m-%d %H:%M"),
        })
    return rows


def day_stats(df: pd.DataFrame) -> dict | None:
    """Dagens läge för en aktie, till villkorade köp (bot/conds.py): senaste kurs, rörelsen mot gårdagens stängning
    och kursen mot dagens VWAP, räknat som i `signals`. Index har ingen volym hos Yahoo, så där är VWAP kursen själv."""
    today = df[df.index.date == df.index[-1].date()]
    prev = df[df.index.date < df.index[-1].date()]
    if today.empty or prev.empty:
        return None
    last = float(today["Close"].iloc[-1])
    vwap = float((today["Close"] * today["Volume"]).sum() / max(today["Volume"].sum(), 1))
    if not vwap > 0:
        vwap = last
    return {"last": last, "chg": last / float(prev["Close"].iloc[-1]) - 1, "vs_vwap": last / vwap - 1}


def trend5(df: pd.DataFrame) -> float | None:
    """Rörelsen sedan stängningen fem handelsdagar före dagens."""
    prev = df[df.index.date < df.index[-1].date()]
    closes = [float(g["Close"].iloc[-1]) for _, g in prev.groupby(prev.index.date)]
    return float(df["Close"].iloc[-1]) / closes[-5] - 1 if len(closes) >= 5 else None


def day_change(df: pd.DataFrame) -> float:
    today = df[df.index.date == df.index[-1].date()]
    prev = df[df.index.date < df.index[-1].date()]
    if today.empty or prev.empty:
        return 0.0
    return float(today["Close"].iloc[-1] / prev["Close"].iloc[-1] - 1)


def fetch_news() -> list[dict]:
    items = []
    for src, url in C.NEWS_FEEDS.items():
        try:
            r = requests.get(url, timeout=15, headers={"User-Agent": C.USER_AGENT})
            for e in feedparser.parse(r.content).entries:
                items.append({"source": src, "title": e.get("title", "").strip(),
                              "link": e.get("link", ""), "published": e.get("published", "")})
        except Exception as ex:  # en trasig källa ska inte stoppa resten
            items.append({"source": src, "title": f"FEL: {ex}", "link": "", "published": ""})
    return items


def fetch_ticker_news(ticker: str, days: int = 2) -> list[dict]:
    """Yahoos rubriker för en enskild aktie, även en som inte bevakas (fungerar också för .ST). Bara de senaste dagarna."""
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"
    r = requests.get(url, timeout=15, headers={"User-Agent": C.USER_AGENT})
    cutoff = (datetime.utcnow() - timedelta(days=days)).timetuple()
    out = []
    for e in feedparser.parse(r.content).entries:
        when = e.get("published_parsed")
        if e.get("link") and (when is None or when >= cutoff):
            out.append({"source": "Yahoo", "title": e.get("title", "").strip(), "link": e["link"],
                        "published": e.get("published", "")})
    return out


def mfn_slug(link: str) -> str:
    """Bolaget i en MFN-länk: https://mfn.se/a/atlas-copco/... -> "atlas copco". Rubriken saknar ofta bolagsnamnet
    ("Delårsrapport Q2 2026/27"), men länken har det alltid."""
    m = re.search(r"mfn\.se/(?:cis/)?a/([^/]+)/", link or "")
    return m.group(1).replace("-", " ") if m else ""


def _has_word(words, text) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(w.strip()) + r"(?!\w)", text) for w in words)


def fetch_company_releases(words, days: int = 2) -> list[dict]:
    """Ett bolags pressmeddelanden på MFN de senaste dagarna (sökflödet), även för bolag som inte bevakas.
    Sökningen går i hela texten, så bara träffar där bolaget står i länken eller rubriken behålls."""
    words = [w.strip().lower() for w in words if w.strip()]
    r = requests.get(C.NEWS_FEEDS["MFN"], params={"query": words[0]}, timeout=15, headers={"User-Agent": C.USER_AGENT})
    cutoff = (datetime.utcnow() - timedelta(days=days)).timetuple()
    out = []
    for e in feedparser.parse(r.content).entries:
        when, link, title = e.get("published_parsed"), e.get("link", ""), e.get("title", "").strip()
        if link and (when is None or when >= cutoff) and (mfn_slug(link) in words or _has_word(words, title.lower())):
            out.append({"source": "MFN", "title": title, "link": link, "published": e.get("published", "")})
    return out


def fetch_premarket(tickers, now=None) -> dict[str, dict]:
    """Förhandelskurs för amerikanska aktier (Yahoo, 04:00–09:30 i New York): senaste kurs idag före öppning och
    rörelsen mot gårdagens stängning. Tom när förhandeln inte börjat eller börsen redan öppnat."""
    tickers = sorted(set(tickers))
    if not tickers:
        return {}
    raw = yf.download(tickers, period="5d", interval="15m", prepost=True, progress=False, group_by="ticker",
                      auto_adjust=False, threads=False)
    return premarket_from({t: raw[t] for t in tickers if t in raw.columns.get_level_values(0)}, now)


def premarket_from(frames: dict, now=None) -> dict[str, dict]:
    ny = C.MARKETS["US"]["tz"]
    today = (now or datetime.now(ny)).astimezone(ny).date()
    opens, closes = C.MARKETS["US"]["open"], C.MARKETS["US"]["close"]
    out = {}
    for t, df in frames.items():
        df = df.dropna(subset=["Close"])
        if df.empty:
            continue
        idx = df.index.tz_convert(ny)
        regular = (idx.time >= opens) & (idx.time < closes)
        prev = df[regular & (idx.date < today)]
        pre = df[(idx.date == today) & (idx.time < opens)]
        if prev.empty or pre.empty or (regular & (idx.date == today)).any():
            continue
        px, ref = float(pre["Close"].iloc[-1]), float(prev["Close"].iloc[-1])
        out[t] = {"price": round(px, 2), "chg": round(px / ref - 1, 4),
                  "ts": pre.index[-1].tz_convert(C.TZ).strftime("%Y-%m-%d %H:%M")}
    return out


def is_subject(words, title: str) -> bool:
    """Är bolaget huvudperson i rubriken? Det ska stå bland de första NEWS_SUBJECT_WORDS orden ("Tesla stock rises",
    "Why Tesla shares…"). "Nio slides as Citi cuts target on Tesla threat" handlar om Nio och nämner bara Tesla."""
    head = " ".join(title.lower().split()[:C.NEWS_SUBJECT_WORDS])
    return _has_word(words, head)


def match_news(news: list[dict]) -> list[dict]:
    out = []
    for n in news:
        title = n["title"].lower()
        slug = mfn_slug(n["link"]) if n["source"] == "MFN" else ""
        # amerikanska bolag matchas bara mot Yahoo, svenska bara mot de nordiska flödena
        wl = C.WATCHLIST_US if n["source"] == "Yahoo" else C.WATCHLIST_SE
        for t, words in wl.items():
            # MFN: bolaget står i länken även när rubriken bara säger "Delårsrapport Q2"
            if _has_word(C.NEWS_EXCLUDE.get(t, []), title):
                continue
            by_slug = bool(slug and slug in [w.strip() for w in words])
            if by_slug or _has_word(words, title):
                out.append({**n, "ticker": t, "subject": by_slug or is_subject(words, title)})
    return out


def _num(raw) -> float:
    return float((raw or "0").replace(",", ".").replace("\xa0", "").replace(" ", ""))


def parse_insider(content: bytes) -> list[dict]:
    """FI:s CSV-export till poster. `reporter` är den anmälningsskyldige när affären gjorts av en närstående (ofta ett
    bolag, t.ex. Investor för en styrelseledamot i EQT), annars tom: då har personen handlat själv."""
    out = []
    for row in csv.DictReader(io.StringIO(content.decode("utf-16")), delimiter=";"):
        try:
            vol, price = _num(row.get("Volym")), _num(row.get("Pris"))
        except ValueError:
            continue
        related = (row.get("Närstående") or "").strip().lower() == "ja"
        out.append({
            "published": iso_date(row.get("Publiceringsdatum", "")), "issuer": row.get("Emittent", ""),
            "person": row.get("Person i ledande ställning", ""), "role": (row.get("Befattning") or "").replace("\xa0", " "),
            "reporter": (row.get("Anmälningsskyldig") or "").strip() if related else "",
            "type": row.get("Karaktär", ""), "volume": vol, "price": price, "currency": row.get("Valuta", ""),
            "value": round(vol * price), "status": row.get("Status", ""),
            "traded": iso_date(row.get("Transaktionsdatum") or "")[:10],
        })
    return out


def fetch_insider(days_back: int = 2) -> list[dict]:
    d = (date.today() - timedelta(days=days_back)).isoformat()
    r = requests.get(C.FI_INSIDER_URL.format(date=d), timeout=60, headers={"User-Agent": C.USER_AGENT})
    r.raise_for_status()
    return parse_insider(r.content)


def fetch_insider_person(name: str) -> list[dict]:
    """Alla poster i FI:s register för en person i ledande ställning (flera år bakåt), nyaste först."""
    r = requests.get(C.FI_INSIDER_SEARCH, timeout=60, headers={"User-Agent": C.USER_AGENT},
                     params={"SearchFunctionType": "Insyn", "PersonILedandeStällningNamn": name, "button": "export"})
    r.raise_for_status()
    return sorted(parse_insider(r.content), key=lambda x: x["published"], reverse=True)


def insider_void(r) -> bool:
    """Poster som inte längre gäller: makulerade, och "Reviderad" som FI sätter på en post som ersatts av en rättelse
    (SECU-B 2026-12-17: ett förvärv på 4,5 MSEK rättades till en avyttring 1,5 timme senare)."""
    s = (r.get("status") or "").lower()
    return "makulerad" in s or "reviderad" in s


def insider_who(e) -> str:
    """"Marcus Wallenberg (Styrelseledamot), via närstående Investor Aktiebolag": vem som står bakom ett nettoköp."""
    who = f"{e['person']} ({e['role']})" if e.get("person") else e["role"]
    via = e.get("via") or []
    if via:
        who += f", {'delvis ' if e.get('own') else ''}via närstående {' och '.join(via)}"
    return who


def match_insider(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        name = r["issuer"].lower()
        for t, words in C.WATCHLIST.items():
            if any(re.search(r"(?<!\w)" + re.escape(w.strip()) + r"(?!\w)", name) for w in words):
                out.append({**r, "ticker": t})
    return out


def insider_internal(rows: list[dict]) -> dict[int, str]:
    """Köp där en annan insynsperson i samma bolag sålt för samma belopp samma dag: aktierna har bytt ägare inom kretsen,
    och ingen har köpt över börsen (Vimian 2026-12-21: 11,0 MSEK från en i ledningen till en styrelseledamot).
    Ger {radens plats i `rows`: säljaren}. Dagen är affärsdagen, eftersom de två ofta anmäler olika dagar. Saknar någon
    av posterna den (rader ur databasen) jämförs anmälningsdagen. Delavslut räknas både var för sig och hopslagna."""
    def side(r, word):
        return word in r["type"].lower() and (r["value"] or 0) > 0 and not insider_void(r)

    def same(a, b):
        ta, tb = a.get("traded"), b.get("traded")
        return a["ticker"] == b["ticker"] and a["currency"] == b["currency"] and (
            ta == tb if ta and tb else a["published"][:10] == b["published"][:10])
    sales = [r for r in rows if side(r, "avyttring")]
    out = {}
    for i, b in enumerate(rows):
        if not side(b, "förvärv"):
            continue
        bought = (b["value"], sum(r["value"] for r in rows if side(r, "förvärv") and r["person"] == b["person"] and same(b, r)))
        sold: dict[str, list] = {}
        for s in sales:
            if s["person"] != b["person"] and same(b, s):
                sold.setdefault(s["person"], []).append(s["value"])
        for who, vals in sold.items():
            if any(abs(v / k - 1) <= C.INSIDER_INTERNAL_BAND for v in (*vals, sum(vals)) for k in bought):
                out[i] = who
                break
    return out


def insider_clean(rows: list[dict], prices: dict, fx: dict) -> list[dict]:
    """Varje insynspost räknas om till SEK (`value_sek`, None när valutan saknar kurs) och får en flagga:
    "osäker" när priset i SEK ligger mer än INSIDER_PRICE_BAND från aktiens kurs (fel bolag som SKF Vertevo på SKF-B,
    räntepapper, poster där pris = volym), och "program" när minst INSIDER_PROGRAM_MIN personer förvärvat samma dag
    till exakt samma pris (aktieprogram, inte fria köp över börsen). Utan kurs på aktien går priset inte att pröva.
    "intern" är ett köp där en annan insynsperson sålt lika mycket samma dag (`seller`, se insider_internal)."""
    internal = insider_internal(rows)
    rate = {"SEK": 1.0, **{k: v for k, v in (fx or {}).items() if v}}
    same: dict[tuple, set] = {}
    for r in rows:
        if "förvärv" in r["type"].lower():
            same.setdefault((r["ticker"], r["published"][:10], r["price"]), set()).add(r["person"])
    out = []
    for i, r in enumerate(rows):
        k = rate.get((r.get("currency") or "SEK").upper())
        px = prices.get(r["ticker"])
        if px and C.market_of(r["ticker"]) == "US":
            px = px * rate["USD"] if "USD" in rate else None
        flag = ""
        if k is None or r["price"] <= 0:
            flag = "osäker"
        elif px and abs(r["price"] * k / px - 1) > C.INSIDER_PRICE_BAND:
            flag = "osäker"
        elif len(same.get((r["ticker"], r["published"][:10], r["price"]), ())) >= C.INSIDER_PROGRAM_MIN:
            flag = "program"
        elif i in internal:
            flag = "intern"
        out.append({**r, "value_sek": round(r["value"] * k) if k is not None else None, "flag": flag,
                    **({"seller": internal[i]} if flag == "intern" else {})})
    return out


def insider_net_buys(rows: list[dict]) -> list[dict]:
    """Nettoköp per aktie och person: förvärv minus avyttringar i postens valuta (`value`). Någon som köper och säljer
    lika mycket samma dag (växling mellan egna depåer, lösen av derivat) har inte ökat sitt innehav. Rader från
    insider_clean ger också `value_sek` (None om valutan saknar kurs), och flaggan följer med: "osäker" om någon av
    personens poster är osäker, annars "program" om någon är det. Makulerade och reviderade poster räknas inte.
    `via` är de närstående som köpt åt personen och `own` om personen också köpt själv (se insider_who). `last` är
    dagen för det senaste köpet. Interna köp blir en egen rad (`flag` "intern", `sellers`), så att de varken blåser upp
    eller döljer det personen köpt över börsen samma dagar."""
    net: dict[tuple, dict] = {}
    for r in rows:
        typ = r["type"].lower()
        sign = 1 if "förvärv" in typ else -1 if "avyttring" in typ else 0
        if not sign or insider_void(r):
            continue
        intern = r.get("flag") == "intern"
        e = net.setdefault((r["ticker"], r["person"], r["currency"], intern),
                           {"ticker": r["ticker"], "person": r["person"], "role": r["role"], "currency": r["currency"],
                            "value": 0, "value_sek": 0, "flag": "", "first": r["published"][:10], "last": "", "via": [], "own": False,
                            **({"sellers": []} if intern else {})})
        e["value"] += sign * r["value"]
        if sign > 0:                                    # vem köpte: personen själv eller en närstående (bolag)
            rep = r.get("reporter") or ""
            e["own"] = e["own"] or not rep
            e["last"] = max(e["last"], r.get("traded") or r["published"][:10])
            if intern and r["seller"] not in e["sellers"]:
                e["sellers"].append(r["seller"])
            if rep and rep not in e["via"]:
                e["via"].append(rep)
        sek = r.get("value_sek", r["value"] if r["currency"] == "SEK" else None)
        e["value_sek"] = None if sek is None or e["value_sek"] is None else e["value_sek"] + sign * sek
        e["first"] = min(e["first"], r["published"][:10])
        f = r.get("flag", "")
        if f == "osäker" or (f in ("program", "intern") and not e["flag"]):
            e["flag"] = f
    return [e for e in net.values() if e["value"] > 0]


def insider_clusters(rows: list[dict]) -> list[dict]:
    """Bolag där minst INSIDER_CLUSTER_MIN personer köpt netto. `rows` är städade poster för de senaste
    INSIDER_CLUSTER_DAYS dagarna. En person med någon osäker post eller programpost räknas inte alls, så att en
    bortfiltrerad försäljning inte gör en nettosäljare till köpare. Ett internt köp räknas inte, men personens övriga
    köp gör det."""
    flagged = {(r["ticker"], r["person"]) for r in rows if r.get("flag") and r["flag"] != "intern"}
    by: dict[str, list] = {}
    for e in insider_net_buys([r for r in rows if r.get("flag") != "intern" and (r["ticker"], r["person"]) not in flagged]):
        if e["value_sek"] is not None:
            by.setdefault(e["ticker"], []).append(e)
    return [{"ticker": t, "persons": len(es), "value": sum(e["value_sek"] for e in es), "first": min(e["first"] for e in es)}
            for t, es in by.items() if len(es) >= C.INSIDER_CLUSTER_MIN]


def iso_date(s: str) -> str:
    """FI:s datum till ISO ("2026-12-07 09:30:00"). Klarar redan ISO, "07/12/2026 09:30:00" och "07.12.2026"."""
    m = re.match(r"\s*(\d{1,2})[./](\d{1,2})[./](\d{4})(.*)", s or "")
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}{m[4]}" if m else (s or "")

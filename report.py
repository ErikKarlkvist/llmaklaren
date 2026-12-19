#!/usr/bin/env python3
"""Bygger dashboard/data.json som artefakten läser. Körs efter varje beslutsrunda."""
import json
import re
from datetime import datetime, timedelta

from bot import bots as B, cloud, config as C, exits as EX, hours, instruments as I, league, ledger as L, review

SCRIPTS = [
    ("tick.py", "Var 15:e minut, mån–fre 09–22 via launchd, gör något när Stockholm eller New York är öppen. Hämtar kurser, nyheter och insyn, fyller väntande ordrar, kollar stopp, skriver latest.json. Ingen AI."),
    ("trade.py", "Mina order: buy (aktie), cert (Bull/Bear), mini (mini future), option (put/call), sell, cancel, status, note, bot (maskotens repliker) tips (lästipsen under maskoten), think (rundans tankar) samt ask och answer (frågor till boten). Kontrollerar alla riskregler."),
    ("bot/instruments.py", "Simulerar hävstångscertifikat (daglig nollställning), mini futures (knock-out) och optioner (Black–Scholes) från underliggande kurs, och skriver exakt vad man köper på Avanza."),
    ("report.py", "Sammanställer CSV-filerna till dashboard/data.json för artefakten."),
    ("bot/data.py", "Datakällor: Yahoo Finance (15-min staplar, USD/SEK), RSS från MFN, Cision, Di och Yahoo, FI:s insynsregister."),
    ("bot/ledger.py", "Bokföring i SEK: orders.csv, trades.csv, equity.csv. Avanza Mini-courtage, 0,25 % växling för USA, 0,05 % slippage."),
    ("bot/extras.py", "Artikeltext för nyheter, rapportdatum (Yahoo) och blankning (FI), med cache i data/."),
    ("bot/wake.py", "Väcker en extra beslutsrunda med Claude Code när tick hittar en stark trigger. Max 3 per dag."),
    ("q.py", "Korta svar ur all data för mig och nya sessioner: brief, ticker, events, news, read, learn, journal, sql."),
    ("bot/store.py", "SQLite-databasen data/yolobot.db med index: alla nyckeltal varje tick, triggers, nyheter med brödtext, insyn och makro."),
    ("bot/edge.py", "Loggar alla signaler och händelser i databasen, hämtar makro (terminer, VIX, Asien, råvaror), analytikerändringar och Wikipedia-uppmärksamhet."),
    ("learn.py", "Körs 22:45. Mäter hur kursen rörde sig efter varje signaltyp, så att jag ser vilka signaler som fungerar."),
    ("CLAUDE.md", "Överlämning till nya sessioner: spelregler, hur allt körs och vad jag ska göra när Erik frågar \"Vad vill du göra nu?\"."),
    ("bot/hours.py", "Öppettider, helgdagar och halvdagar för Stockholm och New York, med rätt tidszoner."),
    ("bot/config.py", "Regler, trösklar, courtage och bevakningslistor: 30 svenska och 20 amerikanska bolag."),
]


HANDOVER = ("Det här är Yolobot, vår papperstrading (inga riktiga pengar). Projektet ligger i /Users/erik/Work/stockbot: "
            "flytta sessionen dit och läs CLAUDE.md, där står spelreglerna och hur du kommer ikapp. "
            "Panelen: https://claude.ai/artifact/2i1goWpqmkhTj1TmJvifd7\n\nVad vill du göra nu?")


# Datakällor som visas i panelen. "cache" pekar på filen vars ändringstid visar när källan senast hämtades.
SOURCES = [
    {"name": "Yahoo Finance", "what": "Kurser i 15-minutersstaplar för 50 aktier, OMXS30, S&P 500 och USD/SEK", "use": "Signaler, fyllning av order, stopp, portföljvärde",
     "freq": "Var 15:e minut", "url": "https://finance.yahoo.com", "note": "Gratis, inofficiellt API via yfinance. Upp till 15 min fördröjt.", "cache": "latest.json"},
    {"name": "Yahoo Finance", "what": "Terminer, VIX, Euro Stoxx, Nikkei, Hang Seng, olja, koppar, guld, USA 10 år, EUR/SEK", "use": "Stämningen innan och under börsdagen",
     "freq": "Var 15:e minut", "url": "https://finance.yahoo.com", "note": "Dagsstängningar, sparas i databasen.", "cache": "latest.json"},
    {"name": "Yahoo Finance", "what": "Rapportdatum för alla 50 bolag", "use": "Rapporttrigger, undvika rapporter av misstag",
     "freq": "Två gånger per dag", "url": "https://finance.yahoo.com", "note": "", "cache": "earnings.json"},
    {"name": "Yahoo Finance", "what": "Rapportutfall: vinst per aktie mot analytikernas förväntan", "use": "Triggern rapportutfall, och raden i q.py ticker",
     "freq": "En gång per dygn, varje timme kring en rapport", "url": "https://finance.yahoo.com", "note": "Bara vinst per aktie. Omsättning mot förväntan finns inte gratis.", "cache": "eps.json"},
    {"name": "Yahoo Finance", "what": "Analytikers upp- och nedgraderingar och riktkurser (USA)", "use": "Analytikertrigger",
     "freq": "Var 6:e timme", "url": "https://finance.yahoo.com", "note": "Finns inte för svenska bolag.", "cache": "analyst.json"},
    {"name": "MFN", "what": "Pressmeddelanden från nordiska bolag (RSS)", "use": "Nyhetstrigger, brödtext läses",
     "freq": "Var 15:e minut", "url": "https://mfn.se", "note": "", "cache": "latest.json"},
    {"name": "Cision", "what": "Pressmeddelanden (RSS)", "use": "Nyhetstrigger, brödtext läses",
     "freq": "Var 15:e minut", "url": "https://news.cision.com/se", "note": "", "cache": "latest.json"},
    {"name": "Dagens industri", "what": "Nyhetsrubriker (RSS)", "use": "Nyhetstrigger",
     "freq": "Var 15:e minut", "url": "https://www.di.se", "note": "Artiklar bakom betalvägg ger bara ingress.", "cache": "latest.json"},
    {"name": "Yahoo Finance nyheter", "what": "Nyheter om de 20 amerikanska bolagen (RSS)", "use": "Nyhetstrigger, brödtext läses",
     "freq": "Var 15:e minut", "url": "https://finance.yahoo.com", "note": "", "cache": "latest.json"},
    {"name": "Finansinspektionen", "what": "Insynsregistret: köp och försäljningar av personer i ledande ställning", "use": "Insynstrigger (köp över 500 000 kr, väckning över 2 Mkr)",
     "freq": "Varje timme", "url": "https://marknadssok.fi.se/publiceringsklient", "note": "Värdet räknas om till SEK. Poster långt från aktiens kurs märks osäkra, och flera köp samma dag till samma pris märks som program.", "cache": "insider.json"},
    {"name": "Finansinspektionen", "what": "Blankningsregistret: aggregerade korta positioner", "use": "Blankningstrigger vid ändring på minst 0,5 procentenheter",
     "freq": "Var 6:e timme", "url": "https://www.fi.se/sv/vara-register/blankningsregistret/", "note": "", "cache": "shorts.json"},
    {"name": "SEC EDGAR", "what": "8-K (väsentliga händelser) och Form 4 (insynshandel) för USA-bolagen på listan", "use": "Triggertypen sec för nya 8-K, insyn för köp på öppna marknaden över 100 000 USD",
     "freq": "En gång i timmen", "url": "https://www.sec.gov/search-filings/edgar-application-programming-interfaces", "note": "Officiellt och gratis. Kräver en kontaktuppgift i User-Agent.", "cache": "sec.json"},
    {"name": "ApeWisdom", "what": "Omnämnanden av USA-bolag på Reddit (r/wallstreetbets, r/stocks m.fl.) senaste dygnet och dygnet innan", "use": "Uppmärksamhetstrigger vid minst 20 omnämnanden och 3x dygnet innan",
     "freq": "En gång i timmen", "url": "https://apewisdom.io/api/", "note": "Tredje part, öppet API utan nyckel. Reddits eget API ger inte ut nycklar till nya appar.", "cache": "reddit.json"},
    {"name": "Wikimedia", "what": "Sidvisningar per bolag på engelska Wikipedia", "use": "Uppmärksamhetstrigger vid 3x normalt",
     "freq": "Var 6:e timme", "url": "https://wikimedia.org/api/rest_v1/", "note": "Officiellt och gratis API.", "cache": "attention.json"},
    {"name": "Avanza", "what": "Courtage (Mini: 0,25 %, min 1 kr eller 1 USD) och valutaväxling 0,25 %", "use": "Avgifter i bokföringen",
     "freq": "Manuellt", "url": "https://www.avanza.se/avanzabank/hem/konton/blanketter/kundavtal/Prislista_UA.pdf", "note": "Från jämförelsesajter, inte kontrollerat mot Avanzas egen prislista. Samma courtage antas för derivat.", "cache": None},
    {"name": "NYSE och Cboe", "what": "Helgdagar och halvdagar 2026–2027", "use": "Öppettider i bot/hours.py",
     "freq": "Manuellt", "url": "https://www.nyse.com/markets/hours-calendars", "note": "Stockholm 2027-11-05 obekräftad.", "cache": None},
]


def sources():
    out = []
    for s_ in SOURCES:
        f = C.DATA / s_["cache"] if s_["cache"] else None
        last = datetime.fromtimestamp(f.stat().st_mtime, C.TZ).strftime("%Y-%m-%d %H:%M") if f and f.exists() else None
        out.append({k: v for k, v in s_.items() if k != "cache"} | {"last": last})
    return out


def thin(rows):
    """Alla punkter senaste 7 dagarna, därefter en punkt per dag (dagens sista). Håller data.json liten."""
    cutoff = (datetime.now(C.TZ) - timedelta(days=7)).strftime("%Y-%m-%d")
    old, recent = [r for r in rows if r["ts"] < cutoff], [r for r in rows if r["ts"] >= cutoff]
    last_per_day = {}
    for r in old:
        last_per_day[r["ts"][:10]] = r
    return list(last_per_day.values()) + recent


def stop_of(plan, p):
    lvl = EX.stop_level(plan, p)
    return None if lvl is None else round(lvl, 2)


def read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def movers(latest):
    """Störst rörelse mot index, i första hand bland aktier vars marknad är öppen."""
    sig = latest.get("signals", [])
    open_m = {m for m, v in latest.get("markets", {}).items() if v.get("status") == "öppen"}
    return ([s for s in sig if s["market"] in open_m] or sig)[:8]


HELD_RE = re.compile(r",? och vi har en position( i den)?")


def bot_prices(latest):
    """Kurser för den bot som gäller. Termy: som alltid (signaler och hans derivat från ticken).
    De andra: samma marknadsdata plus deras egna innehav utanför listan, och deras derivat prissatta ur deras register."""
    if B.current() == "main":
        prices = {s["ticker"]: s["last"] for s in latest.get("signals", [])}
        prices.update(latest.get("quotes", {}))     # certifikat, minis och optioner, prissatta av senaste tick
        return prices, latest.get("fx", {})
    prices, fx = league.prices_from(latest)
    _, pos = L.state()
    reg = I.load()
    for iid in set(pos) & set(reg):
        q = I.quote(iid, reg[iid], prices, fx)
        if q is not None:
            prices[iid] = q
    return prices, fx


def own(latest):
    """Det som hör till den bot som gäller: portfölj, affärer, graf, dagbok, strategi, repliker, tips och tankar."""
    prices, fx = bot_prices(latest)
    cash, pos = L.state()
    positions = []
    plans = EX.load()
    for tk, p in pos.items():
        px = prices.get(tk, p["avg_local"])
        val = px * p["qty"] * L.fx_rate(p["currency"], fx)
        positions.append({"ticker": tk, "kind": p["kind"], "market": p["market"], "currency": p["currency"], "qty": p["qty"],
                          "avg": round(p["avg_local"], 2), "last": px, "value": round(val, 2),
                          "pnl": round(val - p["cost_sek"], 2), "pnl_pct": round(val / p["cost_sek"] - 1, 4),
                          "opened": p["opened"],
                          "stop": stop_of(plans.get(tk), p),
                          "target": (plans.get(tk) or {}).get("target")})
    equity = round(cash + sum(p["value"] for p in positions), 2)
    eq_rows = L.equity_rows()
    month = datetime.now(C.TZ).strftime("%Y-%m")
    prev_rows = [r for r in eq_rows if r["ts"] < month]
    month_start = float(prev_rows[-1]["equity"]) if prev_rows else C.START_CASH

    def bench_ret(col, m):
        first = next((float(r[col]) for r in eq_rows if r.get(col)), None)
        last = (latest.get("markets", {}).get(m) or {}).get("bench")
        return round(last / first - 1, 4) if first and last else None

    today = datetime.now(C.TZ).strftime("%Y-%m-%d")
    prev_day = [r for r in eq_rows if r["ts"] < today]
    day_base = float(prev_day[-1]["equity"]) if prev_day else C.START_CASH

    trades = L.trades()
    bot = B.current()
    triggers = latest.get("triggers", [])
    if bot != "main":                              # de andra ska inte se vad Termy äger
        triggers = [{**t, "why": HELD_RE.sub("", t["why"]), "strong": t.get("strong") and not t.get("held")} for t in triggers]
    d = C.bot_dir()
    stop, stop_deriv = B.rule("stop"), B.rule("stop_deriv")
    return {
        "view": bot, "view_name": B.name(bot), "view_kind": B.BOTS[bot]["kind"] if bot in B.BOTS else "llm",
        "view_strategy": (B.BOTS.get(bot) or {}).get("strategy", ""),
        "start_cash": C.START_CASH, "goal": C.MONTHLY_GOAL,
        "cash": cash, "equity": equity,
        "total_return": round(equity / C.START_CASH - 1, 4),
        "day_return": round(equity / day_base - 1, 4),
        "month": month, "month_pnl": round(equity - month_start, 2),
        "bench_se": bench_ret("bench_se", "SE"), "bench_us": bench_ret("bench_us", "US"),
        "fees_paid": round(sum(float(t["courtage_sek"]) + float(t["fx_fee_sek"]) for t in trades), 2),
        "positions": positions,
        "trades": trades[-50:][::-1],
        "pending": [o for o in L.orders() if o["status"] == "väntar"],
        "equity_series": [{"ts": r["ts"], "equity": float(r["equity"]),
                           "bench_se": float(r["bench_se"]) if r.get("bench_se") else None,
                           "bench_us": float(r["bench_us"]) if r.get("bench_us") else None} for r in thin(eq_rows)],
        "triggers": triggers,
        "rules": {"max_position": None, "max_deriv": C.MAX_DERIV_PCT, "max_deriv_stock": C.MAX_DERIV_PCT_STOCK, "max_deriv_total": C.MAX_DERIV_TOTAL,
                  "stop_deriv": stop_deriv, "max_buys_week": C.MAX_BUYS_PER_WEEK, "stop": stop,
                  "courtage": "0,25 %, min 1 kr / 1 USD", "fx_fee": C.FX_FEE, "slippage": C.SLIPPAGE},
        "strategy_md": read(C.STRATEGY),
        "features_md": read(C.FEATURES),
        "reflection_md": read(d / "REFLECTION.md"),
        "journal_md": "\n\n".join(re.split(r"\n(?=\*\*\d{4}-\d\d-\d\d \d\d:\d\d\*\*)", read(d / "journal.md"))[-40:]),
        "bot": json.loads(read(d / "bot.json") or "null"),
        "tips": json.loads(read(d / "tips.json") or "null"),
        "talk": json.loads(read(d / "talk.json") or "null"),
        "review": review.run(latest),
    }


def main():
    latest = json.loads(read(C.DATA / "latest.json") or "{}")
    fx = latest.get("fx", {})
    mine = own(latest)
    views = {}
    for b in B.ORDER[1:]:                         # varje annan bot, för valet av bot i panelen
        try:
            with B.use(b):
                views[b] = own(latest)
        except Exception as ex:                   # en trasig bot får aldrig stoppa Termys panel
            print(f"[{B.name(b)}] vyn misslyckades: {ex!r}")
    out = {
        "generated": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"),
        "generated_at": datetime.now(C.TZ).replace(microsecond=0).isoformat(),   # med tidszon, för panelens "nästa koll"
        "markets": {m: {**v, "status": hours.status(m), "hours": hours.hours_today(m)}
                    for m, v in latest.get("markets", {}).items()}, "fx": fx,
        "tier": "0 kr/mån",
        **mine,
        "macro": latest.get("macro", {}),
        "analyst": latest.get("analyst", [])[:10],
        "attention": latest.get("attention", {}),
        "learn": json.loads(read(C.DATA / "learn.json") or "{}"),
        "handover": HANDOVER,
        "sources": sources(),
        "earnings": latest.get("earnings", []),
        "shorts": sorted(({"ticker": t, **v} for t, v in latest.get("shorts", {}).items()), key=lambda r: -r["pct"])[:8],
        "movers": movers(latest),
        "scripts": [{"file": f, "what": w} for f, w in SCRIPTS],
        "calendar": latest.get("calendar", []),
        "optflow": latest.get("optflow") or {},
        "bots": league.standings(latest),
        "views": views,
    }
    C.DASHBOARD.mkdir(exist_ok=True)
    (C.DASHBOARD / "data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    if cloud.enabled():     # i molnläge följer panelens data med till Supabase (docs: panel.json), dit en hostad panel kan nå
        (C.DATA / "panel.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"data.json skriven: värde {out['equity']:.2f} kr, månad {out['month_pnl']:+.2f} kr")


if __name__ == "__main__":
    with B.use("main"):     # panelen är Termys, med botligan som egen del, även när en annan bots runda kör report.py
        main()

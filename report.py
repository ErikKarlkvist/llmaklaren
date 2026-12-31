#!/usr/bin/env python3
"""Bygger dashboard/data.json som artefakten läser. Körs efter varje beslutsrunda."""
import json
import re
from datetime import datetime, timedelta

from bot import bots as B, cloud, config as C, exits as EX, files, held as H, hours, instruments as I, league, ledger as L, review

SCRIPTS = [
    ("tick.py", "Var 15:e minut på vardagar i GitHub Actions, väckt av en klocka i Supabase. Gör något när Stockholm eller New York är öppen: hämtar kurser, nyheter, insyn och övriga källor, fyller väntande order för alla papperportföljer, prövar villkorade köp och de utgångar botarna själva satt, kör regelbotarna och skriver läget. Ingen AI."),
    ("trade.py", "Botarnas order: buy (aktie), cert (Bull/Bear), mini (mini future), option (put/call), sell, cancel och exit (mål, eget stopp, vinstskydd och säljnivå per post). Köp kan villkoras (--vwap, --håller, --efter, --över, --under). Dessutom dagbok, repliker, lästips, tankar och svar på frågor. Stoppar bara det som inte går (kassa, kurs, utfärdade optioner), varnar när ett riktmärke för storlek passeras och visar botens eget facit efter varje order."),
    ("bot/bots.py", "Botarna: LLM-botar med egna rundor och regelbotar som ticken kör, var och en med egen portfölj, dagbok och strategi."),
    ("bot/rulebots.py", "Regelbotarna som ticken kör: Momo (momentum, månadsvis) och Indy (köp och behåll indexfonder)."),
    ("bot/conds.py", "Villkorade köp mellan rundorna: ticken håller ordern tills villkoren på underliggande är uppfyllda, och makulerar den när tiden gått ut."),
    ("bot/exits.py", "Utgångar mellan rundorna: mål, stopp och vinstskydd som boten själv satt på en post, och försäljning när underliggande bryter en nivå."),
    ("bot/instruments.py", "Simulerar hävstångscertifikat (daglig nollställning), mini futures (knock-out) och optioner (Black–Scholes) från underliggande kurs, och skriver exakt vad man hade lagt in hos mäklaren."),
    ("bot/ledger.py", "Bokföring i SEK per bot: order, affärer och portföljvärde. Courtage 0,25 %, växling 0,25 % för USA, 0,05 % slippage."),
    ("bot/data.py", "Kurser från Yahoo (15-minutersstaplar, USD/SEK), RSS från MFN, Cision, Di och Yahoo, och FI:s insynsregister med namn, närstående och rättelser."),
    ("bot/extras.py", "Artikeltext för nyheter, rapportdatum, rapportutfall mot konsensus (Yahoo) och blankning (FI)."),
    ("bot/sec.py", "SEC EDGAR för USA-bolagen: nya 8-K och insynsköp i Form 4, och pressmeddelandet direkt från källan."),
    ("bot/reddit.py", "Omnämnanden av USA-bolagen på Reddit det senaste dygnet mot dygnet innan, via ApeWisdom."),
    ("bot/edge.py", "Loggar alla signaler och händelser i databasen, hämtar makro (terminer, VIX, Asien, råvaror), analytikerändringar och Wikipedia-uppmärksamhet."),
    ("bot/optflow.py", "Optionsflödet för USA-bolagen en gång i timmen: put/call, volym mot egen median och ovanliga kontrakt."),
    ("bot/macrocal.py", "Ekonomisk kalender: tunga makrobesked framåt, och en varning när hävstång läggs dygnet före ett sådant."),
    ("bot/discover.py", "Kandidater utanför bevakningslistan: Yahoos screener per börs och insynsköp. Gamla eller orimliga kurser ger ingen kandidat."),
    ("bot/watchlist.py", "Bevakningslistan som botarna själva bygger vidare på (start 30 svenska och 20 amerikanska bolag, högst 80)."),
    ("bot/review.py", "Botens egna beslut utvärderade: affärer mot index per verktyg, skäl och marknad, hur sent varje köp kom, och avstådda affärer."),
    ("learn.py", "Körs varje vardagskväll. Mäter hur kursen rörde sig efter varje signaltyp, så att botarna ser vilka signaler som fungerar."),
    ("q.py", "Korta svar ur all data för botarna: läget, en aktie, triggers, nyheter, insyn per person, SEC, egen utvärdering och botligan."),
    ("report.py", "Sammanställer allt till data.json för den här panelen, med varje bots egen vy."),
    ("bot/cloud.py", "Molnläget: all data i Supabase (Postgres), tillståndsfilerna i en tabell och ett lås så att två körningar aldrig skriver samtidigt."),
    ("bot/files.py", "Skriver filer i ett steg, så att skript som körs samtidigt aldrig läser en tom eller halv fil."),
    ("bot/store.py", "Databasen med index: alla nyckeltal varje tick, triggers, nyheter med brödtext, insyn och makro."),
    ("bot/hours.py", "Öppettider, helgdagar och halvdagar för Stockholm och New York, med rätt tidszoner."),
    ("bot/config.py", "Trösklar, courtage, riktmärken för storlek och startlistan för bevakningen."),
    ("docs/molnrunda*.md", "Prompterna till de tre LLM-botarnas schemalagda beslutsrundor i Claude. Termys runda publicerar panelen."),
]


# Datakällor som visas i panelen. "cache" pekar på filen vars ändringstid visar när källan senast hämtades.
SOURCES = [
    {"name": "Yahoo Finance", "what": "Kurser i 15-minutersstaplar för de bevakade aktierna och allt botarna äger, OMXS30, S&P 500 och USD/SEK", "use": "Signaler, fyllning av order, stopp, portföljvärde",
     "freq": "Var 15:e minut", "url": "https://finance.yahoo.com", "note": "Gratis, inofficiellt API via yfinance. Upp till 15 min fördröjt.", "cache": "latest.json"},
    {"name": "Yahoo Finance", "what": "Terminer, VIX, Euro Stoxx, Nikkei, Hang Seng, olja, koppar, guld, USA 10 år, EUR/SEK", "use": "Stämningen innan och under börsdagen",
     "freq": "Var 15:e minut", "url": "https://finance.yahoo.com", "note": "Dagsstängningar, sparas i databasen.", "cache": "latest.json"},
    {"name": "Yahoo Finance", "what": "Rapportdatum för alla bevakade bolag", "use": "Rapporttrigger, undvika rapporter av misstag",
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
    {"name": "Yahoo Finance nyheter", "what": "Nyheter om de amerikanska bolagen på listan (RSS)", "use": "Nyhetstrigger, brödtext läses",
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
     "freq": "En gång per dag, åtta sidor per tick", "url": "https://wikimedia.org/api/rest_v1/", "note": "Officiellt och gratis API.", "cache": "attention.json"},
    {"name": "Mäklaravgifter", "what": "Courtage 0,25 % (min 1 kr eller 1 USD) och valutaväxling 0,25 %", "use": "Avgifter i bokföringen",
     "freq": "Manuellt", "url": None, "note": "Antagna avgifter i nivå med svenska nätmäklares lägsta courtageklass, inte kontrollerade mot någon mäklares prislista. Samma courtage antas för derivat.", "cache": None},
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




def bot_prices(latest):
    """Kurser för den bot som gäller. Termy: som alltid (signaler och hans derivat från ticken).
    De andra: samma marknadsdata plus deras egna innehav utanför listan, och deras derivat prissatta ur deras register."""
    if B.current() == "main":
        prices = {s["ticker"]: s["last"] for s in latest.get("signals", [])}
        prices.update(latest.get("extra") or {})    # innehav utanför bevakningslistan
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


TITLE_PUBLIC, TITLE_LIVE = "Papertrading LLMäklaren", "LLMäklaren Skarp"      # artefakternas namn: den publika och den privata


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
    month_start = float(prev_rows[-1]["equity"]) if prev_rows else B.start_cash()

    def bench_ret(col, m):
        first = next((float(r[col]) for r in eq_rows if r.get(col)), None)
        last = (latest.get("markets", {}).get(m) or {}).get("bench")
        return round(last / first - 1, 4) if first and last else None

    today = datetime.now(C.TZ).strftime("%Y-%m-%d")
    prev_day = [r for r in eq_rows if r["ts"] < today]
    day_base = float(prev_day[-1]["equity"]) if prev_day else B.start_cash()

    trades = L.trades()
    bot = B.current()
    triggers = H.view(latest.get("triggers", []), bot)    # ingen bot ser vad en annan äger
    d = C.bot_dir()
    stop, stop_deriv = B.rule("stop"), B.rule("stop_deriv")
    return {
        "view": bot, "view_name": B.name(bot), "view_kind": B.BOTS[bot]["kind"] if bot in B.BOTS else "llm",
        "view_strategy": (B.BOTS.get(bot) or {}).get("strategy", ""),
        "live": B.live(bot),                       # mäklaren om boten har ett riktigt konto, annars None
        "start_cash": B.start_cash(), "goal": C.MONTHLY_GOAL,
        "cash": cash, "equity": equity,
        "total_return": round(equity / B.start_cash() - 1, 4),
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
                  "courtage": "0,15 %, min 1 kr" if B.fees(bot) else "0,25 %, min 1 kr / 1 USD",
                  "fx_fee": B.fees(bot)["fx"] if B.fees(bot) else C.FX_FEE, "slippage": 0.0 if B.live(bot) else C.SLIPPAGE},
        "strategy_md": read(C.STRATEGY),
        "features_md": read(C.FEATURES),
        "reflection_md": read(d / "REFLECTION.md"),
        "journal_md": "\n\n".join(re.split(r"\n(?=\*\*\d{4}-\d\d-\d\d \d\d:\d\d\*\*)", read(d / "journal.md"))[-40:]),
        "bot": json.loads(read(d / "bot.json") or "null"),
        "tips": json.loads(read(d / "tips.json") or "null"),
        "talk": json.loads(read(d / "talk.json") or "null"),
        "review": review.run(latest),
    }


def previous() -> dict:
    """Termys del ur den senast byggda panelen, när hans vy inte går att bygga nu. Det gemensamma skrivs över av main()."""
    for f in (C.DASHBOARD / "data-live.json", C.DATA / "panel.json"):
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if old.get("view") == "main":
            return {**old, "stale": True}
    raise RuntimeError("Termys vy gick inte att bygga, och det finns ingen tidigare panel att falla tillbaka på")


def main():
    latest = json.loads(read(C.DATA / "latest.json") or "{}")
    fx = latest.get("fx", {})
    try:
        mine = own(latest)
    except Exception as ex:                       # Termys del går inte att bygga: hans förra står kvar, de andra uppdateras
        print(f"[{B.name('main')}] vyn misslyckades: {ex!r}")
        mine = previous()
    views = {}
    for b in B.ORDER[1:]:                         # varje annan bot, för valet av bot i panelen
        try:
            with B.use(b):
                views[b] = own(latest)
        except Exception as ex:                   # en trasig bot får aldrig stoppa de andras panel
            print(f"[{B.name(b)}] vyn misslyckades: {ex!r}")
    out = {
        "generated": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"),
        "generated_at": datetime.now(C.TZ).replace(microsecond=0).isoformat(),   # med tidszon, för panelens "nästa koll"
        "markets": {m: {**v, "status": hours.status(m), "hours": hours.hours_today(m)}
                    for m, v in latest.get("markets", {}).items()}, "fx": fx,
        **mine,
        "macro": latest.get("macro", {}),
        "analyst": latest.get("analyst", [])[:10],
        "attention": latest.get("attention", {}),
        "learn": json.loads(read(C.DATA / "learn.json") or "{}"),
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
    # En bot med riktigt konto visas aldrig i den publika panelen. Hela bilden skrivs till data-live.json, som bara
    # publiceras till den privata panelen. data.json och panel.json innehåller bara papperportföljerna.
    full = out
    files.write(C.DASHBOARD / "data-live.json", json.dumps(full, ensure_ascii=False, indent=1))
    # Artefaktens namn följer sidans <title>. Den privata panelen får därför en egen kopia av sidan med eget namn.
    page = C.ROOT / "dashboard" / "index.html"
    if page.exists():
        files.write(C.DASHBOARD / "index-live.html", page.read_text(encoding="utf-8").replace(
            f"<title>{TITLE_PUBLIC}</title>", f"<title>{TITLE_LIVE}</title>", 1))
    out = {**full, "bots": [b for b in full["bots"] if not B.private(b["id"])],
           "views": {b: v for b, v in views.items() if not B.private(b)}}
    files.write(C.DASHBOARD / "data.json", json.dumps(out, ensure_ascii=False, indent=1))
    if cloud.enabled():     # i molnläge följer panelens data med till Supabase (docs: panel.json), dit en hostad panel kan nå
        files.write(C.DATA / "panel.json", json.dumps(out, ensure_ascii=False))
    print(f"data.json skriven: värde {out['equity']:.2f} kr, månad {out['month_pnl']:+.2f} kr")


if __name__ == "__main__":
    with B.use("main"):     # panelen är Termys, med botligan som egen del, även när en annan bots runda kör report.py
        main()

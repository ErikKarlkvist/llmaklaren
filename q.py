#!/usr/bin/env python3
"""Kort och snabb åtkomst till allt Yolobot vet, utan att fylla kontexten. Varje kommando har ett tak på antal rader.

  python q.py                      brief: läget just nu på ca 40 rader (börja alltid här)
  python q.py ticker NVDA [dagar]  allt om en aktie: kurs per dag, händelser, nyheter, insyn, blankning, rapport
  python q.py events [typ] [dagar] [--strong]   loggade triggers, t.ex. "q.py events insyn 14"
  python q.py utfall [dagar]       rapportutfall för bevakade aktier, störst avvikelse mot väntat först, och kursen sedan dess (30)
  python q.py news [TICKER] [dagar]             nyhetsrubriker med id
  python q.py read ID              brödtexten för en nyhet (max 4 000 tecken)
  python q.py insyn "Namn"         en persons hela historik i FI:s insynsregister: per år och bolag, rutin eller ovanligt
  python q.py learn                vad varje signaltyp gav hittills
  python q.py candidates           aktier utanför bevakningslistan som sticker ut (screener + insyn)
  python q.py journal [antal]      senaste dagboksraderna (standard 5)
  python q.py talk                 rundans tankar och frågorna till boten med svar
  python q.py eval                 mina egna affärer mot index, per verktyg och skäl
  python q.py calendar [dagar]     tunga makrobesked framåt (Fed, KPI, jobbrapport, KPIF)
  python q.py options [TICKER]     optionsflödet i USA: put/call, volym och ovanliga kontrakt
  python q.py nav [TICKER]         substansvärde och rabatt för investmentbolagen, med historik för ett bolag
  python q.py sql "SELECT ..."     egen fråga mot data/yolobot.db (skrivskyddad, max 50 rader)
  python q.py health               datakällorna: när varje källa senast gav data, och ! på det som är tomt eller gammalt
  python q.py bots                 botligan: alla botar från sin egen start, mot index under samma tid

  --bot ID väljer bot: main (Termy, standard), fri, mon, tes, momo, skugga, momentum, index. Samma som STOCKBOT_PORTFOLIO.
  Marknadsdatan är gemensam. Portfölj, dagbok, frågor och eval gäller den valda boten.

Tabeller i databasen: signals, events, news, insider, macro. Se bot/store.py.
"""
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta

from bot import bots as B, cloud, conds as CO, config as C, decil as DC, exits as EX, held as H, hours, instruments as I, league as league_mod, ledger as L, macrocal as MC, nav as NAV, optflow as OF, reddit as RD, review, sec as SEC, store, wake

MAX_TEXT = 4000
MIN_TEXT = 300                          # kortare sparad text än så: hämta artikeln på nytt vid läsning


def latest():
    p = C.DATA / "latest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def short(t):
    return t.replace(".ST", "").replace("^OMX", "OMXS30")


def pct(v, d=1):
    return "–" if v is None else f"{v * 100:+.{d}f}%"


def cut(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def since(days):
    return (datetime.now(C.TZ) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M")


def own_triggers(trig: list) -> list:
    """Triggers som den valda boten ska se dem: innehavstexten bara för det den själv äger (bot/held.py)."""
    return H.view(trig)


def journal_entries(month=None):
    """Dagbokens rader. Med `month` (ÅÅÅÅ-MM) först också månadsarkivet, dit dagboken flyttas när månaden byts."""
    paths = ([C.bot_dir() / "journal" / f"{month}.md"] if month else []) + [C.bot_dir() / "journal.md"]
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths if p.exists())
    return [e.strip() for e in re.split(r"\n(?=\*\*\d{4}-\d\d-\d\d \d\d:\d\d\*\*)", text) if e.strip()]


# --- brief ---------------------------------------------------------------------------------------------

def health_rows() -> list[dict]:
    """En rad per datakälla: senast, hur mycket, och `flag` med skälet när något är tomt, gammalt eller mest misslyckades.
    Ålder mäts mot senaste tick, så att en helg inte ser ut som ett fel."""
    from bot import edge as E, health as HL
    d = latest()
    tick_ts = d.get("ts")
    if not tick_ts:
        return []
    ref = datetime.strptime(tick_ts, "%Y-%m-%d %H:%M")

    def hours(ts):
        try:
            return (ref - datetime.fromisoformat(str(ts)[:16].replace("T", " "))).total_seconds() / 3600
        except ValueError:
            return None

    def row(name, ts, n, limit, floor=1, what=""):
        age = hours(ts) if ts else None
        flag = ("tomt" if not n else f"bara {n} {what}".strip() if n < floor else
                "ingen tid" if age is None else f"{age:.0f} h gammal" if age > limit else "")
        return {"name": name, "ts": str(ts or "–")[:16].replace("T", " "), "n": n, "flag": flag}

    def doc(name):
        p = C.DATA / name
        try:
            body = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, None
        return body, datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")

    con = store.connect()
    week = (ref - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
    rows = [row("kurser (Yahoo)", con.execute("SELECT max(ts) FROM signals").fetchone()[0], len(d.get("signals", [])), 1,
                floor=len(C.WATCHLIST) // 2, what="aktier")]
    news = {r[0]: (r[1], r[2]) for r in con.execute("SELECT source, max(ts), count(*) FROM news WHERE ts >= ? GROUP BY source", (week,))}
    for src, limit in (("Yahoo", 6), ("MFN", 48), ("Di", 48), ("Cision", 96)):
        ts, n = news.get(src, (None, 0))
        rows.append(row(f"nyheter {src}", ts, n, limit))
    rows.append(row("insyn (FI)", (con.execute("SELECT max(published) FROM insider").fetchone()[0] or "")[:16] or None,
                    con.execute("SELECT count(*) FROM insider WHERE published >= ?", (week,)).fetchone()[0], 96))
    # V53: terminerna (koppar, olja, guld, S&P och Nasdaq) föll bort i två dagar utan att raden varnade
    rows.append(row("makro", con.execute("SELECT max(ts) FROM macro").fetchone()[0], len(d.get("macro", {})), 1,
                    floor=len(E.MACRO) - 2, what=f"av {len(E.MACRO)}"))
    half_w, half_us = len(C.WATCHLIST) // 2, len(C.WATCHLIST_US) // 2
    reported = HL._load()
    for name, f, limit, count, floor, what in (
            ("rapportdatum", "earnings.json", 26, len, half_w, "bolag"),
            ("rapportutfall", "eps.json", 26, len, half_w, "bolag"),
            ("analytiker", "analyst.json", 8, lambda b: max(len(b), 1), 1, ""),      # tomt är normalt: felen syns i health.json
            ("wikipedia", "attention.json", 26, len, len(E.WIKI) // 2, "sidor"),
            ("blankning (FI)", "shorts.json", 30, len, 1, ""),
            ("kalender", "econ.json", 26, lambda b: max(len(b.get("events", [])), 1), 1, ""),
            ("SEC", "sec.json", 3, lambda b: len(b.get("cik", {})), half_us, "bolag"),
            ("reddit", "reddit.json", 3, lambda b: len(b.get("tickers", {})), 1, ""),
            ("substansvärde (MFN)", "nav.json", 14, lambda b: sum(1 for c in b.get("companies", {}).values() if c.get("points")),
             len(NAV.COMPANIES) // 2, "bolag"),
            ("optionsflöde", "optflow.json", 26, lambda b: len(b.get("tickers", {})), half_us, "bolag"),
            ("kandidater", "candidates.json", 4, lambda b: len(b.get("candidates", [])), 1, ""),
            ("momentumlistan", "decil.json", 24 * 35, lambda b: len(b.get("ranking", [])), DC.TOP, "aktier"),        # räknas en gång i månaden
            ("momentumlistans nyheter", "decil_news.json", 3, lambda b: b.get("tickers", 0), 1, "aktier")):
        if name.startswith("momentumlistan") and not any(DC.started(b) for b in B.ENGINE_BOTS):
            continue                               # ingen bot med regelmotorn har börjat: inget att larma om
        body, ts = doc(f)
        ts = max(filter(None, [ts, (reported.get(name) or {}).get("ts")]), default=None)   # en oförändrad fil behåller sin gamla tid
        rows.append(row(name, ts, count(body) if body is not None else 0, limit, floor, what))
    failing = {p.split(":")[0]: p.split(": ", 1)[1] for p in HL.problems()}
    for r in rows:
        if r["name"] in failing:
            r["flag"] = (r["flag"] + ", " if r["flag"] else "") + failing[r["name"]]
    return rows


ROUND_WINDOW = 75        # minuter efter utsatt tid som en rundas dagboksrad får komma (rundan kan starta 25 min sent)


def round_rows(now=None) -> list[dict]:
    """Gick varje LLM-bots rundor senaste handelsdagen före idag? En runda räknas som körd när boten skrev i dagboken
    inom ROUND_WINDOW minuter efter utsatt tid. Rundan skriver alltid en dagboksrad, så en tyst runda har inte gått."""
    now = now or datetime.now(C.TZ)
    day = now.date() - timedelta(days=1)
    while not any(hours.is_trading_day(m, day) for m in C.MARKETS):
        day -= timedelta(days=1)
    out = []
    for b in B.ORDER:
        if b in B.RULE_BOTS:
            continue
        with B.use(b):                            # ett riktigt konto som Erik inte har kopplat än, och som aldrig gått en runda
            if B.live() and B.renewal() is None and not journal_entries():
                continue
        times = [datetime.combine(day, datetime.strptime(r, "%H:%M").time(), tzinfo=C.TZ) for r in (B.rounds(b) or C.SCHEDULED_ROUNDS)]
        # en runda på stängningsminuten (19:00 en amerikansk halvdag) hittar börsen stängd och avslutas utan dagboksrad
        times = [t for t in times if hours.any_open(t + timedelta(minutes=1))
                 or hours.round_mode(t) == "morgon" and "08:50" in (B.rounds(b) or [])]
        with B.use(b):                            # dagboken roteras per månad: den första i månaden ligger gårdagen i arkivet
            stamps = [datetime.strptime(e[2:18], "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ)
                      for e in journal_entries(day.strftime("%Y-%m")) if e[2:12] == day.isoformat()]
        missing = [t.strftime("%H:%M") for t in times if not any(t <= s <= t + timedelta(minutes=ROUND_WINDOW) for s in stamps)]
        out.append({"bot": B.name(b), "day": day.isoformat(), "expected": len(times), "missing": missing})
    return out


def health():
    rows = health_rows()
    if not rows:
        print("Ingen tick har körts än.")
        return
    rr = round_rows()
    print(f"Rundor {rr[0]['day']} (senaste handelsdagen):")
    for r in rr:
        print(f"  {'!' if r['missing'] else ' '} {r['bot']:7} {r['expected'] - len(r['missing'])} av {r['expected']} rundor"
              + (f" · saknas {', '.join(r['missing'])}" if r["missing"] else ""))
    print(f"Datakällor mot senaste tick {latest().get('ts')} (! = tomt, gammalt eller mest misslyckade anrop):")
    for r in rows:
        print(f"  {'!' if r['flag'] else ' '} {r['name']:18} senast {r['ts']:16} · {r['n']:>4} st" + (f" · {r['flag']}" if r["flag"] else ""))


def brief():
    d = latest()
    prices = {s["ticker"]: s["last"] for s in d.get("signals", [])}
    for m, v in d.get("markets", {}).items():
        if v.get("bench"):
            prices[C.MARKETS[m]["benchmark"]] = v["bench"]
    prices.update(d.get("extra") or {})
    fx = d.get("fx", {})
    reg = I.load()
    cash, pos = L.state()
    for iid in set(pos) & set(reg):
        q = I.quote(iid, reg[iid], prices, fx)
        if q is not None:
            prices[iid] = q
    eq = cash + L.value(pos, prices, fx)
    rows = L.equity_rows()
    month = datetime.now(C.TZ).strftime("%Y-%m")
    prev = [r for r in rows if r["ts"] < month]
    m_start = float(prev[-1]["equity"]) if prev else B.start_cash()
    age = ""
    if d.get("ts"):
        mins = (datetime.now(C.TZ) - datetime.strptime(d["ts"], "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ)).total_seconds() / 60
        age = f"data {d['ts']} ({mins:.0f} min gammal{', kör tick.py --force' if mins > 20 and any(hours.is_open(m) for m in C.MARKETS) else ''})"

    def bench_ret(col, m):
        first = next((float(r[col]) for r in rows if r.get(col)), None)
        last = (d.get("markets", {}).get(m) or {}).get("bench")
        return last / first - 1 if first and last else None

    main = B.current() == "main"
    who = "YOLOBOT" if main else f"{B.name().upper()} ({B.current()}, {B.BOTS[B.current()]['kind']}bot)"
    out = [f"{who} {datetime.now(C.TZ):%Y-%m-%d %H:%M} · {age}"]
    out.append("Börser: " + " · ".join(f"{C.MARKETS[m]['name']} {hours.status(m)} {hours.hours_today(m)}" for m in C.MARKETS)
               + (f" · USD/SEK {fx['USD']:.3f}" if fx.get("USD") else ""))
    for m in C.MARKETS:
        at = (d.get("markets", {}).get(m) or {}).get("frozen")
        if at and hours.is_open(m):
            out.append(f"VARNING: kurserna i {C.MARKETS[m]['name']} står stilla sedan ca {at}. Order, stopp och utgångar "
                       "där väntar tills de rör sig igen, och kurserna nedan är gamla")
    werr = wake.last_error() if main else None
    if werr:
        out.append(f"VARNING: extra rundor startar inte ({werr['ts']}): {cut(werr['msg'], 90)}")
    goal = " av 1 000 kr" if main else " kr"
    out.append(f"Portfölj {eq:,.0f} kr ({pct(eq / B.start_cash() - 1, 2)}) · kassa {cash:,.0f} · månad {eq - m_start:+,.0f}{goal}"
               f" · OMXS30 {pct(bench_ret('bench_se', 'SE'), 2)} · S&P {pct(bench_ret('bench_us', 'US'), 2)}".replace(",", " "))
    plans, reg = EX.load(), I.load()
    for t, p in pos.items():
        px = prices.get(t, p["avg_local"])
        ex = EX.describe(plans.get(t), p, EX.underlying(t, reg.get(t)))
        top = (plans.get(t) or {}).get("peak")
        ex += f" · topp {pct(top / p['avg_local'] - 1)}" if top and top > max(px, p["avg_local"]) else ""
        und = EX.underlying(t, reg.get(t))
        pm = d.get("premarket", {}).get(und)
        if pm:
            ex += f" · FÖRHANDEL {short(und)} {pm['price']:.2f} ({pct(pm['chg'])} mot gårdagens stängning, {pm['ts'][11:]})"
        out.append(f"  innehav {short(t)} [{p['kind']}] {p['qty']} st inköp {p['avg_local']:.2f} nu {px:.2f} ({pct(px / p['avg_local'] - 1)})"
                   + (f" · {ex.lstrip(' ·')}" if ex else ""))
    if B.engine():                                 # forskningsmomentum: månadens lista och vad som är struket
        out += DC.status(prices, fx)
        if B.current() not in B.RULE_BOTS:
            con = store.connect()
            tks = sorted(DC.news_tickers())
            rows = con.execute(f"SELECT id, ts, source, ticker, title FROM news WHERE ts>=? AND ticker IN ({','.join('?' * len(tks))}) "
                               "ORDER BY ts DESC LIMIT 12", [since(3), *tks]).fetchall() if tks else []
            out.append("Nyheter för listan, tre dagar (q.py read ID, q.py news TICKER):" if rows else
                       "Nyheter för listan: inga nya rubriker på tre dagar. Sök själv på nätet för det du äger.")
            out += [f"  {n['id']} {n['ts'][5:]} {short(n['ticker'])} [{n['source']}] {cut(n['title'], 90)}" for n in rows]
            vs = [v for v in DC.vetoes() if v["month"] == DC.month()]
            out.append(f"Veton den här månaden: {len(vs)}" + ("".join(f"\n  {v['ts'][5:]} {short(v['ticker'])} -> {short(v['replaced_by'] or 'kassa')}: {cut(v['reason'], 90)}" for v in vs)))
    conds = CO.load()
    for o in L.orders():
        if o["status"] == "väntar":
            cond = f" · villkor: {CO.describe(conds[o['id']])}" if o["id"] in conds else ""
            plan = plans.get(o["ticker"]) or {}
            ex = EX.own_text(plan) if o["side"] == "KÖP" else ""
            out.append(f"  väntar {o['id']} {o['side']} {short(o['ticker'])} {o['amount'] or o['qty']}{cond}"
                       + (f" · utgång satt: {ex}" if ex else "") + f" · {cut(o['reason'], 60)}")
    mac = d.get("macro", {})
    if mac:
        out.append("Makro: " + " · ".join(f"{v['name'].split(' (')[0]} {pct(v['chg'])}" for k, v in mac.items()
                                          if k in ("ES=F", "NQ=F", "^VIX", "^STOXX50E", "^N225", "CL=F", "HG=F", "^TNX")))
    trig = sorted(own_triggers(d.get("triggers", [])), key=lambda t: not t.get("strong"))
    if trig:
        out.append(f"Triggers ({len(trig)}):")
        out += [f"  {'!' if t.get('strong') else '-'} {short(t['ticker'])}: {cut(t['why'], 100)}" for t in trig[:10]]
    open_m = {m for m, v in d.get("markets", {}).items() if v.get("status") == "öppen"}
    movers = [s for s in d.get("signals", []) if s["market"] in open_m][:6]
    if movers:
        out.append("Mot index idag / 5 dagar: " + " · ".join(
            f"{short(s['ticker'])} {pct(s['rel'])}" + (f" / {pct(s['rel5'])}" if s.get("rel5") is not None else "")
            + f" (v{s['vol_ratio'] or 0:.1f}x)" for s in movers))
    news = [n for n in d.get("news", []) if n.get("new")][:5]
    if news:
        out.append("Nya nyheter (q.py read ID):")
        out += [f"  {n['id']} {short(n['ticker'])} [{n['source']}] {cut(n['title'], 90)}" for n in news]
    ins = d.get("insider", [])[:3]
    if ins:
        out.append("Insynsköp: " + " · ".join(f"{short(i['ticker'])} {cut(i.get('person') or i['role'], 30)} {i['value']:,.0f} {i['currency']}".replace(",", " ")
                                          + (" (via närstående)" if i.get("via") else "")
                                          + (f" ({i['flag']})" if i.get("flag") else "") for i in ins))
    if d.get("earnings"):
        out.append("Rapporter: " + " · ".join(f"{short(e['ticker'])} {e['date']}" for e in d["earnings"]))
    cal = MC.upcoming(MC.cached(), days=7)
    if cal:
        out.append("Kalender (! = tungt besked, q.py calendar): "
                   + " · ".join(f"{'!' if e['tier'] == 1 else ''}{MC.when_text(e)} {e['label']}" for e in cal[:6]))
    of = [(t, v) for t, v in (d.get("optflow") or {}).get("tickers", {}).items()]
    if of:
        out.append("Optioner USA (q.py options): " + " · ".join(
            f"{short(t)} " + (OF.describe(v["unusual"][0]) if v.get("unusual") else f"volym {v['vol_ratio']}x") for t, v in of[:4]))
    rv = review.run(d)
    if rv["total"]:
        t = rv["total"]
        out.append(f"Egna affärer (q.py eval): {t['n']} positioner, " + f"{t['pnl']:+,.0f} kr".replace(",", " ")
                   + (f", i snitt {pct(t['alpha'], 2)} mot index, {t['beat']} av {t['measured']} slog index" if t["alpha"] is not None else ""))
    lv = [g for g in rv["by_why"] if g["level"] != 1] if main else []    # insatsnivåerna är Termys regel
    if lv:
        out.append("Insats per skäl (q.py eval): " + " · ".join(f"{g['name']} nivå {g['level']}, upp till {g['size']:.0%}" for g in lv)
                   + f" · övriga nivå 1, {C.SIZE_LEVELS[1]:.0%}")
    sk = rv["skips"]["total"]
    if sk:
        out.append(f"Avstod (q.py eval): {sk['n']} mätta, {sk['missed']} missade affärer, {sk['right']} rätt att avstå, "
                   f"i snitt {pct(sk['edge'], 2)} mot index åt affärens håll")
    so = rv["sales"]["total"]
    if so:
        out.append(f"Sålt (q.py eval): {so['n']} mätta, {so['missed']} för tidigt, {so['right']} rätt att sälja, "
                   f"i snitt {pct(so['edge'], 2)} mot index åt postens håll efter säljet")
    att = [f"{short(t)} {v['ratio']}x" for t, v in d.get("attention", {}).items() if v["ratio"] >= 2]
    if att:
        out.append("Wikipedia-uppmärksamhet: " + " · ".join(att))
    rd = [f"{short(t)} {v['n']} ({v['ratio']:g}x)" for t, v in (d.get("reddit") or {}).get("tickers", {}).items()
          if v["n"] >= C.REDDIT_MIN and v["ratio"] >= 1.5]
    if rd:
        out.append("Reddit senaste dygnet (omnämnanden, mot dygnet innan): " + " · ".join(rd[:6]))
    nv = [f"{short(s['ticker'])} {s['nav']:g} kr ({NAV._f(s['then'])} %)" for s in NAV.recent()]
    if nv:
        out.append("Nytt substansvärde (kurs mot värdet då, q.py nav): " + " · ".join(nv[:6]))
    lj = json.loads((C.DATA / "learn.json").read_text(encoding="utf-8")) if (C.DATA / "learn.json").exists() else {}
    good = [t for t in lj.get("types", []) if (t.get("1d") or {}).get("n", 0) >= 5]
    if good:
        out.append("Learn (+1d mot index): " + " · ".join(f"{t['type']} {pct(t['1d']['avg'], 2)} n={t['1d']['n']}" for t in good))
    else:
        out.append(f"Learn: för lite data än ({lj.get('n_events', 0)} händelser loggade)")
    cj = C.DATA / "candidates.json"
    if cj.exists():
        cd = json.loads(cj.read_text(encoding="utf-8"))
        cs = cand_line(cd.get("candidates", []))
        if cs:
            out.append(f"Kandidater utanför listan ({cd['ts'][11:]}, q.py candidates): " + cs)
        if cd.get("stale") and main:
            out.append("Inaktiva tillagda (överväg watch drop): " + " · ".join(short(c["ticker"]) for c in cd["stale"]))
    tj = C.bot_dir() / "talk.json"
    if tj.exists():
        asked = [q for q in json.loads(tj.read_text(encoding="utf-8")).get("questions", []) if not q.get("a")]
        if asked:
            out.append('Frågor från Erik (svara med trade.py answer ID "svar"): '
                       + " · ".join(f"[{q['id']}] {cut(q['q'], 200)}" for q in asked))
    try:
        sick = [r["name"] for r in health_rows() if r["flag"]]
    except Exception:
        sick = []
    if sick:
        out.append("OBS datakällor som strular (q.py health): " + " · ".join(sick))
    if B.renewal_line():
        out.append(B.renewal_line())
    if B.live():
        out += B.alarm_lines(set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"})
    out.append("Dagbok (senaste 3):")
    out += [f"  {cut(e, 260)}" for e in journal_entries()[-3:]]
    print("\n".join(out))


# --- detaljer --------------------------------------------------------------------------------------------

def intraday(pts) -> list[str]:
    """Dagens kurva ur tickarnas nyckeltal: VWAP, hur länge kursen legat på samma sida om den, lägst och högst,
    och kursen per kvart (per halvtimme när dagen blivit lång). `pts`: (ts, kurs, mot VWAP, volymkvot) i tidsordning."""
    pts = [(p[0], p[1], p[2] or 0.0, p[3]) for p in pts if p[1]]
    if not pts:
        return []
    ts, last, vv, _ = pts[-1]
    side = vv >= 0
    since_ts = ts
    for p in reversed(pts):
        if (p[2] >= 0) != side:
            break
        since_ts = p[0]
    lo, hi = min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])
    whole = " hela dagen" if since_ts == pts[0][0] and len(pts) > 1 else f" sedan {since_ts[11:]}"
    out = [f"  intradag {ts[:10]}: kurs {last:.2f} · VWAP {last / (1 + vv):.2f} · {pct(vv)} mot VWAP, "
           f"{'över' if side else 'under'}{whole} · lägst {lo[1]:.2f} {lo[0][11:]} · högst {hi[1]:.2f} {hi[0][11:]}"]
    shown = pts if len(pts) <= 14 else pts[:-1][::2] + [pts[-1]]
    cells = [f"{p[0][11:]} {p[1]:.2f} ({pct(p[2])})" for p in shown]
    out += ["    " + " | ".join(cells[i:i + 6]) for i in range(0, len(cells), 6)]
    return out


def ticker(t, days=5):
    t = t.upper()
    if t not in C.WATCHLIST and t + ".ST" in C.WATCHLIST:
        t += ".ST"
    con = store.connect()
    print(f"{t} ({C.MARKETS[C.market_of(t)]['name']})")
    rows = con.execute("""SELECT substr(ts,1,10) d, min(ts), max(ts), count(*) FROM signals WHERE ticker=? AND ts>=?
                          GROUP BY d ORDER BY d""", (t, since(days))).fetchall()
    for d, first, last, n in rows:
        a = con.execute("SELECT last FROM signals WHERE ticker=? AND ts=?", (t, first)).fetchone()[0]
        b = con.execute("SELECT last, chg, rel, vol_ratio FROM signals WHERE ticker=? AND ts=?", (t, last)).fetchone()
        print(f"  {d} {a:.2f} -> {b['last']:.2f} · dag {pct(b['chg'])} · mot index {pct(b['rel'])} · volym {b['vol_ratio'] or 0:.1f}x")
    # senaste dagen med handel: tickar utanför börsens öppettider visar bara gårdagens stängning och räknas inte
    mkt = C.market_of(t)
    pts = [r for r in con.execute("SELECT ts, last, vs_vwap, vol_ratio FROM signals WHERE ticker=? AND ts>=? ORDER BY ts", (t, since(5)))
           if hours.is_open(mkt, datetime.strptime(r[0], "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ))]
    if pts:
        print("\n".join(intraday([r for r in pts if r[0][:10] == pts[-1][0][:10]])))
    pm = latest().get("premarket", {}).get(t)
    if pm:
        print(f"  förhandel {pm['ts'][11:]}: {pm['price']:.2f} ({pct(pm['chg'])} mot gårdagens stängning)")
    own = H.mine()
    for e in con.execute("SELECT ts, type, why FROM events WHERE ticker=? ORDER BY ts DESC LIMIT 8", (t,)):
        print(f"  händelse {e['ts']} [{e['type']}] {cut(H.neutral(e['why'], t, own), 90)}")
    for n in con.execute("SELECT id, ts, source, title FROM news WHERE ticker=? ORDER BY ts DESC LIMIT 5", (t,)):
        print(f"  nyhet {n['id']} {n['ts']} [{n['source']}] {cut(n['title'], 80)}")
    print("\n".join(insider_lines(store.recent_insider(max(days, 30), t))))
    d = latest()
    if t in d.get("shorts", {}):
        print(f"  blankat {d['shorts'][t]['pct']} % ({d['shorts'][t]['date']})")
    e = json.loads((C.DATA / "earnings.json").read_text(encoding="utf-8")).get(t) if (C.DATA / "earnings.json").exists() else None
    if e:
        print(f"  rapport {e}")
    print("\n".join(eps_lines(t)), end="")
    a = json.loads((C.DATA / "attention.json").read_text(encoding="utf-8")).get(t) if (C.DATA / "attention.json").exists() else None
    if a:
        print(f"  Wikipedia igår {a['yesterday']} visningar, {a['ratio']}x normalt")
    if C.market_of(t) == "US":
        sl = SEC.lines(t, max(days, 30))
        if sl:
            print(f"  SEC (q.py sec {short(t)} N läser en 8-K):\n" + "\n".join("  " + l for l in sl[:6]))
    r = RD.load().get("tickers", {}).get(t)
    if r:
        print(f"  Reddit: {RD.text(r)}")
    if NAV.find(t):
        s = NAV.status(NAV.find(t), price=last_price(NAV.find(t)))
        if s:
            print(f"  {NAV.text(s)} (q.py nav {short(t)})")


def eps_lines(t) -> list[str]:
    """Senaste rapportens utfall mot konsensus, överraskningarna före den och vad som väntas nästa gång (Yahoo)."""
    from bot import extras as X
    try:
        e = json.loads(X.EPS.read_text(encoding="utf-8")).get(t)
    except (OSError, ValueError):
        e = None
    if not e or not (e.get("last") or e.get("next")):
        return []
    parts = []
    if e.get("last"):
        parts.append(f"{e['last']['date']}: {X.eps_text(e['last'])}")
        hist = [f"{r['surprise']:+.1f} %".replace(".", ",") for r in e.get("hist", []) if r.get("surprise") is not None]
        if hist:
            parts.append("före det " + ", ".join(hist))
    nx = e.get("next")
    if nx:
        parts.append(f"nästa {nx['date']}" + (f" (väntat EPS {nx['est']:.2f})".replace(".", ",") if nx.get("est") is not None else ""))
    return ["  rapportutfall " + " · ".join(parts) + "\n"]


def insider_lines(rows, limit=5) -> list[str]:
    """Insynsposter hopslagna per anmälan (samma person, tidpunkt och slag: ett köp rapporteras ofta som tio delavslut),
    nyaste först, med namn och den närstående som gjort affären."""
    by = {}
    from bot import data as D
    for r in rows:
        k = (r["published"][:16], r["person"], r["type"], r.get("reporter") or "", r["currency"])
        by[k] = by.get(k, 0) + (r["value"] or 0)
    out = []
    inside = {}
    for i, who in D.insider_internal([{**r, "ticker": r.get("ticker", "")} for r in rows]).items():
        inside.setdefault((rows[i]["published"][:16], rows[i]["person"], rows[i]["type"], rows[i].get("reporter") or "", rows[i]["currency"]), who)
    for (when, person, typ, rep, cur), val in sorted(by.items(), reverse=True)[:limit]:
        role = next((r["role"] for r in rows if r["person"] == person), "")
        out.append(f"  insyn {when} {person} ({cut(role, 40)}){' via närstående ' + rep if rep else ''} {typ} "
                   + f"{val:,.0f} {cur}".replace(",", " ")
                   + (f" (internt: {who} sålde lika mycket samma dag)" if (who := inside.get((when, person, typ, rep, cur))) else ""))
    return out


def utfall(days=30, now=None):
    """Alla rapportutfall mot konsensus bland de bevakade aktierna, störst positiv avvikelse först, och kursen sedan dess."""
    from bot import extras as X
    try:
        eps = json.loads(X.EPS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        eps = {}
    now = now or datetime.now(C.TZ)
    start = (now - timedelta(days=days)).date().isoformat()
    rows = [(t, e["last"]) for t, e in eps.items() if e.get("last") and start <= e["last"]["date"]]
    print(f"{len(rows)} rapportutfall senaste {days} dagarna, avvikelse mot väntad vinst per aktie (EPS):")
    if not rows:
        return
    pts = {}
    args = []
    for t, r in rows:                             # bara dagarna kring varje rapport: hela perioden vore tiotusentals rader
        d = datetime.fromisoformat(r["date"])
        args += [t, (d - timedelta(days=6)).strftime("%Y-%m-%d"), (d + timedelta(days=7)).strftime("%Y-%m-%d")]
    for x in store.connect().execute("SELECT ticker, ts, last, chg FROM signals WHERE "
                                     + " OR ".join(["(ticker=? AND ts>=? AND ts<?)"] * len(rows)) + " ORDER BY ts", args):
        pts.setdefault(x[0], []).append((x[1], x[2], x[3]))
    moves = {t: X.move_since(pts.get(t, []), r, C.market_of(t), last_price(t), now) for t, r in rows}
    gaps = [t for t in moves if not moves[t] and last_price(t)]
    if gaps:                                      # aktien kom på listan efter rapporten: stängningskurserna från Yahoo
        try:
            daily = X.closes(gaps, (now - timedelta(days=days + 10)).date().isoformat())
        except Exception:
            daily = {}
        for t, r in rows:
            if t in gaps:
                moves[t] = X.move_since([(d + " 23:59", px, None) for d, px in daily.get(t, [])], r, C.market_of(t), last_price(t), now)
    for t, r in sorted(rows, key=lambda x: (x[1].get("surprise") is None, -(x[1].get("surprise") or 0), x[0])):
        m = moves[t]
        sup = f"{r['surprise']:+.1f} %".replace(".", ",") if r.get("surprise") is not None else "–"
        est = f"{r['est']:.2f}".replace(".", ",") if r.get("est") is not None else "–"
        print(f"  {short(t):9} {r['date']} {sup:>9}  EPS {r['actual']:.2f}".replace(".", ",") + f" mot {est}".ljust(13)
              + (f" kursen {pct(m['move'])} sedan stängningen {m['base']}" if m else " kursen: saknas"))
    print("Bara bevakade aktier. En liten väntad vinst ger stora procenttal, och engångsposter är inte bortrensade.")


def insyn(name):
    """En persons hela historik i FI:s insynsregister: per år och bolag, och vilka månader köpen brukar komma."""
    from bot import data as D
    try:
        rows = [r for r in D.fetch_insider_person(name) if not D.insider_void(r)]
    except Exception as ex:
        sys.exit(f"FI svarade inte: {ex}")
    if not rows:
        sys.exit(f'Inga poster för "{name}". Skriv namnet som i FI:s register (q.py ticker visar det), t.ex. q.py insyn "Marcus Wallenberg"')
    people = sorted({r["person"] for r in rows})
    print(f"{', '.join(people[:3])}: {len(rows)} poster {rows[-1]['published'][:10]} till {rows[0]['published'][:10]} (FI:s insynsregister)")
    by = {}
    for r in rows:
        typ = r["type"].lower()
        side = "köp" if "förvärv" in typ else "sälj" if "avyttring" in typ else None
        if side:
            e = by.setdefault((r["published"][:4], r["issuer"], r["currency"]), {"köp": 0, "sälj": 0, "n": 0, "months": set(), "via": set()})
            e[side] += r["value"]
            e["n"] += 1
            if side == "köp" and r["value"] > 0:
                e["months"].add(int(r["published"][5:7]))
                if r.get("reporter"):
                    e["via"].add(r["reporter"])
    for (year, issuer, cur), e in sorted(by.items(), reverse=True)[:14]:
        via = f" · via närstående {', '.join(sorted(e['via']))}" if e["via"] else ""
        months = f" · köpmånader {', '.join(str(m) for m in sorted(e['months']))}" if e["months"] else ""
        amounts = f"köp {e['köp']:>13,.0f} sälj {e['sälj']:>13,.0f}".replace(",", " ")
        print(f"  {year} {cut(issuer, 28):28} {amounts} {cur} ({e['n']} poster){months}{via}")
    buy_years = {}
    for (year, _, _), e in by.items():
        for m in e["months"]:
            buy_years.setdefault(m, set()).add(year)
    routine = [f"månad {m}: {', '.join(sorted(ys))}" for m, ys in sorted(buy_years.items()) if len(ys) >= 3]
    print("Köp samma månad minst tre olika år (rutin?): " + (" · ".join(routine) if routine else "nej"))
    print("Senaste:")
    print("\n".join(insider_lines(rows, 6)))


def events(typ=None, days=7, strong=False):
    con = store.connect()
    sql = "SELECT ts, ticker, type, strong, price, why FROM events WHERE ts>=?"
    args = [since(days)]
    if typ:
        sql += " AND type=?"
        args.append(typ)
    if strong:
        sql += " AND strong=1"
    rows = con.execute(sql + " ORDER BY ts DESC LIMIT 25", args).fetchall()
    total = con.execute("SELECT count(*) FROM events WHERE ts>=?", (since(days),)).fetchone()[0]
    print(f"{len(rows)} av {total} händelser senaste {days} dagarna" + (f" (typ {typ})" if typ else ""))
    if typ == "rapportutfall":
        print("  (bara utfall som gav en trigger. Alla utfall: q.py utfall)")
    own = H.mine()
    for r in rows:
        why = H.neutral(r["why"], r["ticker"], own)
        strong = r["strong"] and why == r["why"]      # ! på en innehavstrigger bara för den som äger aktien
        print(f"  {r['ts']} {'!' if strong else '-'} {short(r['ticker'])} [{r['type']}] @ {r['price']:.2f} {cut(why, 80)}")


def news(t=None, days=2):
    con = store.connect()
    sql, args = "SELECT id, ts, source, ticker, title FROM news WHERE ts>=? AND source != '?'", [since(days)]
    if t:
        t = t.upper()
        t = t + ".ST" if t not in C.WATCHLIST and (t + ".ST" in C.WATCHLIST or t + ".ST" in DC.news_tickers()) else t
        sql += " AND ticker=?"
        args.append(t)
    for n in con.execute(sql + " ORDER BY ts DESC LIMIT 20", args):
        print(f"  {n['id']} {n['ts']} {short(n['ticker'])} [{n['source']}] {cut(n['title'], 90)}")


def sec_cmd(t, n=0):
    """q.py sec NVDA: bolagets 8-K och Form 4 i 45 dagar. q.py sec NVDA 2: pressmeddelandet i rad 2."""
    if not t:
        sys.exit("Använd: q.py sec TICKER [N]")
    rows = SEC.recent(t, 45)
    if not rows:
        print(f"Inga 8-K eller Form 4 för {t} de senaste 45 dagarna" + ("" if SEC.agent() else " (ingen kontaktuppgift till SEC är satt, så inget hämtas)"))
        return
    if not n:
        print(f"{t} hos SEC, nyaste först:\n" + "\n".join(SEC.lines(t, 45)))
        return
    if not 1 <= n <= len(rows) or rows[n - 1]["form"] != "8-K":
        sys.exit(f"Nej: rad {n} är ingen 8-K")
    print(f"{t} 8-K {rows[n - 1]['date']}: {SEC.items_text(rows[n - 1]['items'])}\n")
    print(SEC.press_release(rows[n - 1]))


def read(nid):
    r = store.connect().execute("SELECT * FROM news WHERE id=?", (nid,)).fetchone()
    if not r:
        sys.exit("Hittade ingen nyhet med det id:t")
    print(f"{r['title']}\n{r['link']}\n")
    text = r["text"] or ""
    if len(text) < MIN_TEXT or text.startswith("(kunde inte"):      # ticken hämtar bara sex texter per körning
        try:
            from bot import extras as X
            fetched = X.article_text(r["link"])
            if len(fetched) > len(text):
                text = fetched
                store.set_news_text(nid, text)
        except Exception as ex:
            text = text or f"(kunde inte hämta texten: {ex})"
    print((text or "(ingen text sparad)")[:MAX_TEXT])


def cand_line(cands) -> str:
    """Lägesraden: insynsköp, sedan de tre främsta per börs. En stängd börs visar sin senaste handelsdag."""
    parts = [f"{short(c['ticker'])} {cut(c['why'], 40)}" for c in cands if "chg" not in c][:2]
    for m in C.MARKETS:
        rows = [c for c in cands if "chg" in c and c["market"] == m]
        if rows:
            parts.append(C.MARKETS[m]["name"] + ("" if rows[0].get("live") else " (stängd)") + ": "
                         + ", ".join(f"{short(c['ticker'])} {pct(c.get('rel', c['chg']))} v{c['vol_ratio']:.1f}x" for c in rows[:3]))
    return " · ".join(parts)


def candidates():
    cj = C.DATA / "candidates.json"
    if not cj.exists():
        print("Inga kandidater än. Kör .venv/bin/python -m bot.discover --force")
        return
    cd = json.loads(cj.read_text(encoding="utf-8"))
    print(f"Kandidater {cd['ts']} (bevakar {len(C.WATCHLIST)} av max {C.WATCH_MAX}). Lägg till: trade.py watch add TICKER \"sökord\" \"motivering\"")
    cands = cd.get("candidates", [])
    con = store.connect()

    def heads(ticker, days, per):
        for n in con.execute("SELECT id, source, title FROM news WHERE ticker=? AND ts>=? "
                             "ORDER BY ts DESC, CASE WHEN source='Yahoo' THEN 1 ELSE 0 END LIMIT ?", (ticker, since(days), per)):
            print(f"      {n['id']} [{n['source']}] {cut(n['title'], 90)}")
    for c in [c for c in cands if "chg" not in c]:
        print(f"  {c.get('ticker') or '(ingen ticker)':12} {cut(c['name'], 30):30} {c['why']}")
        for p in c.get("people", []):           # vem som köpt: posterna ligger också i tabellen insider (q.py ticker)
            print(f"      {cut(p['who'], 90)} {p['kr']:,.0f} kr netto".replace(",", " ")
                  + (f" (internt: {' och '.join(p['sellers'])} sålde lika mycket samma dag)" if p.get("sellers") else ""))
        if c.get("ticker"):                     # orsaken bredvid köpet
            heads(c["ticker"], C.CAND_INSIDER_NEWS_DAYS, C.CAND_INSIDER_NEWS_PER)
    for m in C.MARKETS:
        rows = [c for c in cands if "chg" in c and c["market"] == m]
        if not rows:
            continue
        live = rows[0].get("live")
        print(f"{C.MARKETS[m]['name']} " + ("idag, mot index, volym mot normalt så här dags:" if live
                                            else "(stängd), senaste handelsdagen:"))
        for c in rows:
            print(f"  {c['ticker']:12} {cut(c['name'], 30):30} {c['why']} {pct(c.get('rel', c['chg']))} "
                  f"v{c['vol_ratio']:.1f}x oms {c['turnover_m']} M/dag")
            heads(c["ticker"], C.CAND_NEWS_DAYS, C.CAND_NEWS_PER)
    for c in cd.get("stale", []):
        print(f"  inaktiv {c['ticker']}: {c['why']}")


def learn():
    lj = json.loads((C.DATA / "learn.json").read_text(encoding="utf-8")) if (C.DATA / "learn.json").exists() else {}
    print(f"{lj.get('n_events', 0)} händelser, {lj.get('n_measured', lj.get('n_events', 0))} mätta (en per typ, aktie och dag), uppdaterat {lj.get('generated', '–')}")
    for r in lj.get("types", []):
        cells = "  ".join(f"{k} {pct(r[k]['avg'], 2)} n={r[k]['n']}" if r[k]["avg"] is not None else f"{k} –" for k in ("1h", "eod", "1d", "3d"))
        print(f"  {r['type']:14} {r['n']:>4}  {cells}")


def journal(n=5):
    for e in journal_entries()[-n:]:
        print(cut(e, 600) + "\n")


def evaluate():
    """Mina egna affärer mot index, per position, verktyg och skäl, och besluten att avstå."""
    rv = review.run(latest())
    if not rv["positions"]:
        print("Inga affärer än.")
        skips(rv)
        if B.engine():
            veto_review()                          # ett veto före första köpet ska synas ändå
        return
    print("Positioner (resultat efter avgifter, index under samma tid):")
    for r in rv["positions"]:
        span = f"{r['opened'][:10]}–{r['closed'][:10] if r['closed'] else 'öppen'}"
        print(f"  {short(r['ticker'])[:22]:22} {r['kind']:11} {span:22} {r['pnl']:+8.0f} kr {pct(r['ret'], 2):>8} "
              f"{r['index']} {pct(r['bench'], 2):>8} alfa {pct(r['alpha'], 2):>8}  [{r['why']}] {cut(r['reason'], 50)}")
    for title, key in (("Per verktyg", "by_kind"), ("Per skäl (grovt, ur min egen motivering)", "by_why")):
        print(title + ":")
        for g in rv[key]:
            lvl = f"  nivå {g['level']}: insats upp till {g['size']:.0%}" if "level" in g else ""
            print(f"  {g['name']:18} {g['n']} st  {g['pnl']:+8.0f} kr  alfa i snitt {pct(g['alpha'], 2):>8}  slog index {g['beat']} av {g['measured']}{lvl}")
    print("Per marknad (verktyg och skäl inom varje börs):")
    for m in rv["by_market"]:
        print(f"  {m['name']:18} {m['n']} st  {m['pnl']:+8.0f} kr  alfa i snitt {pct(m['alpha'], 2):>8}  slog index {m['beat']} av {m['measured']}")
        for g in m["by_kind"] + m["by_why"]:
            print(f"    {g['name']:18} {g['n']} st  {g['pnl']:+8.0f} kr  alfa i snitt {pct(g['alpha'], 2):>8}  slog index {g['beat']} av {g['measured']}")
    hypotheses(rv.get("by_hyp") or [])
    try:
        timing(review.entry_timing(rv["positions"]))
    except Exception as ex:                       # databasen svarar inte: resten av utvärderingen gäller ändå
        print(f"Hur sent kom jag in: kunde inte läsa nyckeltalen ({ex})")
    print("Få affärer säger lite. S&P 500 räknas i dollar, mina siffror i kronor.")
    skips(rv)
    sales(rv)
    if B.engine():
        veto_review()


def veto_review():
    """Forskningsmomentum: vad LLM-lagret tillför. Kontot mot Skuggan (samma regel utan veton), och varje veto mot
    aktien som ersatte den, från vetots kurs till månadens slut."""
    d = latest()
    base, fx = league_mod.prices_from(d)
    pair = [league_mod.one(b, d, base, fx) for b in B.ENGINE_BOTS]
    print("Regeln med och utan veton (från var sin start): " + " · ".join(f"{r['name']} {pct(r['return'], 2)} ({r['equity']:,.0f} kr)".replace(",", " ") for r in pair))
    try:
        rv = DC.review()
    except Exception as ex:
        print(f"Veton: kunde inte hämta kurserna ({ex})")
        return
    if not rv["n"]:
        print("Veton: inga än.")
        return
    print("Veton (struken aktie mot ersättaren, från vetot till månadens slut):")
    for r in rv["rows"]:
        a, b = (pct(r["ret"], 1) if r["ret"] is not None else "–"), (pct(r["repl_ret"], 1) if r["repl_ret"] is not None else "–")
        verdict = "–" if r["gain"] is None else ("rätt" if r["gain"] > 0 else "fel") + f" ({pct(r['gain'], 1)})"
        print(f"  {r['ts'][:10]} {short(r['ticker']):10} {a:>7}  mot {short(r['replaced_by'] or 'kassa'):10} {b:>7}  {verdict}{' · pågår' if r['open'] else ''}{'' if r.get('own', True) else ' · praktiskt, räknas inte'}  {cut(r['reason'], 70)}")
    if rv["measured"]:
        print(f"  {rv['right']} av {rv['measured']} egna veton var rätt, i snitt {pct(rv['avg_gain'], 2)} för ersättaren. Dra inga slutsatser före ett trettiotal.")


def hypotheses(rows):
    """Utfallet per hypotes (H1, H2 … i motiveringen): köpen mot index och de avstådda åt affärens håll."""
    if not rows:
        return
    print(f"Per hypotes (ur motiveringen; köp mot index, avstådda efter {C.SKIP_DAYS} handelsdagar, en affär kan nämna flera):")
    for h in rows:
        parts = []
        if (g := h["bought"]):
            parts.append(f"köp {g['n']} st {g['pnl']:+.0f} kr, alfa i snitt {pct(g['alpha'], 2)}, slog index {g['beat']} av {g['measured']}")
        if (k := h["skipped"]):
            parts.append(f"avstod {k['n']} st, i snitt {pct(k['edge'], 2)}, missade {k['missed']}, rätt {k['right']}"
                         + (f" ({h['open']} pågår)" if h["open"] else ""))
        print(f"  {h['name']:4} " + " · ".join(parts))


def sales(rv):
    """Varje försäljning och vad underliggande gjorde sedan, åt postens håll: sålde jag för tidigt?"""
    so = rv["sales"]
    if not so["rows"]:
        return
    print(f"Efter försäljning (underliggande mot index åt postens håll, {C.SKIP_DAYS} handelsdagar efter säljet, * = pågår):")
    for r in so["rows"][-12:]:
        print(f"  {r['ts'][:10]} {short(r['ticker'])[:10]:10} {pct(r['edge'], 2):>8}{' ' if r['done'] else '*'} {r['verdict']:14} "
              f"[{r['why']}] {cut(r['reason'], 60)}")
    print("Per säljskäl:")
    for g in so["by_why"]:
        print(f"  {g['name']:18} {g['n']} st  i snitt {pct(g['edge'], 2):>8}  för tidigt {g['missed']}, rätt att sälja {g['right']}")


def timing(rows):
    """Hur sent kom jag in: hur långt aktien redan gått åt affärens håll samma dag när köpet fylldes."""
    ts = review.timing_summary(rows)
    if not ts:
        return
    print(f"Hur sent kom jag in ({ts['n']} köp med nyckeltal): aktien hade i snitt gått {pct(ts['pre'])} åt mitt håll vid köpet, "
          f"resten av dagen gav {pct(ts['rest'])}"
          + (f". Av dagens rörelse hade {ts['share']:.0%} redan skett (median, {ts['share_n']} dagar som slutade åt mitt håll)" if ts["share"] is not None else ""))
    for name, g in ((f"sena köp (redan minst {review.LATE_MOVE:.0%})", ts["late"]), ("övriga", ts["early"])):
        if g["n"]:
            print(f"  {name:28} {g['n']} st  alfa i snitt {pct(g['alpha'], 2):>8}  slog index {g['beat']} av {g['measured']}")
    late = sorted((r for r in rows if r.get("pre") is not None), key=lambda r: -r["pre"])[:6]
    print("  senast in: " + " · ".join(f"{short(r['ticker'])[:14]} {pct(r['pre'])} före, {pct(r['rest'])} efter"
                                       + (f", 5 d {pct(r['t5'])}" if r.get("t5") is not None else "") for r in late))


def skips(rv):
    """Beslut att avstå (trade.py skip) och vad som hände sedan, åt det håll affären hade gått."""
    sk = rv["skips"]
    if not sk["rows"]:
        print("Avstådda beslut: inga mätta än (trade.py skip, mäts från dagen efter).")
        return
    print(f"Avstådda beslut (mot index åt affärens håll efter {C.SKIP_DAYS} handelsdagar, * = pågår):")
    for r in sk["rows"][-12:]:
        print(f"  {r['ts'][:10]} {short(r['ticker'])[:10]:10} {'upp' if r['dir'] > 0 else 'ned':3} {pct(r['edge'], 2):>8}"
              f"{' ' if r['done'] else '*'} {r['verdict']:14} [{r['why']}] {cut(r['reason'], 60)}")
    print("Per skäl:")
    for g in sk["by_why"]:
        print(f"  {g['name']:18} {g['n']} st  i snitt {pct(g['edge'], 2):>8}  missade {g['missed']}, rätt att avstå {g['right']}")
    print("Per marknad:")
    for m in sk.get("by_market", []):
        print(f"  {m['name']:18} {m['n']} st  i snitt {pct(m['edge'], 2):>8}  missade {m['missed']}, rätt att avstå {m['right']}")
        for g in m["by_why"]:
            print(f"    {g['name']:18} {g['n']} st  i snitt {pct(g['edge'], 2):>8}  missade {g['missed']}, rätt att avstå {g['right']}")


def calendar(days=14):
    """Tunga makrobesked framåt (Yahoo). ! = flyttar index, trade.py varnar för hävstång dygnet före."""
    evs = MC.upcoming(MC.cached(), days=days)
    if not evs:
        print("Inga händelser i kalendern (kör tick.py --force).")
    for e in evs:
        extra = " · ".join(x for x in (f"avser {e['period']}" if e["period"] else "", f"väntat {e['expected']}" if e["expected"] is not None else "",
                                       f"förra {e['last']}" if e["last"] is not None else "") if x)
        print(f"  {'!' if e['tier'] == 1 else ' '} {MC.when_text(e):16} {e['label']:26} {extra}")
    print("Riksbanken syns bara om Yahoo listar mötet.")


def options(t=None):
    """Optionsflödet för amerikanska aktier: put/call-kvot, volym mot egen median och ovanliga kontrakt."""
    block = json.loads(OF.FLOW.read_text(encoding="utf-8")) if OF.FLOW.exists() else {}
    rows = [(k, v) for k, v in block.get("tickers", {}).items() if not t or k == t.upper()]
    print(f"Optionsflöde {str(block.get('ts', '–'))[:16].replace('T', ' ')} ({C.OPT_EXPIRIES} närmaste förfall)")
    for k, v in sorted(rows, key=lambda kv: -(kv[1]["call_vol"] + kv[1]["put_vol"])):
        ratio = f"{v['vol_ratio']}x normalt" if v.get("vol_ratio") else "för lite historik"
        print(f"  {k:6} köp {v['call_vol']:>8,} sälj {v['put_vol']:>8,}  P/C {v['pc'] if v['pc'] is not None else '–':<5} {ratio}".replace(",", " ")
              + ("" if v.get("oi_seen") else "  (öppna kontrakt saknas hos Yahoo just nu)"))
        for u in v.get("unusual", []):
            print(f"         ovanligt: {OF.describe(u)}")
    print("Volymen säger inte om någon köpte eller sålde kontraktet. En ledtråd, inget bevis.")


def last_price(t):
    """Senaste kursen ur ticken för en bevakad aktie, annars None."""
    return next((s.get("last") for s in latest().get("signals", []) if s.get("ticker") == t), None)


def nav(t=None):
    """Substansvärde och rabatt. Utan ticker: alla bolag på en rad var. Med ticker: bolagets mätningar bakåt."""
    block = NAV.load()
    if not block.get("companies"):
        print("Inga substansvärden hämtade än. Ticken hämtar dem från MFN var sjätte timme.")
        return
    if t:
        key = NAV.find(t)
        s = NAV.status(key, price=last_price(key), block=block) if key else {}
        if not s:
            print(f"Inget substansvärde för {t}. Bolag: " + " ".join(short(k) for k in NAV.COMPANIES))
            return
        print(f"{short(key)} {s['name']}: {NAV.text(s)}")
        for p in [p for p in block["companies"][key]["points"] if p.get("disc") is not None][-24:]:
            print(f"  {p['date']}  substans {p['nav']:>8g}  kurs {p['price']:>8.2f}  {NAV._f(p['disc']):>6} %")
        print(f"Källa: {s['url']}")
        return
    print("Substansvärde per aktie ur bolagens egna pressmeddelanden (MFN). − är rabatt, + premie. Hämtat " + (block.get("ts") or "")[:16].replace("T", " "))
    rows = [NAV.status(k, price=last_price(k), block=block) for k in NAV.COMPANIES]
    for s in sorted((s for s in rows if s), key=lambda s: s["now"] if s["now"] is not None else s["then"]):
        print(f"  {short(s['ticker']):7} {NAV.text(s)}")
    print("Värdet är från datumet i parentes, kursen är dagens: efter en stor rörelse stämmer rabatten nu sämre.\n"
          "Bolagen räknar olika, så jämför ett bolag med sin egen historik (q.py nav TICKER).")


def talk():
    """Rundans senaste tankar och de senaste frågorna till boten med svar."""
    tj = C.bot_dir() / "talk.json"
    t = json.loads(tj.read_text(encoding="utf-8")) if tj.exists() else {}
    th = t.get("thoughts")
    if th:
        print(f"Tankar {th['written'][:16].replace('T', ' ')}\n  övervägde: {th['considered']}\n  valde bort: {th['rejected']}\n  saknar: {th['wish']}")
    for q in t.get("questions", [])[-5:]:
        print(f"[{q['id']}] {q['asked'][:16].replace('T', ' ')} {q['q']}\n  " + (f"svar: {q['a']}" if q.get("a") else "(obesvarad)"))
    if not t:
        print("Inga tankar eller frågor än.")


def sql(q):
    con = cloud.connect(readonly=True) if cloud.enabled() else sqlite3.connect(f"file:{store.DB}?mode=ro", uri=True)
    try:
        cur = con.execute(q)
    except Exception as ex:                       # ett fel i frågan: en rad, inte en lång traceback
        msg = str(ex).strip().splitlines()[0] if str(ex).strip() else type(ex).__name__
        sys.exit(f"SQL-fel: {msg}. Tabellerna och kolumnerna står i supabase/migrations/ och bot/store.py")
    cols = [c[0] for c in cur.description]
    print(" | ".join(cols))
    for row in cur.fetchmany(50):
        print(" | ".join(cut(v, 60) for v in row))


def league():
    """Botligan: alla botar från sin egen start, mot index under samma tid."""
    from bot import league as LG
    print(f"{'bot':16} {'start':10} {'värde':>8} {'totalt':>8} {'månad':>7} {'mot index':>9} {'affärer':>7}  innehav")
    for r in LG.standings(latest()):
        if r.get("error"):
            print(f"{r['name']:16} fel: {r['error']}")
            continue
        hold = ", ".join(short(p["ticker"]) for p in r["positions"][:5]) or "bara kassa"
        print(f"{r['name'] + ' (' + r['kind'] + ')':16} {r['start'] or 'ej start':10} {r['equity']:>8,.0f} {pct(r['return']):>8} "
              f"{r['month_pnl']:>+7,.0f} {pct(r['alpha']):>9} {r['trades']:>7}  {cut(hold, 60)}".replace(",", " "))
    print("Mot index = totalt minus snittet av OMXS30 och S&P 500 under samma tid (S&P i dollar). Få affärer säger lite.")


if __name__ == "__main__":
    a = B.take_flag(sys.argv[1:])
    cmd = a[0] if a else "brief"
    if cmd == "brief":
        brief()
    elif cmd == "ticker":
        ticker(a[1], int(a[2]) if len(a) > 2 else 5)
    elif cmd == "events":
        rest = [x for x in a[1:] if x != "--strong"]
        typ = next((x for x in rest if not x.isdigit()), None)
        days = next((int(x) for x in rest if x.isdigit()), 7)
        events(typ, days, "--strong" in a)
    elif cmd == "utfall":
        utfall(int(a[1]) if len(a) > 1 else 30)
    elif cmd == "news":
        rest = a[1:]
        t = next((x for x in rest if not x.isdigit()), None)
        days = next((int(x) for x in rest if x.isdigit()), 2)
        news(t, days)
    elif cmd == "read":
        read(a[1])
    elif cmd == "sec":
        sec_cmd(a[1].upper() if len(a) > 1 else "", int(a[2]) if len(a) > 2 else 0)
    elif cmd == "insyn":
        insyn(" ".join(a[1:]))
    elif cmd == "learn":
        learn()
    elif cmd == "candidates":
        candidates()
    elif cmd == "talk":
        talk()
    elif cmd == "eval":
        evaluate()
    elif cmd == "calendar":
        calendar(int(a[1]) if len(a) > 1 else 14)
    elif cmd == "options":
        options(a[1] if len(a) > 1 else None)
    elif cmd == "nav":
        nav(a[1] if len(a) > 1 else None)
    elif cmd == "journal":
        journal(int(a[1]) if len(a) > 1 else 5)
    elif cmd == "sql":
        sql(a[1])
    elif cmd == "health":
        health()
    elif cmd == "bots":
        league()
    else:
        print(__doc__)

#!/usr/bin/env python3
"""Kort och snabb åtkomst till allt Yolobot vet, utan att fylla kontexten. Varje kommando har ett tak på antal rader.

  python q.py                      brief: läget just nu på ca 40 rader (börja alltid här)
  python q.py ticker NVDA [dagar]  allt om en aktie: kurs per dag, händelser, nyheter, insyn, blankning, rapport
  python q.py events [typ] [dagar] [--strong]   loggade triggers, t.ex. "q.py events insyn 14"
  python q.py news [TICKER] [dagar]             nyhetsrubriker med id
  python q.py read ID              brödtexten för en nyhet (max 4 000 tecken)
  python q.py learn                vad varje signaltyp gav hittills
  python q.py candidates           aktier utanför bevakningslistan som sticker ut (screener + insyn)
  python q.py journal [antal]      senaste dagboksraderna (standard 5)
  python q.py talk                 rundans tankar och frågorna till boten med svar
  python q.py eval                 mina egna affärer mot index, per verktyg och skäl
  python q.py calendar [dagar]     tunga makrobesked framåt (Fed, KPI, jobbrapport, KPIF)
  python q.py options [TICKER]     optionsflödet i USA: put/call, volym och ovanliga kontrakt
  python q.py sql "SELECT ..."     egen fråga mot data/yolobot.db (skrivskyddad, max 50 rader)
  python q.py bots                 botligan: alla botar från sin egen start, mot index under samma tid

  --bot ID väljer bot: main (Termy, standard), fri, tes, momentum, index. Samma som STOCKBOT_PORTFOLIO.
  Marknadsdatan är gemensam. Portfölj, dagbok, frågor och eval gäller den valda boten.

Tabeller i databasen: signals, events, news, insider, macro. Se bot/store.py.
"""
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta

from bot import bots as B, cloud, config as C, exits as EX, hours, instruments as I, ledger as L, macrocal as MC, optflow as OF, review, store, wake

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


HELD_RE = re.compile(r",? och vi har en position( i den)?")


def neutral(why: str) -> str:
    """Triggertext utan Termys innehav, för de andra botarna: de ska inte veta vad någon annan bot äger."""
    return why if B.current() == "main" else HELD_RE.sub("", why)


def own_triggers(trig: list) -> list:
    if B.current() == "main":
        return trig
    return [{**t, "why": neutral(t["why"]), "strong": t.get("strong") and not t.get("held")} for t in trig]


def journal_entries():
    p = C.bot_dir() / "journal.md"
    if not p.exists():
        return []
    return [e.strip() for e in re.split(r"\n(?=\*\*\d{4}-\d\d-\d\d \d\d:\d\d\*\*)", p.read_text(encoding="utf-8")) if e.strip()]


# --- brief ---------------------------------------------------------------------------------------------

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
    m_start = float(prev[-1]["equity"]) if prev else C.START_CASH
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
    werr = wake.last_error() if main else None
    if werr:
        out.append(f"VARNING: extra rundor startar inte ({werr['ts']}): {cut(werr['msg'], 90)}")
    goal = " av 1 000 kr" if main else " kr"
    out.append(f"Portfölj {eq:,.0f} kr ({pct(eq / C.START_CASH - 1, 2)}) · kassa {cash:,.0f} · månad {eq - m_start:+,.0f}{goal}"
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
    for o in L.orders():
        if o["status"] == "väntar":
            out.append(f"  väntar {o['id']} {o['side']} {short(o['ticker'])} {o['amount'] or o['qty']} · {cut(o['reason'], 60)}")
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
        out.append("Insynsköp: " + " · ".join(f"{short(i['ticker'])} {i['role']} {i['value']:,.0f} {i['currency']}".replace(",", " ")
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
    for e in con.execute("SELECT ts, type, why FROM events WHERE ticker=? ORDER BY ts DESC LIMIT 8", (t,)):
        print(f"  händelse {e['ts']} [{e['type']}] {cut(neutral(e['why']), 90)}")
    for n in con.execute("SELECT id, ts, source, title FROM news WHERE ticker=? ORDER BY ts DESC LIMIT 5", (t,)):
        print(f"  nyhet {n['id']} {n['ts']} [{n['source']}] {cut(n['title'], 80)}")
    for i in con.execute("SELECT published, role, type, value, currency FROM insider WHERE ticker=? ORDER BY published DESC LIMIT 5", (t,)):
        print(f"  insyn {i['published'][:16]} {i['role']} {i['type']} {i['value']:,.0f} {i['currency']}".replace(",", " "))
    d = latest()
    if t in d.get("shorts", {}):
        print(f"  blankat {d['shorts'][t]['pct']} % ({d['shorts'][t]['date']})")
    e = json.loads((C.DATA / "earnings.json").read_text(encoding="utf-8")).get(t) if (C.DATA / "earnings.json").exists() else None
    if e:
        print(f"  rapport {e}")
    a = json.loads((C.DATA / "attention.json").read_text(encoding="utf-8")).get(t) if (C.DATA / "attention.json").exists() else None
    if a:
        print(f"  Wikipedia igår {a['yesterday']} visningar, {a['ratio']}x normalt")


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
    for r in rows:
        strong = r["strong"] and (B.current() == "main" or neutral(r["why"]) == r["why"])   # ! bara för Termys innehav: visas inte
        print(f"  {r['ts']} {'!' if strong else '-'} {short(r['ticker'])} [{r['type']}] @ {r['price']:.2f} {cut(neutral(r['why']), 80)}")


def news(t=None, days=2):
    con = store.connect()
    sql, args = "SELECT id, ts, source, ticker, title FROM news WHERE ts>=? AND source != '?'", [since(days)]
    if t:
        t = t.upper()
        t = t + ".ST" if t not in C.WATCHLIST and t + ".ST" in C.WATCHLIST else t
        sql += " AND ticker=?"
        args.append(t)
    for n in con.execute(sql + " ORDER BY ts DESC LIMIT 20", args):
        print(f"  {n['id']} {n['ts']} {short(n['ticker'])} [{n['source']}] {cut(n['title'], 90)}")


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
    for c in [c for c in cands if "chg" not in c]:
        print(f"  {c.get('ticker') or '(ingen ticker)':12} {cut(c['name'], 30):30} {c['why']}")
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
            for n in con.execute("SELECT id, source, title FROM news WHERE ticker=? AND ts>=? "
                                 "ORDER BY ts DESC, CASE WHEN source='Yahoo' THEN 1 ELSE 0 END LIMIT ?",
                                 (c["ticker"], since(C.CAND_NEWS_DAYS), C.CAND_NEWS_PER)):
                print(f"      {n['id']} [{n['source']}] {cut(n['title'], 90)}")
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
    print("Få affärer säger lite. S&P 500 räknas i dollar, mina siffror i kronor.")
    skips(rv)
    sales(rv)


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
    elif cmd == "news":
        rest = a[1:]
        t = next((x for x in rest if not x.isdigit()), None)
        days = next((int(x) for x in rest if x.isdigit()), 2)
        news(t, days)
    elif cmd == "read":
        read(a[1])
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
    elif cmd == "journal":
        journal(int(a[1]) if len(a) > 1 else 5)
    elif cmd == "sql":
        sql(a[1])
    elif cmd == "bots":
        league()
    else:
        print(__doc__)

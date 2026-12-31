#!/usr/bin/env python3
"""Körs var 15:e minut vardagar 09–22 (launchd, se schedule.py). Gör något bara när Stockholm eller New York är öppen.
Ingen AI här: hämtar data, fyller väntande ordrar, kollar stopp, räknar signaler och skriver data/latest.json."""
import json
import os
import sys
from datetime import datetime

from bot import config as C, data as D, edge as E, rotate, store, extras as X, hours, instruments as I, ledger as L, wake
from bot import bots as B, cloud, conds as CO, decil as DC, discover, exits as EX, files, held as H, lock, macrocal as MC, nav as NAV, optflow as OF, reddit as RD, rulebots as RB, sec as SEC



def log(msg):
    C.DATA.mkdir(exist_ok=True)
    rotate.logs()
    line = f"{datetime.now(C.TZ):%Y-%m-%d %H:%M} {msg}"
    print(line)
    with (C.DATA / "tick.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_insider():
    """FI är långsamt, så insynsdata hämtas högst en gång i timmen och cachas."""
    cache = C.DATA / "insider.json"
    if cache.exists() and datetime.now().timestamp() - cache.stat().st_mtime < 55 * 60:
        return json.loads(cache.read_text(encoding="utf-8"))
    try:
        rows = D.match_insider(D.fetch_insider())
        files.write(cache, json.dumps(rows, ensure_ascii=False))
        return rows
    except Exception as ex:
        log(f"insyn misslyckades: {ex}")
        return json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else []


def main(force=False):
    """En tick i taget: den schemalagda ticken och en beslutsrundas `--force` får aldrig fylla samma order samtidigt."""
    with B.use("main"), lock.held():   # Termy först och som main, oavsett STOCKBOT_PORTFOLIO i miljön
        _run(force)


def book(prices, live, fx, open_mkts, tag="", stats=None):
    """Bokföringen för den bot som gäller (bot/bots.py): prissätt derivat som ägs eller väntar, fyll väntande order,
    stopp och utgångar. Arbetar på kopior av prices och live, så att en bots derivat aldrig syns i en annans kurser."""
    prices, live = dict(prices), set(live)
    _, pos = L.state()
    reg = I.load()
    active = set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"}
    for iid in active & set(reg):
        if reg[iid]["underlying"] in live and I.knockout_check(iid, reg[iid], prices, fx) is not None:
            reg = I.load()
            log(f"{tag}KNOCK-OUT {iid}, restvärde {reg[iid]['knocked']} kr per enhet")
        q = I.quote(iid, reg[iid], prices, fx)
        if q is not None:
            prices[iid] = q
            if reg[iid]["underlying"] in live:
                live.add(iid)
    quotes = {iid: prices[iid] for iid in active & set(reg) if iid in prices}

    # villkorade köp: de som inte uppfyller sina villkor väntar kvar, och de som gått ut makuleras (bot/conds.py)
    hold, lines = CO.sweep(stats or {}, live)
    for line in lines:
        log(tag + line)
    filled = L.fill_pending({k: v for k, v in prices.items() if k in live}, fx, hold)
    for f in filled:
        log(f"{tag}FYLLD {f['side']} {f['qty']} {f['ticker']} @ {f['price']} {f['currency']} "
            f"(courtage {f['courtage_sek']} kr, växling {f['fx_fee_sek']} kr)")

    # stopp, bara i öppna marknader
    _, pos = L.state()
    pending = {(o["ticker"], o["side"]) for o in L.orders() if o["status"] == "väntar"}
    reg = I.load()
    plans = EX.load()
    before = json.dumps(plans, sort_keys=True)
    EX.prune(plans, set(pos) | {t for t, side in pending if side == "KÖP"})
    for tk, p in pos.items():
        px = prices.get(tk)
        if px is None or (tk, "SÄLJ") in pending:
            continue
        spec = reg.get(tk)
        is_open = I.tradable(spec, hours.is_open) if spec else p["market"] in open_mkts
        can_sell = is_open and tk in live
        plan = EX.touch(plans, tk, p, px if tk in live else None)
        if spec and spec["kind"] == "option" and I.years_to_expiry(spec) == 0:
            L.add_order(tk, "SÄLJ", p["qty"], f"Förfall: avräknas till inneboende värde {px:.2f} kr/kontrakt")
            log(f"{tag}FÖRFALL {tk}")
            continue
        if spec and spec.get("knocked") is not None:
            L.add_order(tk, "SÄLJ", p["qty"], "Knock-out: mini future stoppad, restvärde löses in")
            continue
        stop = EX.fixed_stop(p, plan)            # botens eget val på posten, annars grundregeln. None: inget stopp
        if stop is not None and can_sell and px <= p["avg_local"] * (1 - stop):
            L.add_order(tk, "SÄLJ", p["qty"], f"Stopp: {px:.2f} under -{stop:.0%} från inköpspris")
            log(f"{tag}STOPP utlöst {tk} @ {px:.2f}")
            continue
        und = EX.underlying(tk, spec)
        why = EX.check(plan, p, px, can_sell, und, prices.get(und),
                       und in live and C.market_of(und) in open_mkts)
        if why:
            L.add_order(tk, "SÄLJ", p["qty"], why)
            log(f"{tag}UTGÅNG {tk}: {why}")
    if json.dumps(plans, sort_keys=True) != before:
        EX.save(plans)
    return prices, live, quotes, pos, reg, filled


def other_tickers() -> set:
    """Det som botarna äger eller väntar på (för derivat: underliggande), och regelbotarnas fonder. Det som står
    utanför bevakningslistan behöver kurser till bokföringen."""
    out = set(RB.EXTRA)
    try:
        out |= DC.wanted()                         # månadens lista i forskningsmomentum: köpen räknas på dagens kurs
    except Exception as ex:
        log(f"kunde inte läsa månadens lista: {ex!r}")
    for b in B.ORDER:
        try:
            with B.use(b):
                _, pos = L.state()
                reg = I.load()
                for t in set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"}:
                    out.add(reg[t]["underlying"] if t in reg else t)
        except Exception as ex:
            log(f"[{B.name(b)}] kunde inte läsa innehaven: {ex!r}")
    return out


def _run(force=False):
    open_mkts = [m for m in C.MARKETS if hours.is_open(m)]
    if not force and not open_mkts:
        log("hoppar över, båda börserna stängda")
        return
    L.migrate_equity()
    benches = {m: C.MARKETS[m]["benchmark"] for m in C.MARKETS}
    # de andra botarnas innehav utanför bevakningslistan (och indexbotens fonder) behöver kurser men inga signaler
    extra = sorted(other_tickers() - set(C.WATCHLIST) - set(benches.values()))
    bars = D.fetch_bars(list(C.WATCHLIST) + list(benches.values()) + list(C.FX_TICKERS.values())
                         + list(C.INSIDER_FX.values()) + extra)
    fx = {cur: float(bars.pop(tk)["Close"].iloc[-1]) for cur, tk in C.FX_TICKERS.items() if tk in bars}
    missing_fx = sorted(set(C.FX_TICKERS) - set(fx))
    if missing_fx:                                 # Yahoo gav ingen växelkurs: förra tickens, annars kraschar värderingen
        old = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8")).get("fx", {}) if (C.DATA / "latest.json").exists() else {}
        fx = {**{k: v for k, v in old.items() if k in missing_fx}, **fx}
        log(f"växelkurs saknas för {', '.join(missing_fx)}, använder förra tickens")
    ins_fx = {**fx, **{cur: float(bars.pop(tk)["Close"].iloc[-1]) for cur, tk in C.INSIDER_FX.items() if tk in bars}}
    bench_bars = {m: bars.pop(tk, None) for m, tk in benches.items()}
    bench_px = {m: float(b["Close"].iloc[-1]) if b is not None else None for m, b in bench_bars.items()}
    prices = {k: float(v["Close"].iloc[-1]) for k, v in bars.items()}
    for m, tk in benches.items():                 # index kan vara underliggande för optioner/certifikat
        if bench_px.get(m):
            prices[tk] = bench_px[m]
    # Yahoo ligger efter (15 min i Stockholm). Vid dagens första tick är senaste stapeln gårdagens stängning.
    # Sådana kurser duger till värdering men aldrig till fyllning, stopp eller triggers.
    all_bars = {**bars, **{benches[m]: b for m, b in bench_bars.items() if b is not None}}
    live = D.live_tickers(all_bars)
    waiting = [t for t in C.WATCHLIST if C.market_of(t) in open_mkts and t not in live]
    if waiting:
        log(f"{len(waiting)} aktier saknar dagens kurs än: ingen fyllning, stopp eller trigger på dem")
    stuck, frozen = D.frozen(all_bars, live, open_mkts)      # efter raden ovan: de här har dagens kurs, men en gammal
    live -= stuck
    for m, at in frozen.items():
        log(f"KURSERNA STÅR STILLA i {C.MARKETS[m]['name']} sedan ca {at}: ingen fyllning, stopp eller trigger på dem")
    stats = {}                                    # dagens läge per underliggande, till villkorade köp
    for t, df in list(bars.items()) + [(benches[m], b) for m, b in bench_bars.items() if b is not None]:
        st = D.day_stats(df) if t in live else None
        if st:
            stats[t] = st
    extra_px = {t: prices[t] for t in extra if t in prices}
    for t in extra:                               # kurs till bokföringen, men inga signaler eller triggers
        bars.pop(t, None)
    base_prices, base_live = dict(prices), set(live)

    # Termy först, precis som före de andra botarna. Ett fel hos honom stoppar inte de andra, lika lite som tvärtom
    try:
        prices, live, quotes, pos, reg, filled = book(prices, live, fx, open_mkts, stats=stats)
    except Exception as ex:
        log(f"[{B.name('main')}] bokföringen misslyckades: {ex!r}")
        prices, live, quotes, filled = dict(base_prices), set(base_live), {}, []

    # sedan de andra botarna, var och en i sin egen portfölj och med sin egen kopia av kurserna
    books = {}
    for b in B.ORDER[1:]:
        try:
            with B.use(b):
                bp, blive, *_ = book(base_prices, base_live, fx, open_mkts, tag=f"[{B.name(b)}] ", stats=stats)
                books[b] = bp
                if b in B.RULE_BOTS:
                    for line in RB.run(b, {k: v for k, v in bp.items() if k in blive}, fx, open_mkts):
                        log(f"[{B.name(b)}] {line}")
        except Exception as ex:                   # en bot får aldrig stoppa de andras tick
            log(f"[{B.name(b)}] bokföringen misslyckades: {ex!r}")


    sig = D.signals(bars, bench_bars)
    raw_news = D.fetch_news()
    news = D.match_news(raw_news)
    seen = store.seen_news(n["link"] for n in news)
    new_news, dup = [], set()
    for n in news:
        if n["link"] and n["link"] not in seen and (n["link"], n["ticker"]) not in dup:
            dup.add((n["link"], n["ticker"]))
            new_news.append(n)
    insider = D.insider_clean(load_insider(), prices, ins_fx)   # SEK, och flaggan osäker, program eller intern
    store.put_insider(insider)

    # hela texten för nya, matchade nyheter (max 6 per körning): innehav först, sedan pressmeddelanden, sist Yahoo.
    # Resten hämtas när någon läser dem (`q.py read`).
    # innehavstriggers räknas på alla botars innehav. Vem som äger vad står i held_by och visas bara för ägaren
    held = H.by_bot(log)
    held_und = set().union(*held.values()) if held else set()
    new_news.sort(key=lambda n: (n["ticker"] not in held_und, n["source"] == "Yahoo"))
    for n in new_news[:6]:
        try:
            n["full_text"] = X.article_text(n["link"])
        except Exception as ex:
            n["full_text"] = f"(kunde inte hämta texten: {ex})"
    store.put_news(datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), new_news)
    try:
        upcoming = X.upcoming_earnings(4)
    except Exception as ex:
        upcoming = []
        log(f"rapportdatum misslyckades: {ex}")
    try:
        short_pos = X.shorts()
    except Exception as ex:
        short_pos = json.loads((C.DATA / "shorts.json").read_text(encoding="utf-8")) if (C.DATA / "shorts.json").exists() else {}
        log(f"blankning misslyckades: {ex}")

    triggers = []
    for s in sig:
        if s["market"] not in open_mkts or s["ticker"] not in live:
            continue
        if abs(s["rel"]) >= C.TRIG_REL_MOVE:
            triggers.append({"ticker": s["ticker"], "why": f"{s['rel']:+.1%} mot index"})
        if s["vol_ratio"] and s["vol_ratio"] >= C.TRIG_VOLUME_RATIO:
            triggers.append({"ticker": s["ticker"], "why": f"volym {s['vol_ratio']}x normalt"})
    for n in new_news:
        side = "" if n.get("subject", True) else ", nämns bara"     # ett annat bolag är huvudperson
        triggers.append({"ticker": n["ticker"], "why": f"nyhet ({n['source']}{side}): {n['title'][:90]}"})
    net_buys = D.insider_net_buys(insider)      # förvärv minus avyttringar per person, så att växlingar inte räknas
    today = datetime.now(C.TZ).strftime("%Y-%m-%d")
    try:                                        # FI visar samma post i tre dagar: den triggar bara första dagen
        ins_seen = store.first_seen(("insyn", "insynsprogram", "internaffär", "rapport+insyn"))
    except Exception as ex:
        ins_seen = {}
        log(f"kunde inte läsa tidigare insynstriggers: {ex}")

    def bought_before(tr):                      # redan sedd en tidigare dag: rundan har bedömt köpet
        first = ins_seen.get((tr["ticker"], store.event_key(E.event_type(tr["why"]), tr["why"])))
        return bool(first and first < today)
    for i in net_buys:
        # osäker: priset långt från aktiens kurs. Texten bär postens egen valuta, så att den inte ändras med växelkursen
        # varje tick (då skulle samma köp loggas och väcka boten om och om igen)
        if i["value_sek"] is None or i["value_sek"] < C.TRIG_INSIDER_KR or i.get("flag") == "osäker":
            continue
        amount = f"{i['value']:,.0f}".replace(",", " ")
        who = D.insider_who(i)                  # namn, roll och om köpet gjorts av en närstående (t.ex. ett ägarbolag)
        if i.get("flag") == "program":                                    # aktieprogram: aldrig en stark signal
            tr = {"ticker": i["ticker"], "why": f"insynsprogram: trolig programtilldelning {amount} {i['currency']} till {who}"}
        elif i.get("flag") == "intern":                                   # aktierna bytte ägare inom kretsen: aldrig stark
            tr = {"ticker": i["ticker"], "why": f"internaffär: {amount} {i['currency']} till {who}, "
                                                f"{' och '.join(i['sellers'])} sålde lika mycket samma dag"}
        else:
            tr = {"ticker": i["ticker"], "strong": i["value_sek"] >= C.WAKE_INSIDER_KR,
                  "why": f"insynsköp {amount} {i['currency']} netto av {who}"}
        if not bought_before(tr):
            triggers.append(tr)

    def safe(fn, default):
        try:
            return fn()
        except Exception as ex:
            log(f"{fn.__name__} misslyckades: {ex}")
            return default
    macro = safe(E.macro, {})
    analyst = safe(E.analyst, [])
    attention = safe(E.attention, {})
    calendar = MC.upcoming(safe(MC.events, MC.cached()), days=10)
    sec = safe(SEC.run, {})                        # utan kontaktuppgift i User-Agent: inga anrop, tomt
    triggers += safe(lambda: SEC.triggers(sec, held_und), [])
    reddit = safe(RD.mentions, {})                 # ApeWisdom, en gång i timmen
    triggers += safe(lambda: RD.triggers(reddit), [])
    safe(NAV.refresh, {})                          # substansvärden ur MFN, var sjätte timme, ingen trigger
    # optionsflödet hämtas bara när USA är öppet (eller vid --force): annars är det gårdagens siffror en gång till
    optflow = safe(OF.flow, {}) if "US" in open_mkts or force else json.loads(OF.FLOW.read_text(encoding="utf-8")) if OF.FLOW.exists() else {}
    if "US" in open_mkts:
        triggers += OF.triggers(optflow)
    cutoff = (datetime.now() - __import__("datetime").timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
    for a in analyst:
        if a["date"] >= cutoff and a["action"] in ("up", "down", "init"):
            tgt = f", riktkurs {a['prev_target']:.0f} -> {a['target']:.0f}" if a["target"] else ""
            triggers.append({"ticker": a["ticker"], "why": f"analytiker {a['firm']}: {a['action']} {a['from'] or '–'} -> {a['to']}{tgt}"})
    # kluster: bara den dag klustret bildas (eller växer), inte varje dag i sju dagar
    # bara bevakade bolag: insynsköp bakom kandidater utanför listan sparas också i tabellen (bot/discover.py)
    hist = D.insider_clean([r for r in safe(lambda: store.recent_insider(C.INSIDER_CLUSTER_DAYS), []) if r["ticker"] in C.WATCHLIST],
                           prices, ins_fx)
    before = {c["ticker"]: c["persons"] for c in D.insider_clusters([r for r in hist if r["published"][:10] < today])}
    for c in D.insider_clusters(hist):
        if c["persons"] > before.get(c["ticker"], 0):
            triggers.append({"ticker": c["ticker"], "strong": True,
                             "why": f"insynskluster: {c['persons']} personer har köpt netto sedan {c['first']}, "
                                    f"totalt ca {c['value'] / 1e6:.1f} MSEK"})
    for t, v in attention.items():
        if v["ratio"] >= 3:
            triggers.append({"ticker": t, "why": f"uppmärksamhet: Wikipedia {v['yesterday']} visningar igår, {v['ratio']}x normalt"})

    # förhandel i USA: ett innehav (eller underliggande till ett certifikat eller en mini) som gapar före öppning
    premarket = {}
    us_und = sorted(t for t in held_und if not t.startswith("^") and C.market_of(t) == "US")
    if us_und and hours.premarket():
        premarket = safe(lambda: D.fetch_premarket(us_und), {})
        for t, v in premarket.items():
            if abs(v["chg"]) >= C.PREMARKET_TRIG:
                triggers.append({"ticker": t, "strong": True, "only_held": True,
                                 "why": f"förhandel {v['chg']:+.1%} till {v['price']:.2f} före öppning, och vi har en position"})
    for e in upcoming:
        if e["ticker"] in held_und and e["days"] <= 2:
            triggers.append({"ticker": e["ticker"], "why": f"rapport {e['date']} och vi har en position i den", "strong": True,
                             "only_held": e["days"] > 1})    # två dagar före: finns bara för den som äger aktien
        elif e["days"] <= 1:
            triggers.append({"ticker": e["ticker"], "why": f"rapport {e['date']}"})
    # utfall mot konsensus (EPS) för rapporter som just kommit
    eps = safe(X.eps_results, {})
    triggers += X.eps_triggers(eps, held_und)
    triggers += [tr for tr in safe(lambda: X.eps_insider_triggers(eps, net_buys), []) if not bought_before(tr)]
    for t, v in short_pos.items():
        if v.get("prev_pct") is not None and abs(v["pct"] - v["prev_pct"]) >= 0.5:
            triggers.append({"ticker": t, "why": f"blankning {v['prev_pct']:.2f} % -> {v['pct']:.2f} %"})
    for n in new_news:
        if n["ticker"] in held_und:
            for tr in triggers:
                if tr["ticker"] == n["ticker"] and tr["why"].startswith("nyhet") and "nämns bara" not in tr["why"]:
                    tr["strong"] = tr["held"] = True
    for s_ in sig:
        if s_["market"] in open_mkts and s_["ticker"] in live and abs(s_["rel"]) >= C.WAKE_REL_MOVE and (s_["vol_ratio"] or 0) >= C.TRIG_VOLUME_RATIO:
            triggers.append({"ticker": s_["ticker"], "why": f"{s_['rel']:+.1%} mot index på {s_['vol_ratio']}x volym", "strong": True})

    # kandidater utanför listan: öppna börser söks om varje tick, och en extrem rörelse blir en trigger på prov
    cand_px = {}
    try:
        bench_chg = {m: D.day_change(b) for m, b in bench_bars.items() if b is not None and not b.empty and benches[m] in live}
        disc = discover.run(open_mkts=open_mkts, bench_chg=bench_chg)
        for tr in discover.promote(disc):
            cand_px[tr["ticker"]] = tr.pop("price")
            triggers.append(tr)
            log(f"KANDIDAT {tr['ticker']}: {tr['why']}")
        discover.headlines(disc, raw_news)
    except Exception as ex:
        log(f"kandidatsökning misslyckades: {ex}")

    try:                                           # rubriker för forskningsmomentums lista, som inte står på bevakningslistan
        n_dc = DC.news(raw_news)
        if n_dc:
            log(f"momentumlistan: {n_dc} nya rubriker")
    except Exception as ex:
        log(f"momentumlistans nyheter misslyckades: {ex!r}")

    H.tag(triggers, held)
    try:
        snap = L.snapshot(prices, fx, bench_px.get("SE"), bench_px.get("US"))
    except Exception as ex:                        # förra tickens värde står kvar, och resten av ticken går vidare
        log(f"[{B.name('main')}] värderingen misslyckades: {ex!r}")
        old = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8")).get("equity", {}) if (C.DATA / "latest.json").exists() else {}
        snap = {"cash": 0, "positions_value": 0, "equity": 0, **old, "ts": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M")}
    for b, bp in books.items():
        try:
            if B.engine(b) and not DC.started(b):  # inte startad än: ingen värdekurva, så att starten mäts från rätt dag
                continue
            with B.use(b):
                L.snapshot(bp, fx, bench_px.get("SE"), bench_px.get("US"))
        except Exception as ex:
            log(f"[{B.name(b)}] värderingen misslyckades: {ex!r}")
    markets = {m: {"status": hours.status(m), "hours": hours.hours_today(m), "bench": bench_px.get(m),
                   "bench_name": C.MARKETS[m]["bench_name"], "frozen": frozen.get(m)} for m in C.MARKETS}
    store.put_macro(snap["ts"], macro)
    # latest.json är en liten ögonblicksbild. Brödtext och historik ligger i databasen (läs med q.py).
    compact_news = [{"id": store.news_id(n["link"]), "source": n["source"], "ticker": n["ticker"], "title": n["title"],
                     "new": n in new_news, "excerpt": (n.get("full_text") or "")[:300]} for n in (new_news + [n for n in news if n not in new_news])[:20]]
    latest = {"ts": snap["ts"], "markets": markets, "fx": fx, "equity": snap,
              "signals": sorted(sig, key=lambda s: -abs(s["rel"])),
              "quotes": quotes, "extra": extra_px, "news": compact_news, "insider": sorted(net_buys, key=lambda i: -i["value"])[:10],
              "earnings": upcoming, "shorts": dict(sorted(short_pos.items(), key=lambda kv: -kv[1]["pct"])[:8]),
              "macro": macro, "analyst": analyst[:10], "calendar": calendar, "premarket": premarket,
              "optflow": {"ts": optflow.get("ts"), "tickers": dict(sorted(
                  ((t, v) for t, v in optflow.get("tickers", {}).items() if v.get("unusual") or v.get("vol_ratio")),
                  key=lambda kv: -(kv[1].get("vol_ratio") or 0))[:8])},
              "reddit": {"ts": reddit.get("ts"), "tickers": dict(list(reddit.get("tickers", {}).items())[:8])},
              "attention": dict(sorted(attention.items(), key=lambda kv: -kv[1]["ratio"])[:6]), "triggers": triggers}
    files.write(C.DATA / "latest.json", json.dumps(latest, ensure_ascii=False, indent=1))
    n_ev = E.log_history(snap["ts"], sig, triggers, {**cand_px, **prices})
    lj = C.DATA / "learn.json"
    if not cloud.enabled() and (not lj.exists() or datetime.fromtimestamp(lj.stat().st_mtime).date() < datetime.now().date()):
        # missades 22:45-körningen (datorn sov) körs learn.py i bakgrunden vid dagens första tick
        __import__("subprocess").Popen([str(C.ROOT / ".venv/bin/python"), str(C.ROOT / "learn.py")], cwd=C.ROOT,
                                       stdout=open(C.DATA / "cron.log", "a"), stderr=__import__("subprocess").STDOUT)
    if not force and not os.environ.get("STOCKBOT_NO_WAKE"):
        try:
            woke = wake.maybe_wake([t for t in H.view(triggers, "main") if t.get("strong")], open_mkts)   # extra rundor är Termys
            if woke:
                log(f"VÄCKTE extra beslutsrunda: {woke}")
        except wake.WakeFailed as ex:
            log(f"VÄCKNING MISSLYCKADES (räknas inte av kvoten): {ex}")
    log(f"ok, öppna: {','.join(open_mkts) or 'inga'}, värde {snap['equity']:.2f} kr, "
        f"{len(triggers)} triggers ({n_ev} nya loggade), {len(filled)} fyllda")


if __name__ == "__main__":
    main(force="--force" in sys.argv)

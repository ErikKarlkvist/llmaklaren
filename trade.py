#!/usr/bin/env python3
"""Mina order. Lägger en väntande order som fylls av nästa tick (aldrig på signalens egen kurs).

  python trade.py buy VOLV-B.ST 10 "motivering"                       aktie, antal
  python trade.py cert bull|bear NVDA 3 2000 "motivering"             dagligt hävstångscertifikat X2/X3/X5, belopp i kr
  python trade.py mini long|short ^OMX 5 1500 "motivering"            mini future, hävstång, belopp i kr
  python trade.py option put|call ^OMX 3200 2026-12 1 "motivering"    option, lösenpris, förfallomånad, kontrakt
  Köp måste börja med skälet som tagg, t.ex. "[rapport] Q2 över förväntan": insyn, rapport, styrka, nyhet, momentum,
  analytiker, makro, rörelse eller övrigt. Taggen avgör vilket skäl affären mäts under i `q.py eval`.
  Villkorat köp (buy, cert, mini): lägg till --vwap, --håller, --efter HH:MM, --över KURS eller --under KURS sist.
  Ticken fyller ordern först när underliggande uppfyller villkoren, och makulerar den annars (--dagar N, standard
  idag och nästa handelsdag). T.ex. trade.py buy JBL 1 "[rapport] drift dag ett" --vwap --efter 20:30
  python trade.py sell <ticker eller instrument-id> <antal|all> "motivering"
  python trade.py cancel <order-id>
  python trade.py --bot mon filled <order-id> <kurs> [antal] [--courtage KR]   bokför ett verkligt avslut hos mäklaren (bara en bot
                                                                      med riktigt konto: där är buy och sell förslag som Erik godkänner)
  python trade.py --bot mon connected [ÅÅÅÅ-MM-DD]                   Erik har slagit på eller förnyat mäklarens koppling (gäller 90 dagar)
  python trade.py exit                                                utgångar som ticken sköter: stopp, vinstskydd, mål, villkor
  python trade.py exit TICKER [--mål 10] [--under 640] [--över 700]   sälj allt vid +10 % från inköp, eller när underliggande
                                                                      aktie bryter nivån (fylls när instrumentet går att handla)
  python trade.py exit TICKER --stopp 4 --vinstskydd på               eget stopp i procent från inköp, och vinstskydd som flyttar upp det.
                                                                      Inget av dem är automatiskt för Termy och Nettan: sätt dem själv
  python trade.py exit TICKER clear                                   tar bort postens egna utgångar (botens grundregel gäller)
  python trade.py status
  python trade.py note "rad till dagboken"
  python trade.py skip TICKER upp|ned "[tagg] motivering"             jag avstod från en affär som reglerna nästan eller helt
                                                                      tillät. Mäts efter tre handelsdagar i `q.py eval`
  python trade.py watch                                               bevakningslistan och senaste ändringar
  python trade.py watch add TICKER "sökord,sökord" "motivering"       börja bevaka (likviditet och storlek kontrolleras)
  python trade.py watch drop TICKER "motivering"                      sluta bevaka (inte om den ägs)
  python trade.py bot "Portföljen 9 978 kr, månad −22 kr" "Plan: behåller BOL" "night|HODL 💎🙌" ...
                                                                      3–5 repliker till panelens maskot: status och strategi,
                                                                      högst ett meme (valfri effekt före |)
  python trade.py tips "Titel|Varför det är intressant|länk eller nyhets-id" ...
                                                                      1–6 lästips till listan under maskoten. Ersätter de gamla.
  python trade.py tips clear                                          tömmer listan
  python trade.py think "övervägde" "valde bort" "saknar"             rundans tankar till "Fråga boten" i panelen
  python trade.py ask "fråga till boten"                              Erik frågar. Boten väcks direkt i frågeläge och svarar
  python trade.py ask --later "fråga"                                 frågan väntar till nästa runda (utan text: öppna frågor)
  python trade.py answer <fråge-id> "svar"                            boten svarar på en fråga

  python trade.py --bot momo plan                                     Momo (forskningsmomentum, bot/decil.py): lägger de förslag som saknas
                                                                      för att kontot ska äga månadens lista, och visar listan
  python trade.py --bot momo booked KÖP|SÄLJ TICKER ANTAL KURS [--courtage KR]   bokför ett verkligt avslut utan väntande förslag (delavslut, makulerat förslag)
  python trade.py --bot momo veto TICKER "skäl"                       stryker en aktie ur månadens tio. Platsen går till nästa i
                                                                      rankningen. Gäller månaden ut och går inte att ta tillbaka

  --bot ID (var som helst bland argumenten) väljer bot: main (Termy, standard), fri, mon, tes, momo. Samma som STOCKBOT_PORTFOLIO.
  python trade.py --bot fri round                                     första steget i Nettans runda: härifrån stoppas trade.py
                                                                      och q.py som inte har --bot fri (i tre timmar)
  Regelbotarna (momentum, index, skugga) handlar bara själva i ticken. Bevakningslistan är gemensam och ändras bara av Termy.
"""
import json
import re
import sys
from datetime import datetime
from urllib.parse import urlsplit

from contextlib import nullcontext

from bot import bots as B, conds as CO, config as C, data as D, decil as DC, exits as EX, hours, instruments as I, held as H, ledger as L, lock, review, rotate, store, watchlist as W

JOURNAL = C.BotPath("journal.md")


def latest():
    """Senaste kurser från tick: aktier, index och derivat som ägs."""
    p = C.DATA / "latest.json"
    if not p.exists():
        return {}, {}
    d = json.loads(p.read_text(encoding="utf-8"))
    prices = {s["ticker"]: s["last"] for s in d["signals"]}
    for m, v in d.get("markets", {}).items():
        if v.get("bench"):
            prices[C.MARKETS[m]["benchmark"]] = v["bench"]
    prices.update(d.get("extra") or {})          # botarnas innehav utanför bevakningslistan
    prices.update(_OUTSIDE)                      # kurser som den här körningen hämtat utanför listan (outside)
    fx = d.get("fx", {})
    reg = I.load()
    _, pos = L.state()
    for iid in set(pos) & set(reg):
        q = I.quote(iid, reg[iid], prices, fx)
        if q is not None:
            prices[iid] = q
    return prices, fx


_OUTSIDE = {}
OUTSIDE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,15}(\.ST)?$")     # Stockholm (.ST) eller USA (ingen ändelse)


def outside(tk):
    """Varje bot får handla aktier utanför bevakningslistan. Kursen hämtas från Yahoo nu, och ticken hämtar sedan
    kurser för allt botarna äger eller väntar på (tick.other_tickers). Ger kursen, eller None."""
    if not OUTSIDE_RE.match(tk):
        return None
    if tk not in _OUTSIDE:
        try:
            df = D.fetch_bars([tk], period="5d").get(tk)
        except Exception:
            df = None
        if df is None or not len(df):
            return None
        _OUTSIDE[tk] = float(df["Close"].iloc[-1])
    return _OUTSIDE[tk]


def not_listed(tk):
    return f"Nej: Yahoo har ingen kurs för {tk}. Svenska aktier skrivs med .ST (t.ex. EVO.ST), amerikanska utan ändelse (t.ex. COST)"


def resolve_underlying(u):
    """NVDA, VOLV-B.ST, OMX eller ^OMX -> Yahoo-ticker."""
    u = u.upper()
    if u in ("OMX", "OMXS30", "^OMX"):
        return "^OMX"
    if u in C.WATCHLIST:
        return u
    if u + ".ST" in C.WATCHLIST:
        return u + ".ST"
    if outside(u) is not None:                    # andra botar: även utanför listan, skrivet exakt som hos Yahoo
        return u
    sys.exit(f"Nej: okänd underliggande {u}. " + not_listed(u)[4:])


def order_cost(o, prices, fx, reg=None):
    """Ett väntande köp i kr: beloppet, eller antal × kurs. Derivat prissätts i SEK (utan växling),
    optioner med teoretisk premie när de inte ägs än."""
    reg = I.load() if reg is None else reg
    if o.get("amount"):
        return float(o["amount"])
    qty = int(o["qty"] or 0)
    if o["ticker"] in reg:
        q = prices.get(o["ticker"]) or I.quote(o["ticker"], reg[o["ticker"]], prices, fx or {}) or 0
        return qty * q
    return qty * sek(o["ticker"], prices.get(o["ticker"], 0), fx)


def pending_for(tk, prices, fx):
    """Väntande köp i en viss aktie eller ett visst derivat, i kr."""
    return sum(order_cost(o, prices, fx) for o in L.orders() if o["status"] == "väntar" and o["side"] == "KÖP" and o["ticker"] == tk)


def deriv_exposure(pos, prices, fx=None):
    """Derivat som ägs plus väntande derivatköp, i kr."""
    reg = I.load()
    held = sum(p["qty"] * prices.get(t, p["avg_local"]) for t, p in pos.items() if t in reg)
    pending = sum(order_cost(o, prices, fx, reg) for o in L.orders()
                  if o["status"] == "väntar" and o["side"] == "KÖP" and o["ticker"] in reg)
    return held + pending


NOTES = []          # varningar till den order som läggs nu: de stoppar ingenting, boten avgör själv


def warn(text):
    NOTES.append(text)


def memory(kind, reason, und):
    """Botens eget facit för samma verktyg, samma skäl och samma aktie, på en rad. Risken ska boten minnas och väga
    själv, inte hindras av: därför står facit här, där ordern läggs. Ett fel här får aldrig stoppa en order."""
    try:
        return _memory(kind, reason, und)
    except Exception:
        return ""


def _memory(kind, reason, und):
    p = C.DATA / "latest.json"
    marks, fx = review.current(json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})
    rows = review.positions(L.trades(), L.equity_rows(), marks, fx, I.load())

    def line(name, g):
        a = [r["alpha"] for r in g if r["alpha"] is not None]
        worst = min(g, key=lambda r: r["pnl"])
        return (f"{name} {len(g)} st, {sum(r['pnl'] for r in g):+.0f} kr, {sum(x > 0 for x in a)} av {len(a)} slog index"
                + (f", sämst {worst['ticker'].removesuffix('.ST')} {worst['pnl']:+.0f} kr ({worst['ret']:+.0%})" if worst["pnl"] < 0 else ""))
    why = review.reason_class(reason)
    parts = [line(name, g) for name, g in ((review.KINDS.get(kind, kind), [r for r in rows if r["kind"] == review.KINDS.get(kind, kind)]),
                                            (f"skälet {why}", [r for r in rows if r["why"] == why]),
                                            (f"tidigare i {und.removesuffix('.ST')}", [r for r in rows if r.get("und") == und])) if g]
    return "Minne: " + " · ".join(parts) if parts else ""


def after_order(kind, reason, und):
    """Varningarna och botens eget facit, utskrivna efter att ordern lagts."""
    for n in NOTES:
        print("OBS: " + n)
    NOTES.clear()
    m = memory(kind, reason, und)
    if m:
        print(m)


def common_checks(tk, cash, pos, eq, pending_cost, cost):
    if buys_this_week() >= C.MAX_BUYS_PER_WEEK:
        warn(f"{buys_this_week() + 1} köp den här veckan. Varje rundtur kostar 0,6–1,1 % i avgifter.")
    if cost + pending_cost > cash:
        sys.exit(f"Nej: kassa {cash:.2f} räcker inte (väntande köp {pending_cost:.0f} kr)")


def deriv_order(iid, qty, amount, est_cost, reason):
    NOTES.clear()
    prices, fx = latest()
    cash, pos = L.state()
    try:
        deriv_checks(iid, amount, est_cost, prices, fx, cash, pos)
    except SystemExit:
        # ordern blir inte av: ett nytt instrument som varken ägs eller har order ska inte ligga kvar i registret
        if iid not in pos and not any(o["ticker"] == iid for o in L.orders()):
            reg = I.load()
            reg.pop(iid, None)
            I.save(reg)
        raise
    spec = I.get(iid)
    o = L.add_order(iid, "KÖP", qty, reason, amount, note=CO.MARK if COND else "")
    cond_attach(o)
    text = I.describe(iid, spec, "KÖP", qty or 0, (est_cost / qty) if qty else 0, est_cost)
    note(f"{text}. {reason}")
    when = "nästa tick" if I.tradable(spec, hours.is_open) else "första tick då marknaden är öppen"
    print(f"Order {o['id']} lagd, fylls vid {when}:\n  {text}")
    cal = calendar_warning()
    if cal:
        print(cal)
    after_order(spec["kind"], reason, spec["underlying"])
    return o


def deriv_cap(spec):
    """Riktmärke per derivatposition (en varning, ingen spärr): index (^OMX, ^GSPC) har MAX_DERIV_PCT, en enskild aktie det lägre MAX_DERIV_PCT_STOCK,
    eftersom en aktie kan gapa förbi stoppen på en nyhet över natten."""
    und = (spec or {}).get("underlying", "")
    if und.startswith("^"):
        return C.MAX_DERIV_PCT, "på index"
    return C.MAX_DERIV_PCT_STOCK, "på en enskild aktie"


def deriv_checks(iid, amount, est_cost, prices, fx, cash, pos):
    eq = cash + L.value(pos, prices, fx)
    already = pos.get(iid, {}).get("qty", 0) * (prices.get(iid) or pos.get(iid, {}).get("avg_local", 0)) + pending_for(iid, prices, fx)
    spec = I.get(iid)
    cap, what = deriv_cap(spec)
    if already + est_cost > eq * cap:
        warn(f"{already + est_cost:.0f} kr är {(already + est_cost) / eq:.0%} av portföljen i en derivatposition {what}."
             + (" En enskild aktie kan gapa förbi stoppen: TSLA-minin på 15 % kostade 462 kr när Tesla öppnade −11 % 2026-12-07."
                if what.endswith("aktie") else ""))
    total = deriv_exposure(pos, prices, fx) + est_cost
    if total > eq * C.MAX_DERIV_TOTAL:
        warn(f"derivat totalt blir {total / eq:.0%} av portföljen. Hävstången slår åt båda hållen samtidigt en dålig dag.")
    unit = I.quote(iid, spec, prices, fx) if amount else None
    if unit and float(amount) < unit * (1 + I.slippage(spec)):
        sys.exit(f"Nej: {float(amount):.0f} kr räcker inte till en enhet (ca {unit * (1 + I.slippage(spec)):.0f} kr per enhet)")
    common_checks(iid, cash, pos, eq, pending_buys(prices, fx), est_cost * 1.01)


def calendar_warning():
    """Varning (ingen spärr) när en hävstångsorder läggs inom ett dygn före ett tungt makrobesked."""
    from bot import macrocal as MC
    soon = [e for e in MC.upcoming(MC.cached(), days=2, tier=1) if 0 <= e["hours"] <= C.CAL_WARN_HOURS]
    if not soon:
        return ""
    return ("OBS: tungt besked inom ett dygn: " + ", ".join(f"{e['label']} {MC.when_text(e)}" for e in soon)
            + ". Ordern ligger kvar. Ångra med trade.py cancel om du inte vill ha hävstång över beskedet.")


def pending_buys(prices, fx):
    reg = I.load()
    return sum(order_cost(o, prices, fx, reg) for o in L.orders() if o["status"] == "väntar" and o["side"] == "KÖP")


def cert(direction, und, lev, amount, reason):
    und = resolve_underlying(und)
    iid = I.make_cert(direction, und, int(lev))
    return deriv_order(iid, 0, float(amount), float(amount), reason)


def mini(direction, und, lev, amount, reason):
    und = resolve_underlying(und)
    prices, fx = latest()
    S, lev = prices.get(und), float(lev)
    rate = 1.0 if C.market_of(und) == "SE" else fx.get("USD")
    iid = I.make_mini(direction, und, lev, S / lev * float(rate) if S and rate else None)
    return deriv_order(iid, 0, float(amount), float(amount), reason)


def option(right, und, strike, ym, contracts, reason):
    und = resolve_underlying(und)
    iid = I.make_option(right, und, float(strike), ym)
    prices, fx = latest()
    q = I.quote(iid, I.get(iid), prices, fx)
    if q is None:
        sys.exit("Nej: ingen kurs på underliggande")
    contracts = int(contracts)
    est = q * (1 + I.OPT_SPREAD) * contracts
    print(f"Teoretisk premie {q / I.OPT_MULT:.2f} kr per aktie, {q:.0f} kr per kontrakt (vol {I.vol(und):.0%})")
    deriv_order(iid, contracts, "", est, reason)


def sek(ticker, px, fx):
    return px * L.fx_rate(C.MARKETS[C.market_of(ticker)]["currency"], fx)


def buys_this_week():
    wk = datetime.now(C.TZ).isocalendar()[:2]
    n = 0
    for o in L.orders():
        if o["side"] == "KÖP" and o["status"] in ("väntar", "fylld"):
            d = datetime.strptime(o["created"], "%Y-%m-%d %H:%M")
            n += d.isocalendar()[:2] == wk
    return n


def note(text):
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    rotate.journal()                     # förra månadens dagbok flyttas till data/journal/ÅÅÅÅ-MM.md
    with JOURNAL.open("a", encoding="utf-8") as f:
        f.write(f"\n**{datetime.now(C.TZ):%Y-%m-%d %H:%M}** {text}\n")


SKIP_DIRS = {"upp": 1, "long": 1, "bull": 1, "köp": 1, "ned": -1, "short": -1, "bear": -1}
SKIP_KEEP = 400


def skip(tk, direction, reason):
    """Loggar ett beslut att avstå (data/skips.json) med kursen just nu, så att `q.py eval` kan visa om det var rätt.
    `upp`: jag hade köpt eller gått lång. `ned`: jag hade tagit en bear, mini short eller put. En rad per aktie,
    håll och dag: första beslutet gäller."""
    d = SKIP_DIRS.get(direction.lower())
    if d is None:
        sys.exit('Använd: trade.py skip TICKER upp|ned "[tagg] motivering"')
    tk = resolve_underlying(tk)
    prices, _ = latest()
    if tk not in prices:
        sys.exit(f"Nej: ingen kurs för {tk} i senaste tick")
    rows = review.load_skips()
    ts = datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M")
    if any(r["ticker"] == tk and r["dir"] == d and r["ts"][:10] == ts[:10] for r in rows):
        print(f"skips.json: {tk} {direction} är redan loggad idag, första beslutet gäller")
        return
    rows.append({"id": max((r["id"] for r in rows), default=0) + 1, "ts": ts, "ticker": tk, "dir": d, "price": prices[tk],
                 "market": C.market_of(tk), "why": review.reason_class(reason), "reason": reason[:300]})
    review.SKIPS.parent.mkdir(parents=True, exist_ok=True)
    review.SKIPS.write_text(json.dumps(rows[-SKIP_KEEP:], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"skips.json: avstod {tk} {'upp' if d > 0 else 'ned'} vid {prices[tk]:.2f} [{review.reason_class(reason)}]")


BOT = C.BotPath("bot.json")
BOT_FX = {"rocket", "stonks", "rainUp", "bull", "crab", "candles", "sweat", "sad", "paper", "night"}


def bot(lines):
    """Skriver maskotens repliker (data/bot.json) som report.py lägger i data.json. next_check = när panelen tidigast
    kan visa nästa rundas repliker: botens egen nästa runda, eftersom varje runda publicerar panelen själv."""
    out = []
    for raw in lines:
        fx, sep, text = raw.partition("|")
        if not sep or fx.strip() not in BOT_FX:
            text, sep, fx = raw.rpartition("|")      # tillåt också "text|effekt"
            if not sep or fx.strip() not in BOT_FX:
                fx, text = "", raw
        text = " ".join(text.split())
        if not text:
            continue
        if len(text) > 90:
            sys.exit(f"För lång replik ({len(text)} tecken, max ca 80): {text}")
        out.append({"text": text, **({"fx": fx.strip()} if fx else {})})
    if not 3 <= len(out) <= 5:
        sys.exit(f"Skriv 3–5 repliker, fick {len(out)}.")
    if sum("fx" in l for l in out) > 1:
        sys.exit("Högst en replik med effekt (det är meme-repliken). Status och strategi skrivs utan effekt.")
    now = datetime.now(C.TZ).replace(microsecond=0)
    block = {"written": now.isoformat(), "next_check": hours.next_publish(now, B.rounds()).isoformat(), "lines": out}
    BOT.write_text(json.dumps(block, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"bot.json: {len(out)} repliker, nästa koll {block['next_check'][:16].replace('T', ' ')}")


TIPS = C.BotPath("tips.json")
TIPS_MAX, TIP_TITLE, TIP_WHY = 6, 60, 160


def tips(items):
    """Skriver lästipsen under maskoten (data/tips.json) som report.py lägger i data.json. Varje körning ersätter listan.
    Ett tips är "Titel|Varför det är intressant|länk", där länken är en http(s)-adress eller ett nyhets-id från q.py news."""
    if items == ["clear"]:
        items = []
    elif not 1 <= len(items) <= TIPS_MAX:
        sys.exit(f"Skriv 1–{TIPS_MAX} tips (eller 'clear'), fick {len(items)}.")
    out = []
    for raw in items:
        title, _, rest = raw.partition("|")
        why, sep, link = rest.rpartition("|")
        title, why, link = " ".join(title.split()), " ".join(why.split()), link.strip()
        if not (sep and title and why and link):
            sys.exit(f'Ett tips skrivs "Titel|Varför det är intressant|länk": {raw}')
        if len(title) > TIP_TITLE:
            sys.exit(f"För lång titel ({len(title)} tecken, max {TIP_TITLE}): {title}")
        if len(why) > TIP_WHY:
            sys.exit(f"För lång beskrivning ({len(why)} tecken, max {TIP_WHY}): {why}")
        if re.fullmatch(r"[0-9a-f]{10}", link):                    # nyhets-id: länken hämtas ur databasen
            r = store.connect().execute("SELECT link FROM news WHERE id=?", (link,)).fetchone()
            if not r:
                sys.exit(f"Hittade ingen nyhet med id {link}")
            link = r["link"]
        u = urlsplit(link)
        if u.scheme not in ("http", "https") or not u.hostname or any(c.isspace() for c in link):
            sys.exit(f"Länken måste vara en http(s)-adress eller ett nyhets-id: {link}")
        out.append({"title": title, "why": why, "url": link, "site": u.hostname.removeprefix("www.")})
    block = {"written": datetime.now(C.TZ).replace(microsecond=0).isoformat(), "tips": out}
    TIPS.write_text(json.dumps(block, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tips.json: {len(out)} tips")


TALK = C.BotPath("talk.json")
THINK_MAX, ASK_MAX, ANSWER_MAX, ASK_OPEN, TALK_KEEP = 240, 200, 400, 5, 8


def _talk():
    try:
        return json.loads(TALK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _talk_save(t):
    TALK.parent.mkdir(parents=True, exist_ok=True)
    TALK.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")


def _stamp():
    return datetime.now(C.TZ).replace(microsecond=0).isoformat()


def _text(raw, limit, what):
    text = " ".join(str(raw).split())
    if not text:
        sys.exit(f"Tom text: {what}")
    if len(text) > limit:
        sys.exit(f"För lång text ({len(text)} tecken, max {limit}): {what}")
    return text


def think(parts):
    """Rundans tankar till "Fråga boten" i panelen (data/talk.json): vad jag övervägde, vad jag valde bort och varför,
    och vilken funktion eller data jag saknade mest. Varje körning ersätter de förra tankarna."""
    if len(parts) != 3:
        sys.exit('Skriv tre texter: think "övervägde" "valde bort" "saknar"')
    keys = ("considered", "rejected", "wish")
    t = _talk()
    t["thoughts"] = {"written": _stamp(), **{k: _text(v, THINK_MAX, k) for k, v in zip(keys, parts)}}
    _talk_save(t)
    print("talk.json: tankarna är sparade")


def ask(parts, now=False):
    """Erik ställer en fråga till boten. Med now=True (så körs kommandot) väcks boten direkt i frågeläge och svaret
    skrivs ut. Med --later, eller om väckningen inte går, svarar nästa runda. Utan text: lista öppna frågor."""
    if parts and parts[0] == "--later":
        parts, now = parts[1:], False
    if B.current() != "main":
        now = False                              # frågeläget (bot/wake.py) väcker bara Termy. Övriga svarar nästa runda
    t = _talk()
    qs = t.setdefault("questions", [])
    opened = [q for q in qs if not q.get("a")]
    if not parts:
        print("\n".join(f"[{q['id']}] {q['asked'][:16].replace('T', ' ')} {q['q']}" for q in opened) or "Inga öppna frågor.")
        return
    text = _text(" ".join(parts), ASK_MAX, "frågan")
    if len(opened) >= ASK_OPEN:
        sys.exit(f"Det finns redan {ASK_OPEN} obesvarade frågor. Vänta på nästa runda.")
    qid = max([q["id"] for q in qs], default=0) + 1
    qs.append({"id": qid, "asked": _stamp(), "q": text})
    while len(qs) > TALK_KEEP:                       # de äldsta besvarade frågorna faller bort, öppna ligger kvar
        old = next((q for q in qs if q.get("a")), None)
        if old is None:
            break
        qs.remove(old)
    _talk_save(t)
    if not now:
        print(f"talk.json: fråga {qid} väntar på nästa runda")
        return
    from bot import wake
    print(f"Fråga {qid} ställd. Väcker boten, det tar någon minut …", flush=True)
    try:
        state = wake.ask_now(qid, text)
    except wake.WakeFailed as ex:
        print(f"Kunde inte väcka boten ({ex}). Frågan ligger kvar till nästa runda.")
        return
    q = next((q for q in _talk().get("questions", []) if q["id"] == qid), {})
    if q.get("a"):
        print(f"\nSvar: {q['a']}")
    elif state == "pågår":
        print("Boten arbetar fortfarande. Se svaret med: trade.py ask (öppna frågor) eller q.py talk")
    else:
        print("Boten avslutade utan att svara. Frågan ligger kvar till nästa runda.")


def answer(qid, text):
    """Boten svarar på en fråga från ask. Svaret syns under frågan i panelen."""
    t = _talk()
    q = next((q for q in t.get("questions", []) if str(q["id"]) == str(qid)), None)
    if q is None:
        sys.exit(f"Hittade ingen fråga med id {qid}")
    q["a"], q["answered"] = _text(text, ANSWER_MAX, "svaret"), _stamp()
    _talk_save(t)
    print(f"talk.json: fråga {q['id']} är besvarad")


def buy(tk, qty, reason):
    NOTES.clear()
    tk = tk.upper()
    if tk not in C.WATCHLIST and outside(tk) is None:
        sys.exit(not_listed(tk))
    prices, fx = latest()
    px = prices.get(tk)
    if px is None:
        sys.exit("Nej: ingen aktuell kurs, kör tick.py först")
    mkt = C.market_of(tk)
    cash, pos = L.state()
    eq = cash + L.value(pos, prices, fx)
    pending_cost = pending_buys(prices, fx)
    rate = L.fx_rate(C.MARKETS[mkt]["currency"], fx)
    cost = px * qty * (1 + C.SLIPPAGE) * rate
    fees = sum(L.costs(mkt, px * qty, rate))
    common_checks(tk, cash, pos, eq, pending_cost, cost + fees)
    o = L.add_order(tk, "KÖP", qty, reason, note=CO.MARK if COND else "")
    cond_attach(o)
    cur = C.MARKETS[mkt]["currency"]
    note(f"KÖP {qty} {tk} (~{px:.2f} {cur}): {reason}")
    when = "nästa tick" if hours.is_open(mkt) else f"första tick när {C.MARKETS[mkt]['name']} öppnar"
    when = f"när Erik godkänt den hos {B.live()}" if B.live() else when
    print(f"Order {o['id']} lagd: KÖP {qty} {tk} ~{cost:.0f} kr + avgifter {fees:.2f} kr ({round_trip_text(mkt, px * qty, rate)}), "
          f"fylls {'' if B.live() else 'vid '}{when}")
    total = pos.get(tk, {}).get("qty", 0) * px * rate + pending_for(tk, prices, fx)      # innehav + allt som väntar, med den här
    if total > eq * C.BIG_POSITION_PCT:
        warn(f"{total / eq:.0%} av portföljen i en aktie (innehav och väntande köp). Inget tak, men en enda nyhet avgör då månaden.")
    after_order("stock", reason, tk)
    return o


def round_trip(mkt, gross_local, rate):
    """Avgifter för köp och sälj av samma post, och slippage åt båda hållen, som andel av posten. Minimicourtaget
    (1 kr eller 1 USD) gör små poster dyra: 1 USD på en post om 100 USD är 1 % bara i courtage, åt varje håll."""
    gross_sek = gross_local * rate
    if gross_sek <= 0:
        return 0.0
    return 2 * sum(L.costs(mkt, gross_local, rate)) / gross_sek + 2 * C.SLIPPAGE


def round_trip_text(mkt, gross_local, rate):
    return f"tur och retur ca {round_trip(mkt, gross_local, rate) * 100:.1f} %".replace(".", ",")


COND_DIR = {"bull": 1, "long": 1, "bear": -1, "short": -1}


def cond_check(cmd, a, cond):
    """Prövar ett villkorat köp innan ordern läggs. Ger (underliggande, håll)."""
    if cmd not in ("buy", "cert", "mini"):
        sys.exit("Nej: villkor går bara att sätta på buy, cert och mini")
    if cmd == "buy":
        und, d = a[1].upper(), 1
    else:
        d = COND_DIR.get(a[1].lower())
        if d is None:
            sys.exit(f"Nej: förstår inte {a[1]}")
        und = resolve_underlying(a[2])
    # sista minuten instrumentet går att handla, svensk tid: derivat följer Stockholm, aktier sin egen börs
    last = C.MARKETS["SE" if cmd != "buy" else C.market_of(und)]
    close = datetime.now(last["tz"]).replace(hour=last["close"].hour, minute=last["close"].minute).astimezone(C.TZ).strftime("%H:%M")
    if cond.get("after") and cond["after"] >= close:
        sys.exit(f"Nej: --efter {cond['after']} går aldrig att fylla, {'certifikat och minis' if cmd != 'buy' else und} handlas bara till {close} svensk tid."
                 + (" Köp aktien med buy om du vill handla på kvällen." if cmd != "buy" and C.market_of(und) == "US" else ""))
    if und.startswith("^") and cond.get("vwap"):
        sys.exit("Nej: index har ingen volym hos Yahoo, så --vwap går inte på ett index. Använd --håller, --över eller --under.")
    return und, d


COND = None         # (underliggande, håll, villkor) för den order som läggs nu. Sätts av main före buy, cert eller mini


def cond_attach(o):
    """Fäster villkoret direkt när ordern skapats, före allt annat: en order som märkts som villkorad ska aldrig
    kunna ligga utan sitt villkor (och gör den det ändå håller ticken den, se conds.sweep)."""
    if not COND:
        return
    und, d, cond = COND
    c = CO.add(o, und, d, cond)
    text = CO.describe(c)
    note(f"VILLKOR på order {o['id']} ({o['ticker']}): fylls bara {text}")
    print(f"Villkor: ticken fyller ordern först {text}. Slår det inte in makuleras ordern.")


def sell(tk, qty, reason):
    _, pos = L.state()
    if qty == "all":
        qty = pos.get(tk, {}).get("qty", 0)
    qty = int(qty)
    if qty <= 0 or pos.get(tk, {}).get("qty", 0) < qty:
        sys.exit(f"Nej: äger {pos.get(tk, {}).get('qty', 0)} {tk}")
    o = L.add_order(tk, "SÄLJ", qty, reason)
    note(f"SÄLJ {qty} {tk}: {reason}")
    print(f"Order {o['id']} lagd: SÄLJ {qty} {tk}, fylls " + (f"när Erik godkänt den hos {B.live()}" if B.live() else "vid nästa tick"))


EXIT_FLAGS = {"--mål": "target", "--mal": "target", "--under": "under", "--över": "over", "--over": "over",
              "--stopp": "stop", "--stop": "stop", "--vinstskydd": "trail"}
ON_OFF = {"på": True, "pa": True, "on": True, "ja": True, "av": False, "off": False, "nej": False}


def exit_name(tk, names):
    """RUSTA, rusta.st eller bull-meta-x2-1 -> namnet som innehavet eller det väntande köpet har. Underliggande aktie
    duger också (JBL -> BULL-JBL-X2-1) när bara ett innehav eller väntande köp har den."""
    up = tk.upper()
    for cand in (tk, up, up + ".ST"):
        if cand in names:
            return cand
    reg = I.load()
    by_und = [n for n in names if n in reg and reg[n]["underlying"] in (up, up + ".ST")]
    if len(by_und) == 1:
        return by_und[0]
    if by_und:
        sys.exit(f"Nej: flera poster har {up} som underliggande, skriv instrumentets namn: {', '.join(sorted(by_und))}")
    sys.exit(f"Nej: {tk} varken ägs eller väntar på köp ({', '.join(sorted(names)) or 'inga innehav'})")


def exit_plan(args):
    """Mål och villkor per innehav (data/exits.json). Ticken säljer allt när ett av dem slår in."""
    cash, pos = L.state()
    prices, fx = latest()
    reg = I.load()
    plans = EX.load()
    waiting = {o["ticker"] for o in L.orders() if o["status"] == "väntar" and o["side"] == "KÖP"}
    if not args:
        for tk, p in pos.items():
            und = EX.underlying(tk, reg.get(tk))
            print(f"  {tk:16} {EX.describe(plans.get(tk), p, und) or 'inget stopp'}")
        for tk in sorted(waiting - set(pos)):
            plan = plans.get(tk) or {}
            shown = EX.own_text(plan)
            print(f"  {tk:16} väntar på köp" + (f" · utgång när köpet fyllts: {shown}" if shown else ""))
        if not pos and not waiting:
            print("Inga innehav.")
        return
    tk = exit_name(args[0], set(pos) | waiting)
    plan = plans.setdefault(tk, {})
    if args[1:] == ["clear"]:
        for k in EX.KEYS:
            plan.pop(k, None)
        EX.save(plans)
        print(f"exits.json: {tk} har inga egna utgångar kvar. Bara botens grundregel gäller.")
        return
    und = EX.underlying(tk, reg.get(tk))
    und_px = prices.get(und)
    if und_px is None:                           # en aktie utanför listan som ticken inte hunnit hämta än (väntande köp)
        und_px = outside(und)
    rest = args[1:]
    if not rest or len(rest) % 2:
        sys.exit("Använd: trade.py exit TICKER [--mål PROCENT] [--stopp PROCENT] [--vinstskydd på|av] [--under KURS] [--över KURS] | clear")
    for flag, raw in zip(rest[::2], rest[1::2]):
        key = EXIT_FLAGS.get(flag.lower())
        if key == "trail":
            if raw.lower() not in ON_OFF:
                sys.exit("Nej: --vinstskydd på eller av")
            plan[key] = ON_OFF[raw.lower()]
            continue
        try:
            val = float(raw.replace(",", ".").rstrip("%"))
        except ValueError:
            val = None
        if key is None or val is None or val <= 0:
            sys.exit(f"Nej: förstår inte {flag} {raw}")
        if key == "target":
            if val > 300:
                sys.exit("Nej: mål anges i procent från inköp, t.ex. --mål 10")
            val = round(val / 100, 4)
        elif key == "stop":
            if (I.get(tk) or {}).get("kind") == "option":
                sys.exit("Nej: en option har inget stopp (premien är största förlusten). Använd --mål, --under eller --över.")
            if val >= 100:
                sys.exit("Nej: stopp anges i procent från inköp, t.ex. --stopp 4")
            val = round(val / 100, 4)
        elif und_px is None:
            sys.exit(f"Nej: ingen kurs för {und} i senaste tick")
        elif (key == "under" and val >= und_px) or (key == "over" and val <= und_px):
            sys.exit(f"Nej: {und} står i {und_px:.2f}, så nivån {val:g} skulle sälja direkt. Använd trade.py sell.")
        plan[key] = val
    EX.save(plans)
    shown = EX.describe(plan, pos[tk], und) if tk in pos else EX.own_text(plan)
    if tk in pos and plan.get("trail") and not EX.trail_level(plan, pos[tk]):
        shown += f" · vinstskydd på (börjar gälla när posten varit uppe {C.TRAIL_START if pos[tk]['kind'] == 'stock' else C.TRAIL_START_DERIV:.0%})"
    print(f"exits.json: {tk}: {shown}")


def need_tag(reason):
    """Köp och avstådda affärer (skip) från kommandoraden måste börja med skälet som tagg, så att `q.py eval` mäter rätt skäl och rätt insatsnivå."""
    m = review.TAG_RE.match(reason.lower())
    if not m or m.group(1) not in review.TAGS:
        sys.exit('Nej: börja motiveringen med skälet i hakparentes, t.ex. "[rapport] Q2 över förväntan, 3x volym". '
                 f"Skäl: {', '.join(review.TAGS)}. Köpregel 1–5 i strategin är insyn, rapport, styrka, nyhet, momentum.")
    return reason


def cancel(oid):
    rows = L.orders()
    for o in rows:
        if o["id"] == oid and o["status"] == "väntar":
            o["status"] = "makulerad"
            L._write(L.ORDERS, L.ORDER_COLS, rows)
            print("Makulerad")
            return
    sys.exit("Hittade ingen väntande order med det id:t")


def alarm(args):
    """Botens minne av kurslarm hos mäklaren: `alarm`, `alarm add TICKER LARM-ID "nivå och varför"`, `alarm drop LARM-ID`.
    Larmet självt sätts och tas bort med mäklarens koppling. Det här håller reda på vilka som finns och varför."""
    if not B.live():
        sys.exit(f"Nej: {B.name()} har ingen mäklarkoppling, och därmed inga kurslarm.")
    try:
        if not args:
            _, pos = L.state()
            held = set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"}
            print("\n".join(B.alarm_lines(held)) or f"Inga kurslarm hos {B.live()}.")
        elif args[0] == "add" and len(args) >= 4:
            _, pos = L.state()
            mine = set(pos) | {o["ticker"] for o in L.orders() if o["status"] == "väntar"}
            tk = args[1].upper()
            r = B.alarm_add(tk, args[2], args[3], held=tk in mine or tk + ".ST" in mine)
            note(f"KURSLARM + {r['ticker']} ({r['id']}): {r['text']}")
            print(f"Sparat: kurslarm {r['id']} på {r['ticker']}. q.py påminner dig när det ska bort.")
        elif args[0] == "drop" and len(args) >= 2:
            r = B.alarm_drop(args[1])
            note(f"KURSLARM − {r['ticker']} ({r['id']})")
            print(f"Struket ur listan: kurslarm {r['id']} på {r['ticker']}. Det ska också vara borttaget hos {B.live()}.")
        else:
            sys.exit('Använd: trade.py --bot ID alarm | alarm add TICKER LARM-ID "nivå och varför" | alarm drop LARM-ID')
    except ValueError as ex:
        sys.exit(f"Nej: {ex}")


def filled(args):
    """Bokför ett verkligt avslut hos mäklaren: `filled ORDER-ID KURS [ANTAL] [--courtage KR]`. Bara för en bot med
    riktigt konto, och bara det som faktiskt står i mäklarens transaktioner."""
    if not B.live():
        sys.exit(f"Nej: {B.name()} är en papperportfölj. Där fyller ticken ordern själv.")
    args, fee = list(args), None
    if "--courtage" in args:
        i = args.index("--courtage")
        fee = float(args[i + 1].replace(",", "."))
        del args[i:i + 2]
    if len(args) < 2:
        sys.exit("Använd: trade.py --bot ID filled ORDER-ID KURS [ANTAL] [--courtage KR]")
    _, fx = latest()
    try:
        t = L.fill_real(args[0], float(args[1].replace(",", ".")), fx, int(args[2]) if len(args) > 2 else None, fee)
    except (ValueError, KeyError) as ex:
        sys.exit(f"Nej: {ex}")
    note(f"AVSLUT {t['side']} {t['qty']} {t['ticker']} à {t['price']:.2f} {t['currency']} hos {B.live()}, "
         f"courtage {t['courtage_sek']:.2f} kr: {t['reason']}")
    print(f"Bokfört: {t['side']} {t['qty']} {t['ticker']} à {t['price']:.2f} {t['currency']} = {t['gross_sek']:.2f} kr, "
          f"courtage {t['courtage_sek']:.2f} kr, växling {t['fx_fee_sek']:.2f} kr. Kassa {t['cash_after']:.2f} kr.")


def booked(args):
    """`booked KÖP|SÄLJ TICKER ANTAL KURS [--courtage KR]`: bokför ett verkligt avslut som saknar väntande förslag, för en
    bot med riktigt konto och regelmotor. Behövs när resten av ett delavslut går igenom senare, eller när Erik har
    godkänt ett förslag som redan var makulerat. Bara det som står i mäklarens transaktioner på botens konto."""
    if not (B.live() and B.engine()):
        sys.exit(f"Nej: booked finns bara för en bot med riktigt konto och regelmotor. {B.name()} bokför med filled.")
    args, fee = list(args), []
    if "--courtage" in args:
        i = args.index("--courtage")
        fee = args[i:i + 2]
        del args[i:i + 2]
    side = args[0].upper() if args else ""
    if len(args) != 4 or side not in ("KÖP", "SÄLJ"):
        sys.exit("Använd: trade.py --bot ID booked KÖP|SÄLJ TICKER ANTAL KURS [--courtage KR]")
    rk = DC.current() or DC.load()
    tk = DC.resolve(args[1], rk)
    try:
        qty = int(args[2])
    except ValueError:
        sys.exit("Nej: antalet ska vara ett heltal.")
    if qty <= 0:
        sys.exit("Nej: antalet ska vara större än noll.")
    if tk not in latest()[0]:
        outside(tk)
    o = L.add_order(tk, side, qty, f"Avstämning mot {B.live()}: avslut utan väntande förslag")
    try:
        filled([o["id"], args[3]] + fee)
    except SystemExit:
        L.cancel_orders([o["id"]], "avstämningen gick inte att bokföra")
        raise


def plan():
    """Forskningsmomentum (bot/decil.py): lägger de order som saknas för att boten ska äga månadens lista, och visar
    listan. Går att köra hur ofta som helst: det som redan väntar lämnas."""
    if not DC.started():
        sys.exit(f"Nej: {B.name()} har inte börjat. Erik slår på kopplingen till {B.live()} för kontot och kör "
                 f"trade.py --bot {B.current()} connected. Först då räknas listan och läggs förslag.")
    try:
        rk = DC.refresh()
    except Exception as ex:
        sys.exit(f"Nej: månadens lista gick inte att räkna ({ex}). Försök igen om en stund.")
    _, pos = L.state()
    for tk in {r["ticker"] for r in DC.targets(rk, DC.vetoed())} | set(pos):
        if tk not in latest()[0]:
            outside(tk)                            # kursen hämtas nu, och ticken hämtar den sedan själv
    prices, fx = latest()
    open_mkts = [m for m in C.MARKETS if hours.is_open(m)]
    lines = DC.step(prices, fx, open_mkts)
    print("\n".join(DC.status(prices, fx)))
    if "SE" not in open_mkts:
        print("Stockholm är stängt: inga nya förslag läggs nu.")
    elif lines:
        print("Nya förslag: " + ", ".join(lines) + ".")
    else:
        print("Inga nya förslag: kontot följer listan, eller så väntar det som redan är lagt.")
    for o in L.orders():
        if o["status"] == "väntar":
            px = prices.get(o["ticker"])
            print(f"  väntar {o['id']} {o['side']} {o['qty']} {o['ticker']}" + (f" (senast {px:.2f})" if px else "") + f": {o['reason'][:90]}")


def veto(args):
    """`veto TICKER "skäl"`: LLM-lagrets enda beslut. Loggas med skäl, tid, kurs och ersättare innan utfallet är känt,
    och mäts sedan mot ersättaren i `q.py eval`."""
    args = list(args)
    own = "--praktiskt" not in args                # praktiskt hinder (går inte att handla, Erik avböjde): mäts inte som omdöme
    args = [a for a in args if a != "--praktiskt"]
    if len(args) < 2:
        sys.exit('Använd: trade.py --bot ID veto TICKER "vad du har läst och varför det talar emot aktien" [--praktiskt]')
    prices, _ = latest()
    rk = DC.current()
    tk = DC.resolve(args[0], rk)
    if tk not in prices:
        outside(tk)
        prices, _ = latest()
    try:
        v = DC.veto(tk, args[1], prices, own=own)
    except ValueError as ex:
        sys.exit(f"Nej: {ex}")
    repl = v["replaced_by"]
    if repl and repl not in prices:
        outside(repl)
    note(f"VETO {v['ticker']} (plats {v['rank']}, kurs {v['price']:.2f}, {'ägs och säljs' if v['held'] else 'ägs inte'}): {v['reason']} "
         + (f"Ersätts av {repl}." if repl else "Ingen ersättare kvar på listan: platsen står i kassa."))
    print(f"Struken: {v['ticker']} till och med {DC.month_end(v['month'])}. " + (f"Platsen går till {repl}." if repl else "Ingen ersättare kvar på listan.")
          + " Vetot går inte att ta tillbaka och mäts mot ersättaren i q.py eval.")
    plan()


def watch(args):
    me = B.current()                               # listan är gemensam: varje LLM-bot får lägga till, och ta bort sitt eget
    if args and B.engine():
        sys.exit(f"Nej: {B.name()} följer månadens lista och har inga egna platser på bevakningslistan.")
    if not args:
        d = W.load()
        cur = W.current()
        se = sorted(t for t in cur if C.market_of(t) == "SE")
        us = sorted(t for t in cur if C.market_of(t) == "US")
        print(f"Bevakar {len(cur)} av max {C.WATCH_MAX} ({len(se)} Stockholm, {len(us)} USA). "
              f"Dina egna platser {W.slots_used(d, me)}/{C.WATCH_SLOTS}. Dina ändringar idag {W.changes_today(d, B.current())}/{C.WATCH_MAX_CHANGES_PER_DAY}.")
        for t, v in d["added"].items():           # skälet bara för det egna och det automatiska
            mine = v.get("auto") or v.get("by", "main") == me
            print(f"  + {t} sedan {v['added'][:10]}" + (f": {v['reason'][:90]}" if mine else ""))
        for t, bots in d["follow"].items():
            if me in bots:
                print(f"  = {t} på egen plats sedan {bots[me]['added'][:10]}: {bots[me]['reason'][:90]}")
        for t, v in d["removed"].items():
            print(f"  - {t} (startlistan) borttagen {v['date'][:10]}: {v['reason'][:80]}")
        print("Stockholm: " + " ".join(x.removesuffix(".ST") for x in se))
        print("USA: " + " ".join(us))
        return
    op = args[0]
    try:
        if op == "add" and len(args) >= 4:
            r = W.add(args[1], args[2].split(","), args[3], by=me, held=H.anywhere())
            note(f"BEVAKNING + {r}: {args[3]}")
            print(f"Bevakar nu {r}. Kurser, nyheter och insyn kommer från nästa tick.")
        elif op == "drop" and len(args) >= 3:
            t = W.drop(args[1], args[2], H.anywhere(), by=me)
            note(f"BEVAKNING − {t}: {args[2]}")
            print(f"Slutar bevaka {t}." if t not in W.current() else f"{t} tar inte längre någon av dina platser, men ligger kvar på listan.")
        else:
            sys.exit('Använd: trade.py watch add TICKER "sökord,sökord" "motivering" | watch drop TICKER "motivering"')
    except ValueError as ex:
        sys.exit(f"Nej: {ex}")


def status():
    cash, pos = L.state()
    prices, fx = latest()
    print(f"{B.name()} ({B.current()}). ", end="")
    print(f"Kassa: {cash:.2f} kr   Värde: {cash + L.value(pos, prices, fx):.2f} kr   USD/SEK {fx.get('USD', '?')}")
    for m in C.MARKETS:
        print(f"  {C.MARKETS[m]['name']}: {hours.status(m)} ({hours.hours_today(m)} svensk tid)")
    plans, reg = EX.load(), I.load()
    for tk, p in pos.items():
        px = prices.get(tk, p["avg_local"])
        print(f"  {tk:16} {p['kind']:6} {p['qty']:>5} st  inköp {p['avg_local']:.2f} {p['currency']}  nu {px:.2f}  {px / p['avg_local'] - 1:+.2%}"
              f"  {EX.describe(plans.get(tk), p, EX.underlying(tk, reg.get(tk)))}")
    conds = CO.load()
    for o in L.orders():
        if o["status"] == "väntar":
            print(f"  väntar {o['id']} {o['side']} {o['qty']} {o['ticker']}"
                  + (f" · villkor: {CO.describe(conds[o['id']])}" if o["id"] in conds else ""))
    print(f"Köp denna vecka: {buys_this_week()}")


ORDER_CMDS = ("buy", "cert", "mini", "option", "sell", "cancel", "exit", "filled", "booked", "veto", "plan")
OWN_CHOICE = ("buy", "cert", "mini", "option", "sell", "exit")     # order som boten själv väljer: inte för en bot med regelmotor

if __name__ == "__main__":
    a = B.take_flag(sys.argv[1:])
    if not a:
        sys.exit(__doc__)
    cmd = a[0]
    cond = None
    if cmd in ("buy", "cert", "mini", "option"):     # exit har egna flaggor (--under, --över)
        try:
            a, cond = CO.take(a)
        except ValueError as ex:
            sys.exit(f"Nej: {ex}")
    if cmd in ORDER_CMDS and B.current() in B.RULE_BOTS:
        sys.exit(f"Nej: {B.name()} är en regelbot och handlar bara själv i ticken (bot/rulebots.py).")
    if B.engine() and cmd in OWN_CHOICE:
        sys.exit(f"Nej: {B.name()} handlar bara efter månadens lista (bot/decil.py). Du kan stryka en aktie med "
                 f"`trade.py --bot {B.current()} veto TICKER \"skäl\"` och lägga förslagen med `trade.py --bot {B.current()} plan`, "
                 "men aldrig köpa något utanför listan eller sälja utan veto.")
    if cmd in ("veto", "plan") and not B.engine():
        sys.exit(f"Nej: {B.name()} har ingen regelmotor. veto och plan gäller bara forskningsmomentum (Momo).")
    if B.live() and cmd in ("cert", "mini", "option"):
        sys.exit(f"Nej: {B.name()} handlar på ett riktigt konto hos {B.live()} och än så länge bara aktier och börshandlade fonder (buy, sell): "
                 f"verktyget kan inte bokföra ett verkligt certifikat, en mini eller en option än. Skriv det i önskelistan om du vill ha dem.")
    if B.live() and cond:                          # ingen regel utan en gräns i verktyget: ticken kan inte be Erik om godkännande
        sys.exit(f"Nej: villkorade köp går inte hos {B.live()}, där varje order godkänns för hand. Lägg förslaget när villkoret är uppfyllt.")
    # order får inte läggas mitt i en tick som fyller och skriver om orders.csv
    with lock.held() if cmd in ORDER_CMDS else nullcontext():
        COND = (*cond_check(cmd, a, cond), cond) if cond else None
        if cmd in ("buy", "cert", "mini"):
            try:
                (buy(a[1], int(a[2]), need_tag(a[3])) if cmd == "buy" else cert(a[1], a[2], a[3], a[4], need_tag(a[5]))
                 if cmd == "cert" else mini(a[1], a[2], a[3], a[4], need_tag(a[5])))
            finally:
                COND = None
        elif cmd == "option":
            option(a[1], a[2], a[3], a[4], a[5], need_tag(a[6]))
        elif cmd == "sell":
            sell(a[1], a[2], a[3])
        elif cmd == "cancel":
            cancel(a[1])
        elif cmd == "filled":
            filled(a[1:])
        elif cmd == "booked":
            booked(a[1:])
        elif cmd == "plan":
            plan()
        elif cmd == "veto":
            veto(a[1:])
        elif cmd == "connected":
            if not B.live():
                sys.exit(f"Nej: {B.name()} har ingen mäklarkoppling.")
            try:
                end = B.connected(a[1] if len(a) > 1 else None)
            except ValueError:
                sys.exit("Använd: trade.py --bot ID connected [ÅÅÅÅ-MM-DD]")
            print(f"Kopplingen till {B.live()} gäller till {end}. q.py påminner de sista {B.LIVE_WARN} dagarna.")
        elif cmd == "alarm":
            alarm(a[1:])
        elif cmd == "exit":
            exit_plan(a[1:])
        elif cmd == "note":
            note(a[1])
        elif cmd == "skip":
            skip(a[1], a[2], need_tag(a[3]))
        elif cmd == "bot":
            bot(a[1:])
        elif cmd == "tips":
            tips(a[1:])
        elif cmd == "think":
            think(a[1:])
        elif cmd == "ask":
            ask(a[1:], now=True)
        elif cmd == "answer":
            answer(a[1], a[2])
        elif cmd == "watch":
            watch(a[1:])
        elif cmd == "status":
            status()
        elif cmd == "round":
            B.start_round(B.current())
            print(f"Runda för {B.name()} ({B.current()}): trade.py och q.py utan --bot {B.current()} stoppas nu i tre timmar.")
        else:
            sys.exit(f"Okänt kommando: {cmd}. Kör trade.py utan argument för hjälp.")
        if B.live() and cmd in ("buy", "sell", "plan", "veto"):
            print(f"OBS: det här är ett förslag, ingen order. Förbered den hos {B.live()} med mäklarens koppling och ge Erik länken. "
                  f"Den bokförs först när den står i {B.live()}s transaktioner: trade.py --bot {B.current()} filled ORDER-ID KURS [ANTAL].")

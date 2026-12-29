"""Botarna som tävlar mot varandra. Alla delar marknadsdatan (kurser, nyheter, insyn, triggers) och har var sin
portfölj på 10 000 kr, med egen bokföring, dagbok, strategi, önskelista, repliker och frågor. De vet inte om varandra.

  main      Termy  LLM med vårt regelverk (data/STRATEGY.md). Den ursprungliga boten, data direkt i data/.
  fri       Nettan  LLM med helt eget omdöme: bara de hårda riskspärrarna, ingen automatisk stopp, egen strategi.
  mon       Monty  Nettans upplägg mot ett riktigt konto hos Montrose: boten förbereder ordern, Erik godkänner den.
  tes       Tessa  LLM som läser djupt och tänker långsiktigt: en tes per innehav, en runda om dagen.
  momo      Momo   Forskningsmomentum mot ett riktigt konto hos Montrose: regeln väljer, LLM-rundan får bara stryka.
  skugga    Skuggan  Momos regel utan veton, på papper. Visar vad LLM-lagret tillför.
  momentum  Trendy  Regel: de fem starkaste aktierna i bevakningslistan på 12-1 månader, ombalanseras månadsvis.
  index     Indy   Regel: köp och behåll 50/50 OMXS30 och S&P 500. Golvet efter avgifter som alla ska slå.

Regelbotarna körs av ticken (bot/rulebots.py). LLM-botarna körs av var sin schemalagd runda (prompterna i docs/),
som börjar med `trade.py --bot <id> round` och sedan ger `--bot <id>` till varje trade.py och q.py. Rundmarkören
(data/.round) gör att ett anrop utan flaggan, eller med en annan bot, stoppas i stället för att skriva i fel portfölj.
tick.py och report.py körs alltid som Termy (main).

`rules` skriver över riskreglerna i bot/config.py för en bot. None betyder ingen automatisk stopp.
Riktmärkena för storlek (derivat, köp per vecka) är desamma för alla och är varningar, inga spärrar (2026-12-19).
`rounds` är tiderna (svensk tid) för botens egen schemalagda molnrunda, och måste följa uppgiften i Claude. Den
används bara till "nästa koll" i panelen. Utan `rounds` gäller Termys SCHEDULED_ROUNDS.
`live` är mäklaren för en bot som handlar på ett riktigt konto. Då fyller ticken aldrig botens order: de väntar
tills Erik godkänt dem hos mäklaren och rundan bokför det verkliga avslutet (`trade.py filled`). Boten själv kan
inte lägga en order: mäklarens koppling förbereder den bara. `fees` är mäklarens avgifter, annars bot/config.py.
"""
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from contextlib import contextmanager

from . import config as C

BOTS = {
    "main": {"name": "Termy", "kind": "llm", "risk": "hög",
             "strategy": "Händelsestyrd med vårt regelverk: insyn, rapporter, relativ styrka och nyheter, med hävstång.",
             # stopp och vinstskydd är frivilliga sedan 2026-12-21 (med Erik): Termy sätter dem själv per post med
             # `trade.py exit`. Poster som öppnats före det datumet behåller de automatiska (legacy_before).
             "rules": {"stop": None, "stop_deriv": None, "trail": False, "legacy_before": "2026-12-21"}},
    "fri": {"name": "Nettan", "kind": "llm", "risk": "valfri",
            "strategy": "Helt eget omdöme. Samma data, inga strategiregler, skriver sin egen strategi.",
            "rounds": ["10:00", "13:00", "16:00", "17:00", "19:00", "21:00"],
            "rules": {"stop": None, "stop_deriv": None, "trail": False}},
    # Monty (2026-12-20, med Erik): Nettans upplägg utan hennes historik, mot Eriks konto hos Montrose. Bara aktier
    # och börshandlade fonder. Avgifterna är Montroses lägsta nivå (Access) enligt prislistan 2026-12-10.
    "mon": {"name": "Monty", "kind": "llm", "risk": "valfri", "live": "Montrose",
            "strategy": "Nettans upplägg mot ett riktigt konto hos Montrose. Förbereder ordern, Erik godkänner.",
            "rounds": ["08:50", "09:45", "12:45", "15:45", "18:45", "21:45"],   # molnuppgiften "LLMäklaren Montys runda". 08:50 är morgonrundan före öppning
            "fees": {"rate": 0.0015, "min_sek": 1.0, "max_sek": {"SE": 99.0}, "fx": 0.0012},
            "rules": {"stop": None, "stop_deriv": None, "trail": False}},
    "tes": {"name": "Tessa", "kind": "llm", "risk": "medel",
            "strategy": "Läser djupt och tänker långsiktigt: en tes per innehav, veckor till månader.",
            "rounds": ["17:45"],
            # inget stopp som vi sätter åt henne (2026-12-21, med Erik): hon sätter det själv per post med `trade.py exit`.
            # Poster från före det datumet behåller stoppet de öppnades med (legacy_stop).
            "rules": {"stop": None, "stop_deriv": None, "trail": False, "legacy_before": "2026-12-21",
                      "legacy": {"stop": 0.10, "stop_deriv": 0.25, "trail": False}}},
    # Momo (2026-12-29, med Erik): forskningsmomentum mot ett eget riktigt konto hos Montrose. Regeln väljer aktierna
    # (bot/decil.py), LLM-rundan får bara stryka. `kind` hybrid: regelstyrda förslag, men egen runda, dagbok och repliker.
    "momo": {"name": "Momo", "kind": "hybrid", "risk": "hög", "live": "Montrose", "engine": "decil", "start_cash": 20_000.0,
             "strategy": "Forskningsmomentum: de tio starkaste på 12-1 månader bland Stockholms större bolag, med trendfilter. "
                         "Regeln väljer, LLM-rundan får bara stryka. Erik godkänner varje order.",
             "rounds": ["10:15", "15:15"],
             "fees": {"rate": 0.0015, "min_sek": 1.0, "max_sek": {"SE": 99.0}, "fx": 0.0012},
             "rules": {"stop": None, "stop_deriv": None, "trail": False}},
    # Skuggan: samma regel utan veton, på papper och med samma avgifter. Skillnaden mot Momo är vad LLM-lagret tillför.
    # `private`: hon äger i stort sett det Momo äger, så hon visas lika lite som Momo i den publika panelen.
    "skugga": {"name": "Skuggan", "kind": "regel", "risk": "hög", "engine": "decil", "start_cash": 20_000.0, "private": True, "shadow_of": "momo",
               "strategy": "Momos regel utan veton, på papper: skillnaden mot Momo visar vad LLM-lagret tillför.",
               "fees": {"rate": 0.0015, "min_sek": 1.0, "max_sek": {"SE": 99.0}, "fx": 0.0012},
               "rules": {"stop": None, "stop_deriv": None, "trail": False}},
    # Trendy hette Momo till 2026-12-29, då namnet gick till den riktiga boten. Id, bokföring och regler är desamma.
    "momentum": {"name": "Trendy", "kind": "regel", "risk": "medel–hög",
                 "strategy": "De fem starkaste aktierna på 12-1 månader över sitt 200-dagarssnitt. Månadsvis.",
                 "rules": {"stop": 0.15, "stop_deriv": None, "trail": False}},
    "index": {"name": "Indy", "kind": "regel", "risk": "index",
              "strategy": "Köp och behåll 50/50 OMXS30 och S&P 500. Golvet efter avgifter.",
              "rules": {"stop": None, "stop_deriv": None, "trail": False}},
}
ORDER = list(BOTS)
RULE_BOTS = [b for b, v in BOTS.items() if v["kind"] == "regel"]
ENGINE_BOTS = [b for b, v in BOTS.items() if v.get("engine")]      # handlar bara efter en regelmotors lista (bot/decil.py)

DEFAULTS = {"stop": C.STOP_LOSS_PCT, "stop_deriv": C.STOP_LOSS_DERIV, "trail": True}


def current() -> str:
    return C.bot_id()


def name(bot=None) -> str:
    return BOTS.get(bot or current(), {}).get("name", bot or current())


def rounds(bot=None):
    """Botens egna rundtider, eller None för Termys schema (SCHEDULED_ROUNDS)."""
    return BOTS.get(bot or current(), {}).get("rounds")


def live(bot=None):
    """Mäklaren om boten handlar på ett riktigt konto (order väntar på Eriks godkännande), annars None."""
    return BOTS.get(bot or current(), {}).get("live")


def engine(bot=None):
    """Regelmotorn som väljer botens aktier (bot/decil.py), eller None för en bot som väljer själv eller har egna regler."""
    return BOTS.get(bot or current(), {}).get("engine")


def private(bot=None) -> bool:
    """Visas aldrig i den publika panelen: en bot med riktigt konto, och en som avslöjar vad en sådan äger."""
    v = BOTS.get(bot or current(), {})
    return bool(v.get("live") or v.get("private"))


def start_cash(bot=None) -> float:
    """Botens startkapital i kronor."""
    return BOTS.get(bot or current(), {}).get("start_cash", C.START_CASH)


def fees(bot=None):
    """Botens egna avgifter (en riktig mäklares prislista), eller None för de antagna i bot/config.py."""
    return BOTS.get(bot or current(), {}).get("fees")


LIVE_DAYS, LIVE_WARN = 90, 14        # mäklarens koppling gäller i 90 dagar och måste sedan slås på igen av Erik


def _broker_file():
    return C.bot_dir() / "broker.json"


def connected(day: str | None = None) -> str:
    """Sparar dagen då Erik slog på (eller förnyade) mäklarens koppling. Ger dagen den går ut."""
    d = date.fromisoformat(day) if day else datetime.now(C.TZ).date()
    _broker_file().write_text(json.dumps({"connected": d.isoformat()}), encoding="utf-8")
    return (d + timedelta(days=LIVE_DAYS)).isoformat()


def renewal(today: date | None = None):
    """(sista dag, dagar kvar) för mäklarens koppling, eller None om boten saknar riktigt konto eller dagen är okänd."""
    if not live():
        return None
    try:
        d = date.fromisoformat(json.loads(_broker_file().read_text(encoding="utf-8"))["connected"])
    except (OSError, ValueError, KeyError):
        return None
    end = d + timedelta(days=LIVE_DAYS)
    return end.isoformat(), (end - (today or datetime.now(C.TZ).date())).days


def renewal_line(today: date | None = None) -> str | None:
    """Raden om kopplingen till q.py: en påminnelse de sista LIVE_WARN dagarna, och ett larm när den gått ut."""
    if not live():
        return None
    r = renewal(today)
    if r is None:
        return (f"OBS: okänt när kopplingen till {live()} slogs på. Erik: kör trade.py --bot {current()} connected ÅÅÅÅ-MM-DD.")
    end, left = r
    if left < 0:
        return f"OBS: kopplingen till {live()} gick ut {end}. Erik måste slå på den igen hos {live()} och köra trade.py --bot {current()} connected."
    if left <= LIVE_WARN:
        return (f"OBS: kopplingen till {live()} går ut {end}, om {left} dagar. Påminn Erik: slå på den igen hos {live()} och kör "
                f"trade.py --bot {current()} connected.")
    return f"Kopplingen till {live()} gäller till {end} ({left} dagar kvar)."


def _alarm_file():
    return C.bot_dir() / "alarms.json"


def alarms() -> list:
    """Kurslarm som boten satt hos mäklaren. Larmen ligger hos mäklaren: det här är botens minne av dem, så att hon
    tar bort ett larm när posten är såld eller nivån inte gäller längre."""
    try:
        return json.loads(_alarm_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def alarm_add(ticker: str, alarm_id: str, text: str, held: bool = True) -> dict:
    """`held`: boten äger aktien eller väntar på ett köp när larmet sätts. Annars är det ett larm på ett case hon följer."""
    rows = alarms()
    if any(str(r["id"]) == str(alarm_id) for r in rows):
        raise ValueError(f"larm {alarm_id} står redan i listan")
    row = {"id": str(alarm_id), "ticker": ticker.upper(), "text": text.strip(), "set": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), "held": bool(held)}
    _alarm_file().write_text(json.dumps(rows + [row], ensure_ascii=False, indent=1), encoding="utf-8")
    return row


def alarm_drop(alarm_id: str) -> dict:
    rows = alarms()
    hit = [r for r in rows if str(r["id"]) == str(alarm_id)]
    if not hit:
        raise ValueError(f"hittar inget larm med id {alarm_id}")
    _alarm_file().write_text(json.dumps([r for r in rows if r not in hit], ensure_ascii=False, indent=1), encoding="utf-8")
    return hit[0]


def alarm_lines(held: set) -> list[str]:
    """Rader till q.py: larmen som finns, och överst de som ska bort för att boten inte äger aktien längre."""
    out = []
    for r in alarms():
        gone = r.get("held", True) and r["ticker"] not in held and r["ticker"].removesuffix(".ST") not in {h.removesuffix(".ST") for h in held}
        out.append((f"STÄDA: kurslarm {r['id']} på {r['ticker']} gäller en aktie du inte äger längre. Ta bort det hos {live()} "
                    f"(delete_price_alert) och kör trade.py --bot {current()} alarm drop {r['id']}." if gone else
                    f"Kurslarm {r['id']} på {r['ticker']} sedan {r['set'][:10]}{'' if r.get('held', True) else ' (bevakning, äger inte)'}: {r['text']}"))
    return sorted(out, key=lambda s: not s.startswith("STÄDA"))


def rule(key, bot=None, opened=None):
    """Botens regel. `opened`: när posten öppnades. En post från före botens `legacy_before` behåller de gamla
    automatiska reglerna (DEFAULTS), så att ett innehav inte tappar sitt stopp när regeln ändras."""
    r = BOTS.get(bot or current(), {}).get("rules", {})
    if opened and r.get("legacy_before") and opened[:10] < r["legacy_before"]:
        return {**DEFAULTS, **r.get("legacy", {})}[key]
    return r[key] if key in r else DEFAULTS[key]


def check(bot: str) -> str:
    if bot not in BOTS:
        raise SystemExit(f"Okänd bot {bot!r}. Botar: {', '.join(BOTS)}")
    return bot


@contextmanager
def use(bot: str):
    """Allt inuti gäller botens portfölj och filer. Återställer föregående bot efteråt."""
    check(bot)
    before = os.environ.get("STOCKBOT_PORTFOLIO")
    os.environ["STOCKBOT_PORTFOLIO"] = bot
    try:
        yield bot
    finally:
        if before is None:
            os.environ.pop("STOCKBOT_PORTFOLIO", None)
        else:
            os.environ["STOCKBOT_PORTFOLIO"] = before


ROUND = C.DATA / ".round"             # bara i rundans arbetskopia: följer inte med till Supabase
ROUND_HOURS = 3


def round_bot():
    """Boten vars runda pågår i den här arbetskopian, eller None. Markören går ut efter ROUND_HOURS."""
    try:
        if time.time() - ROUND.stat().st_mtime > ROUND_HOURS * 3600:
            return None
        b = ROUND.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return b if b in BOTS else None


def start_round(bot: str):
    """Första steget i en annan bots runda: härifrån stoppas varje trade.py och q.py som inte är för den boten."""
    if check(bot) == "main":
        ROUND.unlink(missing_ok=True)
        return
    C.DATA.mkdir(parents=True, exist_ok=True)
    ROUND.write_text(bot, encoding="utf-8")


def take_flag(argv: list[str]) -> list[str]:
    """Plockar `--bot ID` ur argumenten och väljer boten för resten av körningen. Utan flaggan gäller
    STOCKBOT_PORTFOLIO, och utan den Termy. Pågår en annan bots runda här (`round`) måste boten vara den."""
    args = list(argv)
    if "--bot" in args:
        i = args.index("--bot")
        if i + 1 >= len(args):
            sys.exit("Använd: --bot " + "|".join(BOTS))
        os.environ["STOCKBOT_PORTFOLIO"] = check(args[i + 1])
        del args[i:i + 2]
    else:
        check(current())
    rb = round_bot()
    if rb and rb != current() and args[:1] != ["round"]:
        sys.exit(f"Nej: det här är {name(rb)}s runda. Lägg till --bot {rb} (nu gällde {name()}, {current()}).")
    return args

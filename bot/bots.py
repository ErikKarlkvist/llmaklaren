"""Botarna som tävlar mot varandra. Alla delar marknadsdatan (kurser, nyheter, insyn, triggers) och har var sin
portfölj på 10 000 kr, med egen bokföring, dagbok, strategi, önskelista, repliker och frågor. De vet inte om varandra.

  main      Termy  LLM med vårt regelverk (data/STRATEGY.md). Den ursprungliga boten, data direkt i data/.
  fri       Nettan  LLM med helt eget omdöme: bara de hårda riskspärrarna, ingen automatisk stopp, egen strategi.
  tes       Tessa  LLM som läser djupt och tänker långsiktigt: en tes per innehav, en runda om dagen.
  momentum  Momo   Regel: de fem starkaste aktierna i bevakningslistan på 12-1 månader, ombalanseras månadsvis.
  index     Indy   Regel: köp och behåll 50/50 OMXS30 och S&P 500. Golvet efter avgifter som alla ska slå.

Regelbotarna körs av ticken (bot/rulebots.py). LLM-botarna körs av var sin schemalagd runda (prompterna i docs/),
som börjar med `trade.py --bot <id> round` och sedan ger `--bot <id>` till varje trade.py och q.py. Rundmarkören
(data/.round) gör att ett anrop utan flaggan, eller med en annan bot, stoppas i stället för att skriva i fel portfölj.
tick.py och report.py körs alltid som Termy (main).

`rules` skriver över riskreglerna i bot/config.py för en bot. None betyder ingen automatisk stopp.
Riktmärkena för storlek (derivat, köp per vecka) är desamma för alla och är varningar, inga spärrar (2026-12-19).
`rounds` är tiderna (svensk tid) för botens egen schemalagda molnrunda, och måste följa uppgiften i Claude. Den
används bara till "nästa koll" i panelen. Utan `rounds` gäller Termys SCHEDULED_ROUNDS.
"""
import os
import sys
import time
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
    "tes": {"name": "Tessa", "kind": "llm", "risk": "medel",
            "strategy": "Läser djupt och tänker långsiktigt: en tes per innehav, veckor till månader.",
            "rounds": ["17:45"],
            "rules": {"stop": 0.10, "stop_deriv": 0.25, "trail": False}},
    "momentum": {"name": "Momo", "kind": "regel", "risk": "medel–hög",
                 "strategy": "De fem starkaste aktierna på 12-1 månader över sitt 200-dagarssnitt. Månadsvis.",
                 "rules": {"stop": 0.15, "stop_deriv": None, "trail": False}},
    "index": {"name": "Indy", "kind": "regel", "risk": "index",
              "strategy": "Köp och behåll 50/50 OMXS30 och S&P 500. Golvet efter avgifter.",
              "rules": {"stop": None, "stop_deriv": None, "trail": False}},
}
ORDER = list(BOTS)
RULE_BOTS = [b for b, v in BOTS.items() if v["kind"] == "regel"]

DEFAULTS = {"stop": C.STOP_LOSS_PCT, "stop_deriv": C.STOP_LOSS_DERIV, "trail": True}


def current() -> str:
    return C.bot_id()


def name(bot=None) -> str:
    return BOTS.get(bot or current(), {}).get("name", bot or current())


def rounds(bot=None):
    """Botens egna rundtider, eller None för Termys schema (SCHEDULED_ROUNDS)."""
    return BOTS.get(bot or current(), {}).get("rounds")


def rule(key, bot=None, opened=None):
    """Botens regel. `opened`: när posten öppnades. En post från före botens `legacy_before` behåller de gamla
    automatiska reglerna (DEFAULTS), så att ett innehav inte tappar sitt stopp när regeln ändras."""
    r = BOTS.get(bot or current(), {}).get("rules", {})
    if opened and r.get("legacy_before") and opened[:10] < r["legacy_before"]:
        return DEFAULTS[key]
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

"""Alla regler och inställningar för papperstradingen. Ändras bara mellan testperioder."""
import json
import os
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
# Testerna pekar om data och panelens data.json till en tillfällig mapp, så att de aldrig rör den riktiga portföljen.
DATA = Path(os.environ.get("YOLOBOT_DATA") or ROOT / "data")
DASHBOARD = Path(os.environ.get("YOLOBOT_DASHBOARD") or ROOT / "dashboard")
# Molnläge (YOLOBOT_DB_URL): tillståndsfilerna hämtas från Supabase innan något läser dem. Annars händer inget här.
from . import cloud  # noqa: E402
cloud.attach(DATA)



# --- flera botar (bot/bots.py) -------------------------------------------------------------------------------
# Marknadsdatan (kurser, nyheter, insyn, triggers, latest.json, databasen) är gemensam och ligger i data/.
# Varje bot har sin egen bokföring och sina egna filer (dagbok, strategi, önskelista, repliker, utgångar …).
# Termy är boten "main" och har sina filer kvar direkt i data/, precis som före de andra botarna.
# Övriga botar har sina i data/bots/<id>/ och sin bokföring under portfolio=<id> i Supabase.
# Vilken bot som gäller avgörs av STOCKBOT_PORTFOLIO (sätts av --bot i trade.py och q.py, eller av bots.use).

def bot_id() -> str:
    return cloud.portfolio()


def bot_dir() -> Path:
    b = bot_id()
    if b == "main":
        return DATA
    d = DATA / "bots" / b
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        for name in ("STRATEGY.md", "FEATURE_REQUESTS.md"):     # botens startversioner, om de finns
            src = ROOT / "seed" / "bots" / b / name
            if src.exists():
                (d / name).write_bytes(src.read_bytes())
    return d


class BotPath(os.PathLike):
    """En fil som hör till den bot som gäller när filen används, inte när modulen importerades.
    Beter sig som en Path (exists, open, read_text, stem, parent …), så att koden som läser och skriver den är oförändrad."""
    def __init__(self, name: str):
        self.name = name

    def now(self) -> Path:
        return bot_dir() / self.name

    def __fspath__(self):
        return str(self.now())

    def __getattr__(self, attr):
        return getattr(self.now(), attr)

    def __truediv__(self, other):
        return self.now() / other

    def __eq__(self, other):
        return self.now() == (other.now() if isinstance(other, BotPath) else other)

    def __hash__(self):
        return hash(self.name)

    def __str__(self):
        return str(self.now())

    def __repr__(self):
        return f"BotPath({self.now()})"


# Strategin och önskelistan är botens egna och ligger med övrigt tillstånd i data/ (i molnläge i Supabase).
# Finns de inte än kopieras startversionerna från seed/ (för andra botar än Termy: seed/bots/<id>/).
STRATEGY = BotPath("STRATEGY.md")
FEATURES = BotPath("FEATURE_REQUESTS.md")
REFLECTION = DATA / "REFLECTION.md"      # Termys veckoreflektioner, nyaste överst (sista rundan i veckan)
for _name in ("STRATEGY.md", "FEATURE_REQUESTS.md", "REFLECTION.md"):
    if not (DATA / _name).exists() and (ROOT / "seed" / _name).exists():
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / _name).write_bytes((ROOT / "seed" / _name).read_bytes())
TZ = ZoneInfo("Europe/Stockholm")       # bokföringens klocka

START_CASH = 10_000.0                   # SEK
MONTHLY_GOAL = 1_000.0                  # målet: kr vinst på en kalendermånad. Låser inte upp något (2026-12-19)

# Marknader. Tiderna är lokal tid på respektive börs (kontinuerlig handel).
MARKETS = {
    "SE": {"name": "Stockholm", "tz": ZoneInfo("Europe/Stockholm"), "open": time(9, 0), "close": time(17, 25),
           "half_close": time(12, 55), "currency": "SEK", "benchmark": "^OMX", "bench_name": "OMXS30"},
    "US": {"name": "New York", "tz": ZoneInfo("America/New_York"), "open": time(9, 30), "close": time(16, 0),
           "half_close": time(13, 0), "currency": "USD", "benchmark": "^GSPC", "bench_name": "S&P 500"},
}
FX_TICKERS = {"USD": "SEK=X"}           # USD/SEK från Yahoo

# Avanza Mini: 0,25 %, minst 1 kr (Sverige) eller 1 USD (USA). Valutaväxling 0,25 % åt varje håll.
COURTAGE = {"SE": (0.0025, 1.0), "US": (0.0025, 1.0)}   # (andel, minimum i lokal valuta)
FX_FEE = 0.0025
SLIPPAGE = 0.0005                       # 0,05 % mot oss på varje fyllning

# Riktmärken för storlek. Sedan 2026-12-19 (med Erik) är de inga spärrar: boten väljer själv, och trade.py varnar
# bara när ett riktmärke passeras och visar botens eget facit för verktyget, skälet och aktien. Kassan är gränsen.
BIG_POSITION_PCT = 0.25                 # en aktiepost över så stor andel av portföljen ger en varning
MAX_DERIV_PCT = 0.15                    # per certifikat, mini future eller optionsposition på index (insatt belopp)
MAX_DERIV_PCT_STOCK = 0.10              # samma på en enskild aktie, som kan gapa förbi stoppen (TSLA-minin 7/12, med Erik 11/12)
MAX_DERIV_TOTAL = 0.40                  # alla derivat tillsammans
MAX_BUYS_PER_WEEK = 20                  # fler köp än så på en vecka ger en varning om avgifterna
STOP_LOSS_PCT = 0.04                    # aktier, från inköpspris
STOP_LOSS_DERIV = 0.20                  # certifikat och minis, från inköpskurs. Optioner har ingen stopp (max förlust = premien)
# Vinstskydd (bot/exits.py, överenskommet med Erik 2026-12-09): när en post som mest varit uppe så här mycket från
# inköp flyttas stoppet upp så att minst TRAIL_KEEP av toppvinsten behålls. Före det gäller stoppen ovan.
TRAIL_START = 0.04                      # aktier
TRAIL_START_DERIV = 0.10                # certifikat och minis
TRAIL_KEEP = 0.5

# Insats per skäl efter hur skälet har gått hittills (bot/review.py, `q.py eval`). Andel av portföljen för en ny
# aktiepost: en riktlinje i strategin, ingen spärr i trade.py. Nivå 1 är start. Upp när skälet slår index, ned när det inte gör det.
SIZE_LEVELS = {0: 0.075, 1: 0.15, 2: 0.20, 3: 0.25}
SIZE_MIN_N = {2: 3, 3: 6}               # mätta positioner som krävs för nivå 2 och 3 (och 3 för att sänkas till 0)
SIZE_BEAT_UP, SIZE_BEAT_DOWN = 0.6, 0.4 # andel som slog index: minst så för att gå upp, under så för att gå ned
SKIP_DAYS = 3                           # ett avstått beslut mäts efter så många handelsdagar
SKIP_EDGE = 0.01                        # mer än så mot index åt rätt håll: missad affär. Åt fel håll: rätt att avstå

# Signaltrösklar som väcker en granskning
TRIG_REL_MOVE = 0.025                   # rörelse mot marknadens index
TRIG_VOLUME_RATIO = 2.0                 # dagens volym mot normal volym vid samma tid
FROZEN_MIN = 60                         # minuter sedan senaste stapelns start innan kurserna räknas som frusna (normalt högst ca 35)
VOL_BAR_CAP = 5.0                       # en stapel räknas högst som 5x sin normala volym vid det klockslaget (blockaffärer)
TRIG_INSIDER_KR = 500_000               # insynsköp (FI) större än så, omräknat till SEK
INSIDER_FX = {"EUR": "EURSEK=X", "GBP": "GBPSEK=X", "NOK": "NOKSEK=X", "DKK": "DKKSEK=X", "CHF": "CHFSEK=X"}  # insynsposter i andra valutor
INSIDER_PRICE_BAND = 0.15               # insynspriset i SEK måste ligga så nära aktiens kurs, annars "osäker" (fel bolag, räntepapper, skräp)
INSIDER_PROGRAM_MIN = 3                 # så många personer som köper samma dag till exakt samma pris: trolig programtilldelning
INSIDER_INTERNAL_BAND = 0.005           # köp och sälj i samma bolag samma dag räknas som samma affär när beloppen skiljer högst så här mycket
EPS_BEAT, EPS_INSIDER_DAYS = 5.0, 30    # insynsköp inom så många dagar efter ett rapportutfall minst så många procent över väntat: triggern rapport+insyn
SEC_BUY_MIN_USD = 100_000                           # insynsköp i USA (Form 4, kod P) över så mycket: trigger (bot/sec.py)
REDDIT_MIN, REDDIT_RATIO = 20, 3.0                  # så många omnämnanden på ett dygn, och så många gånger dygnet innan: trigger (bot/reddit.py)
INSIDER_CLUSTER_MIN, INSIDER_CLUSTER_DAYS = 3, 7   # så många personer med nettoköp i samma bolag inom så många dagar: kluster

# Starka triggers väcker en extra beslutsrunda mellan de schemalagda
WAKE_INSIDER_KR = 2_000_000
WAKE_REL_MOVE = 0.04                    # plus volym över TRIG_VOLUME_RATIO
WAKE_MAX_PER_DAY = 3
WAKE_QUIET_MIN = 30                     # ingen väckning så här nära en schemalagd runda
SCHEDULED_ROUNDS = ["09:45", "12:45", "15:45", "16:45", "18:45", "20:45"]
# Optionsflöde (USA): vilka förfall som läses och vad som räknas som ovanligt. Inga riskregler, bara signaltrösklar.
OPT_EXPIRIES, OPT_MIN_DAYS, OPT_MAX_DAYS = 6, 1, 45   # de sex närmaste förfallen, 1–45 dagar bort (dagens förfall är brus)
OPT_MIN_VOL, OPT_MIN_OI, OPT_VOL_OI = 1000, 100, 3    # kontrakt: volym minst 1 000 och minst 3x det som redan var öppet
OPT_TRIG_PREMIUM = 500_000                            # USD i premie för att bli en trigger
OPT_TRIG_RATIO = 3.0                                  # eller total optionsvolym så många gånger aktiens egen median
CAL_WARN_HOURS = 24                                   # trade.py varnar för hävstångsorder så här nära ett tungt besked

CLAUDE_MAC = "/opt/homebrew/bin/claude"


def find_claude() -> str:
    """Claude för extra rundor och frågeläget (`bot/wake.py`): STOCKBOT_CLAUDE_BIN om den är satt, annars den `claude`
    som ligger i PATH (t.ex. i Claudes molnmiljö), och sist Eriks Mac, där launchd startar utan Homebrew i PATH."""
    import shutil
    return os.environ.get("STOCKBOT_CLAUDE_BIN") or shutil.which("claude") or CLAUDE_MAC


CLAUDE_BIN = find_claude()

# Bevakningslistor: Yahoo-ticker -> sökord för nyhetsmatchning (gemener, hela ord).
# Det här är startlistan. Boten bygger själv vidare med `trade.py watch add|drop` (data/watchlist.json),
# inom gränserna nedan. Kandidater hittas av bot/discover.py.
SEED_SE = {
    "ABB.ST": ["abb"], "ADDT-B.ST": ["addtech"], "ALFA.ST": ["alfa laval"], "ASSA-B.ST": ["assa abloy"],
    "AZN.ST": ["astrazeneca"], "ATCO-A.ST": ["atlas copco"], "BOL.ST": ["boliden"], "EPI-A.ST": ["epiroc"],
    "EQT.ST": ["eqt"], "ERIC-B.ST": ["ericsson"], "ESSITY-B.ST": ["essity"], "EVO.ST": ["evolution"],
    "GETI-B.ST": ["getinge"], "HM-B.ST": ["h&m", "hennes & mauritz"], "HEXA-B.ST": ["hexagon"],
    "INDU-C.ST": ["industrivärden"], "INVE-B.ST": ["investor ab", "investor aktiebolag"], "LIFCO-B.ST": ["lifco"],
    "NDA-SE.ST": ["nordea"], "NIBE-B.ST": ["nibe"], "SAAB-B.ST": ["saab"], "SAND.ST": ["sandvik"],
    "SCA-B.ST": ["svenska cellulosa"], "SEB-A.ST": ["seb", "skandinaviska enskilda"],
    "SHB-A.ST": ["handelsbanken"], "SKF-B.ST": ["skf"], "SWED-A.ST": ["swedbank"], "TEL2-B.ST": ["tele2"],
    "TELIA.ST": ["telia"], "VOLV-B.ST": ["volvo"],
}
SEED_US = {
    "AAPL": ["apple"], "MSFT": ["microsoft"], "NVDA": ["nvidia"], "AMZN": ["amazon"], "GOOGL": ["alphabet", "google"],
    "META": ["meta platforms", "meta"], "TSLA": ["tesla"], "AVGO": ["broadcom"], "AMD": ["amd"], "NFLX": ["netflix"],
    "JPM": ["jpmorgan"], "LLY": ["eli lilly", "lilly"], "V": ["visa"], "COST": ["costco"], "XOM": ["exxon"],
    "ORCL": ["oracle"], "CRM": ["salesforce"], "PLTR": ["palantir"], "UBER": ["uber"], "COIN": ["coinbase"],
}

# Namn som två bolag delar: en rubrik med något av de här orden kopplas inte till aktien
NEWS_EXCLUDE = {"VOLV-B.ST": ["volvo cars", "volvo car", "volvo car ab"]}
NEWS_SUBJECT_WORDS = 5                  # bolaget måste stå bland rubrikens första ord för att en nyhet ska bli stark

WATCH_FILE = DATA / "watchlist.json"
WATCH_MAX = 80                          # aktier totalt (kostar Yahoo-anrop per tick)
WATCH_SLOTS = 20                        # egna platser per LLM-bot (fyra botar delar på WATCH_MAX)
WATCH_MAX_CHANGES_PER_DAY = 6           # tillägg + borttag per dag, så listan inte fladdrar
WATCH_MIN_TURNOVER = {"SE": 20e6, "US": 50e6}   # snittomsättning per dag i lokal valuta (likviditet)
WATCH_STALE_DAYS = 14                   # tillagd aktie utan händelser så länge föreslås för borttag
# Kandidater utanför listan (bot/discover.py). En extrem rörelse blir en trigger och aktien bevakas på prov.
CAND_SLOTS = 10                         # platser per börs, så att den ena börsen inte tränger ut den andra
CAND_REL_MOVE = 0.08                    # rörelse mot index som gör en obevakad aktie till en trigger
CAND_VOLUME_RATIO = 2.0                 # och volym mot normalt så här långt in på dagen
CAND_PRICE_BAND = 0.10                  # screenerns kurs får skilja så mycket från aktiens egna staplar, annars är den gammal eller fel
CAND_AUTO_PER_DAY = 2                   # högst så många läggs på prov per dag (räknas av WATCH_MAX_CHANGES_PER_DAY)
CAND_PROBATION_DAYS = 5                 # på prov utan händelser så länge föreslås för borttag


def market_of(ticker: str) -> str:
    if ticker.startswith("^"):
        return "US" if ticker == "^GSPC" else "SE"
    return "SE" if ticker.endswith(".ST") else "US"


def _load_watch():
    try:
        d = json.loads(WATCH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    added = {t: v["words"] for t, v in d.get("added", {}).items()}
    removed = set(d.get("removed", {}))
    se = {t: w for t, w in {**SEED_SE, **{t: w for t, w in added.items() if market_of(t) == "SE"}}.items() if t not in removed}
    us = {t: w for t, w in {**SEED_US, **{t: w for t, w in added.items() if market_of(t) == "US"}}.items() if t not in removed}
    return se, us


WATCHLIST_SE, WATCHLIST_US = _load_watch()
WATCHLIST = {**WATCHLIST_SE, **WATCHLIST_US}


NEWS_FEEDS = {
    "MFN": "https://mfn.se/all/s.rss",
    "Cision": "https://news.cision.com/se/ListItems?format=rss",
    "Di": "https://www.di.se/rss",
    "Yahoo": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=" + ",".join(WATCHLIST_US) + "&region=US&lang=en-US",
}
FI_INSIDER_SEARCH = "https://marknadssok.fi.se/publiceringsklient/sv-SE/Search/Search"
FI_INSIDER_URL = ("https://marknadssok.fi.se/publiceringsklient/sv-SE/Search/Search"
                  "?SearchFunctionType=Insyn&Publiceringsdatum.From={date}&button=export")
CAND_NEWS_TOP, CAND_NEWS_PER, CAND_NEWS_DAYS = 3, 3, 2   # rubriker för de främsta kandidaterna per börs, antal och ålder
CAND_INSIDER_NEWS_PER, CAND_INSIDER_NEWS_DAYS = 5, 14    # insynskandidater: orsaken till köpet är ofta äldre än köpet
PREMARKET_TRIG = 0.03                   # förhandel i USA: så stor rörelse i ett innehavs underliggande blir en stark trigger
USER_AGENT = "Mozilla/5.0 (stockbot paper-trading hobby script)"


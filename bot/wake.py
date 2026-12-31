"""Väcker en extra beslutsrunda (Claude Code i bakgrunden) när tick hittar en stark trigger.
Spärrar: max WAKE_MAX_PER_DAY per dag, samma trigger väcker bara en gång, och ingen väckning nära en schemalagd runda."""
import json
import subprocess
from datetime import datetime, timedelta

from . import config as C, files

STATE = C.DATA / "wakes.json"
LOGS = C.DATA / "wake_logs"

PROMPT = """Detta är en EXTRA beslutsrunda i Yolobot, väckt av starka triggers: {triggers}

Du förvaltar en PAPPERSPORTFÖLJ (låtsaspengar, inga riktiga order läggs någonsin) i /Users/erik/Work/stockbot.
Startkapital 10 000 kr i SEK, mål 1 000 kr vinst per månad och att slå OMXS30 och S&P 500. Hävstång och köpta optioner är tillåtna enligt data/STRATEGY.md. Skriv på svenska.

1. Kör `.venv/bin/python tick.py --force` för färsk data.
2. Kör `.venv/bin/python q.py` (läget på ca 40 rader) och läs data/STRATEGY.md. Gräv vid behov med `q.py ticker TICKER`, `q.py read NYHETS-ID` (brödtext), `q.py events`. Läs inte data/latest.json eller databasen direkt, det fyller kontexten i onödan.
3. Bedöm just de triggers som väckte dig. Verifiera att de gäller rätt bolag. Ingen affär är ett giltigt beslut.
4. Order endast via trade.py (buy, cert, mini, option, sell; se `.venv/bin/python trade.py` utan argument för syntax).
5. Skriv alltid en dagboksrad: `.venv/bin/python trade.py note "EXTRA RUNDA: ..."`.
6. Kör `.venv/bin/python report.py`.
Ändra aldrig bot/config.py eller filerna i data/ direkt. Rör inga filer utanför projektet.
"""

START_SEC = 8        # en riktig runda tar minuter. Avslutas processen direkt har den inte startat (t.ex. ej inloggad)


class WakeFailed(Exception):
    pass


def last_error():
    """Senaste misslyckade väckningen, eller None om den senaste lyckades."""
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    return st.get("last_error")


ALLOWED = ["Bash(.venv/bin/python:*)", "Read", "Edit(data/FEATURE_REQUESTS.md)", "WebFetch"]


def _near_scheduled(now):
    for hhmm in C.SCHEDULED_ROUNDS:
        h, m = map(int, hhmm.split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if abs((now - t).total_seconds()) < C.WAKE_QUIET_MIN * 60:
            return True
    return False


def maybe_wake(strong: list[dict], open_mkts: list[str]):
    if not strong or not open_mkts:
        return None
    now = datetime.now(C.TZ)
    today = now.date().isoformat()
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    day = st.get(today, {"count": 0, "keys": []})
    new = [t for t in strong if f"{t['ticker']}|{t['why'][:40]}" not in day["keys"]]
    if not new or day["count"] >= C.WAKE_MAX_PER_DAY or _near_scheduled(now):
        return None
    desc = "; ".join(f"{t['ticker']}: {t['why']}" for t in new)
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / f"{now:%Y%m%d-%H%M}.log"
    try:
        with open(path, "w", encoding="utf-8") as log:
            proc = subprocess.Popen([C.CLAUDE_BIN, "-p", PROMPT.format(triggers=desc), "--allowedTools", *ALLOWED],
                                    cwd=C.ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as ex:                       # Claude finns inte på maskinen: ticken ska ändå gå klart
        raise WakeFailed(str(ex))
    try:
        proc.wait(timeout=START_SEC)
    except subprocess.TimeoutExpired:
        pass
    if proc.returncode is not None:
        # Rundan kom aldrig igång. Räkna inte av kvoten och glöm inte triggern, men lämna ett spår som q.py visar.
        msg = (path.read_text(encoding="utf-8", errors="replace").strip().splitlines() or [f"avslutades med kod {proc.returncode}"])[0][:200]
        st["last_error"] = {"ts": f"{now:%Y-%m-%d %H:%M}", "msg": msg}
        files.write(STATE, json.dumps(st, ensure_ascii=False, indent=1))
        raise WakeFailed(msg)
    st.pop("last_error", None)
    day["count"] += 1
    day["keys"] += [f"{t['ticker']}|{t['why'][:40]}" for t in new]
    st = {k: v for k, v in st.items() if k >= (now.date() - timedelta(days=7)).isoformat() and k != "last_error"}
    st[today] = day
    files.write(STATE, json.dumps(st, ensure_ascii=False, indent=1))
    return desc


# --- frågeläge: Erik frågar, boten svarar direkt ---------------------------------------------------------

ASK_PROMPT = """Erik har ställt en fråga till dig i Yolobot (fråga {qid}): {question}

Du förvaltar en PAPPERSPORTFÖLJ (låtsaspengar, inga riktiga order läggs någonsin) i /Users/erik/Work/stockbot. Skriv på svenska.
Det här är FRÅGELÄGE, inte en beslutsrunda. Du väljer själv hur mycket du behöver gräva för att svara bra:
- Börja med `.venv/bin/python q.py` (läget på ca 40 rader). Är datan gammal och en börs är öppen: `.venv/bin/python tick.py --force` först.
- Gräv där frågan pekar: `q.py ticker TICKER 10`, `q.py news TICKER 5`, `q.py read NYHETS-ID`, `q.py events`, `q.py journal 10`, `q.py eval`, `q.py calendar`, data/STRATEGY.md. Läs inte data/latest.json eller databasen direkt.
- Svara ALLTID med `.venv/bin/python trade.py answer {qid} "svar"` (max 400 tecken). Svara rakt på frågan med det du faktiskt ser i datan: kurs och rörelse, nyheter, vad du äger och varför, vad som talar för och emot, och vad du själv gör eller avstår från i pappersportföljen. Säg ärligt när du inte vet eller saknar data. Hitta aldrig på siffror.
- Du svarar om din egen låtsasportfölj. Ge aldrig råd om vad Erik eller någon annan ska köpa eller sälja, och inga riktkurser.
- Får frågan dig att se något du vill agera på, och en börs är öppen och data/STRATEGY.md säger ja, får du lägga en order via trade.py (buy, cert, mini, option, sell) och skriva en dagboksrad med `trade.py note "FRÅGA: ..."`. Ingen affär är det normala.
- Avsluta med `.venv/bin/python report.py`.
Ändra aldrig bot/config.py eller filerna i data/ direkt. Rör inga filer utanför projektet.
"""
ASK_WAIT_SEC = 300


def ask_now(qid, question, wait=ASK_WAIT_SEC):
    """Startar Claude i frågeläge för en fråga från `trade.py ask` och väntar på svaret. Räknas inte av kvoten för extra rundor.
    Returnerar "klar", "pågår" (tar längre tid än `wait`, fortsätter i bakgrunden) eller kastar WakeFailed."""
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / f"ask-{datetime.now(C.TZ):%Y%m%d-%H%M%S}.log"
    try:
        with open(path, "w", encoding="utf-8") as log:
            proc = subprocess.Popen([C.CLAUDE_BIN, "-p", ASK_PROMPT.format(qid=qid, question=question), "--allowedTools", *ALLOWED],
                                    cwd=C.ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as ex:
        raise WakeFailed(str(ex))
    try:
        code = proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        return "pågår"
    if code:
        raise WakeFailed((path.read_text(encoding="utf-8", errors="replace").strip().splitlines() or [f"avslutades med kod {code}"])[0][:200])
    return "klar"

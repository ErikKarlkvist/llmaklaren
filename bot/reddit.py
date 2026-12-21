"""Omnämnanden av bevakade USA-bolag på Reddit (r/wallstreetbets, r/stocks m.fl.), en gång i timmen.

Reddits eget API ger inte längre ut nycklar till nya appar (provat 2026-12-19), så siffrorna kommer från
ApeWisdoms öppna API, som räknar omnämnanden per ticker det senaste dygnet och dygnet innan. Ingen nyckel behövs.
Svenska bolag och r/aktier finns inte med, och vi ser inte själva inläggen, bara antalen.

Det är en tredje part utan uttalade gränser, så vi är försiktiga: högst ett varv i timmen, högst MAX_PAGES sidor
(100 aktier per sida, flest omnämnanden först), och vi slutar bläddra när resten av listan har för få omnämnanden
för att spela roll. Svarar tjänsten inte används det som finns sparat (`data/reddit.json`).

En aktie som nämns minst REDDIT_MIN gånger på ett dygn och REDDIT_RATIO gånger dygnet innan blir triggertypen
`uppmärksamhet`, en gång per dag. Det är en signal om uppmärksamhet, inte om riktning."""
import json
from datetime import datetime, timedelta

import requests

from bot import config as C

FILE = C.DATA / "reddit.json"
URL = "https://apewisdom.io/api/v1.0/filter/all-stocks/page/{}"
UA = "paper-trading hobby script"
MAX_PAGES = 5
STALE_HOURS = 3            # äldre siffror än så ger ingen trigger
STOP_BELOW = 3             # sidan slutar med färre omnämnanden än så: resten är brus, bläddra inte vidare


def _page(n):
    r = requests.get(URL.format(n), headers={"User-Agent": UA}, timeout=15)
    r.raise_for_status()
    return r.json()


def fetch():
    """Alla aktier med omnämnanden, flest först: [{"ticker", "mentions", "mentions_24h_ago", "upvotes", "rank"}]."""
    rows = []
    for n in range(1, MAX_PAGES + 1):
        d = _page(n)
        res = d.get("results") or []
        rows += res
        if not res or n >= int(d.get("pages") or 1) or int(res[-1].get("mentions") or 0) < STOP_BELOW:
            break
    return rows


def load():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


def mentions(force=False, now=None):
    """{"ts", "tickers": {ticker: {"n", "prev", "ratio", "upvotes", "rank"}}} för USA-bolagen på listan."""
    now = now or datetime.now(C.TZ)
    block = load()
    fresh = block.get("ts") and now - datetime.fromisoformat(block["ts"]) < timedelta(minutes=55)
    if force or not fresh:
        try:
            rows = fetch()
        except Exception:
            return {"ts": block.get("ts"), "tickers": block.get("tickers", {})}       # tjänsten svarar inte: det sparade
        out = {}
        for r in rows:
            t = str(r.get("ticker") or "").upper()
            if t not in C.WATCHLIST_US:
                continue
            n, prev = int(r.get("mentions") or 0), int(r.get("mentions_24h_ago") or 0)
            out[t] = {"n": n, "prev": prev, "ratio": round(n / max(prev, 1), 1), "upvotes": int(r.get("upvotes") or 0),
                      "rank": int(r.get("rank") or 0)}
        block.update({"ts": now.replace(microsecond=0).isoformat(), "tickers": dict(sorted(out.items(), key=lambda kv: -kv[1]["n"]))})
        FILE.write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")
    return {"ts": block.get("ts"), "tickers": block.get("tickers", {})}


def text(v):
    return f"{v['n']} omnämnanden senaste dygnet mot {v['prev']} dygnet innan ({v['ratio']:g}x), plats {v['rank']}"


def triggers(result, now=None):
    """En trigger per aktie och dag när den nämns ovanligt mycket. Skriver vilka som redan gått i reddit.json."""
    now = now or datetime.now(C.TZ)
    day = now.strftime("%Y-%m-%d")
    ts = (result or {}).get("ts")
    if not ts or now - datetime.fromisoformat(ts) > timedelta(hours=STALE_HOURS):
        return []                                  # tjänsten har inte svarat på länge: gamla siffror är ingen nyhet
    hot = [(t, v) for t, v in result.get("tickers", {}).items() if v["n"] >= C.REDDIT_MIN and v["ratio"] >= C.REDDIT_RATIO]
    if not hot:
        return []
    block = load()
    fired = {t: d for t, d in block.get("fired", {}).items() if d == day}
    out = []
    for t, v in hot:
        if t in fired:
            continue
        fired[t] = day
        out.append({"ticker": t, "why": f"uppmärksamhet: Reddit {text(v)}"})
    block["fired"] = fired
    FILE.write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")
    return out

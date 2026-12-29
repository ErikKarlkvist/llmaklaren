"""Ekonomisk kalender: de tunga beskeden i USA och Sverige de närmaste veckorna (Yahoo), så att jag inte tar
hävstång precis före dem. Hämtas högst två gånger per dag och cachas i data/econ.json. Tider är svensk tid."""
import json
import re
from datetime import datetime, timedelta, timezone

from . import config as C, files

ECON = C.DATA / "econ.json"
DAYS_AHEAD = 21

# (region, mönster på Yahoos namn, svensk etikett, nivå). Nivå 1 flyttar index och varnar vid hävstångsorder.
HEAVY = [
    ("US", r"^FOMC Decision", "Fed räntebesked", 1),
    ("US", r"^CPI MM, SA", "USA KPI", 1),
    ("US", r"^Non-Farm Payrolls", "USA jobbrapport", 1),
    ("SE", r"Riksbank|Repo Rate|Policy Rate", "Riksbankens räntebesked", 1),
    ("US", r"PCE Price.*MM", "USA PCE-inflation", 2),
    ("US", r"^GDP\b", "USA BNP", 2),
    ("US", r"^Retail Sales MM", "USA detaljhandel", 2),
    ("US", r"^PPI Final Demand MM", "USA producentpriser", 2),
    ("US", r"^ISM (Manufacturing|N-Mfg) PMI", "USA ISM", 2),
    ("SE", r"^CPIF YY", "Sverige KPIF", 2),
    ("SE", r"^GDP\b", "Sverige BNP", 2),
]


def classify(region: str, event: str):
    for reg, pat, label, tier in HEAVY:
        if reg == region and re.search(pat, event, re.I):
            return label, tier
    return None


def _num(v):
    try:
        return None if v is None or v != v else round(float(v), 3)
    except (TypeError, ValueError):
        return None


def _fetch(now):
    """Alla händelser från Yahoo, sidvis. Returnerar rader (region, namn, tid i UTC, period, väntat, förra)."""
    import yfinance as yf
    cal = yf.Calendars(start=now.date(), end=now.date() + timedelta(days=DAYS_AHEAD))
    rows, off = [], 0
    while off < 4000:
        df = cal.get_economic_events_calendar(limit=100, offset=off, force=True)
        for name, r in df.iterrows():
            rows.append((r["Region"], str(name), r["Event Time"].to_pydatetime(), r.get("For"), r.get("Expected"), r.get("Last")))
        if len(df) < 100:
            break
        off += 100
    return rows


def events(force=False, now=None):
    """Tunga händelser de närmaste veckorna, sorterade på tid. Misslyckas hämtningen gäller den gamla listan."""
    now = now or datetime.now(C.TZ)
    old = json.loads(ECON.read_text(encoding="utf-8")) if ECON.exists() else {}
    if not force and old.get("fetched") and now - datetime.fromisoformat(old["fetched"]) < timedelta(hours=12):
        return old["events"]
    seen, out = set(), []
    for region, name, when, period, expected, last in _fetch(now):
        hit = classify(region, name)
        if when.tzinfo is None:                     # Yahoo ger UTC utan tidszon; annars tolkas den som maskinens lokala tid
            when = when.replace(tzinfo=timezone.utc)
        ts = when.astimezone(C.TZ).strftime("%Y-%m-%d %H:%M")
        if not hit or (ts, hit[0]) in seen:
            continue
        seen.add((ts, hit[0]))
        out.append({"ts": ts, "region": region, "label": hit[0], "tier": hit[1], "event": name.rstrip("* "),
                    "period": None if period in (None, "N/A") or period != period else str(period),
                    "expected": _num(expected), "last": _num(last)})
    out.sort(key=lambda e: (e["ts"], e["tier"]))
    C.DATA.mkdir(exist_ok=True)
    files.write(ECON, json.dumps({"fetched": now.replace(microsecond=0).isoformat(), "events": out}, ensure_ascii=False, indent=1))
    return out


def cached():
    """Senast hämtade listan utan nätverk (för trade.py och q.py)."""
    try:
        return json.loads(ECON.read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError):
        return []


def upcoming(evs, days=7, now=None, tier=2):
    """Händelser från nu och `days` dagar framåt, med timmar kvar."""
    now = now or datetime.now(C.TZ)
    out = []
    for e in evs:
        when = datetime.strptime(e["ts"], "%Y-%m-%d %H:%M").replace(tzinfo=C.TZ)
        h = (when - now).total_seconds() / 3600
        if -1 <= h <= days * 24 and e["tier"] <= tier:
            out.append({**e, "hours": round(h, 1)})
    return out


DAYS = ["mån", "tis", "ons", "tors", "fre", "lör", "sön"]


def when_text(e, now=None):
    now = now or datetime.now(C.TZ)
    d = datetime.strptime(e["ts"], "%Y-%m-%d %H:%M")
    day = "idag" if d.date() == now.date() else "imorgon" if d.date() == now.date() + timedelta(days=1) else f"{DAYS[d.weekday()]} {d.day}/{d.month}"
    return f"{day} {d:%H:%M}"

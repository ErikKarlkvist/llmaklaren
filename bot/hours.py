"""Handelskalender för Nasdaq Stockholm och NYSE/Nasdaq.
USA 2026–2027 kontrollerat mot NYSE:s officiella kalender (nov 2026). Stockholms halvdagar 2027 kontrollerade mot Cboe:s
kalender. Stockholms 2027-11-05 (allhelgonaafton) är obekräftad. Nasdaq Stockholm har inte publicerat 2027 officiellt ännu."""
from datetime import date, datetime, time

from .config import MARKETS, TZ

CLOSED = {
    "SE": {
        date(2026, 1, 1), date(2026, 1, 6), date(2026, 4, 3), date(2026, 4, 6), date(2026, 5, 1),
        date(2026, 5, 14), date(2026, 6, 19), date(2026, 12, 24), date(2026, 12, 25), date(2026, 12, 31),
        date(2027, 1, 1), date(2027, 1, 6), date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 6),
        date(2027, 6, 25), date(2027, 12, 24), date(2027, 12, 31),
    },
    "US": {
        date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
        date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
        date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31),
        date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24),
    },
}
HALF_DAYS = {
    "SE": {date(2026, 1, 5), date(2026, 4, 2), date(2026, 4, 30), date(2026, 5, 13), date(2026, 10, 30),
           date(2027, 1, 5), date(2027, 3, 25), date(2027, 4, 30), date(2027, 5, 5), date(2027, 11, 5)},
    "US": {date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)},
}


def now() -> datetime:
    return datetime.now(TZ)


def _local(market, t=None):
    return (t or now()).astimezone(MARKETS[market]["tz"])


def is_trading_day(market: str, d: date) -> bool:
    return d.weekday() < 5 and d not in CLOSED[market]


def close_time(market: str, d: date):
    m = MARKETS[market]
    return m["half_close"] if d in HALF_DAYS[market] else m["close"]


def is_open(market: str, t: datetime | None = None) -> bool:
    lt = _local(market, t)
    m = MARKETS[market]
    return is_trading_day(market, lt.date()) and m["open"] <= lt.time() <= close_time(market, lt.date())


def premarket(t: datetime | None = None) -> bool:
    """Förhandel i USA pågår: handelsdag, mellan 04:00 lokal tid och öppningen."""
    lt = _local("US", t)
    return is_trading_day("US", lt.date()) and time(4, 0) <= lt.time() < MARKETS["US"]["open"]


def session_fraction(market: str, t: datetime | None = None) -> float:
    """Hur stor del av dagens handel som har gått (0–1). Används för att jämföra volym hittills med en hel normaldag."""
    lt = _local(market, t)
    if not is_trading_day(market, lt.date()):
        return 1.0
    m = MARKETS[market]
    o = datetime.combine(lt.date(), m["open"], m["tz"])
    c = datetime.combine(lt.date(), close_time(market, lt.date()), m["tz"])
    return min(1.0, max(0.0, (lt - o) / (c - o)))


def any_open(t=None) -> bool:
    return any(is_open(m, t) for m in MARKETS)


def status(market: str, t: datetime | None = None) -> str:
    lt = _local(market, t)
    if not is_trading_day(market, lt.date()):
        return "stängd (helg/helgdag)"
    if lt.time() < MARKETS[market]["open"]:
        return "före öppning"
    if lt.time() > close_time(market, lt.date()):
        return "efter stängning"
    return "öppen"


def round_mode(t: datetime | None = None) -> str:
    """Vad en schemalagd runda ska göra just nu: "öppen" (minst en börs är öppen: vanlig runda), "morgon" (ingen är
    öppen än, men Stockholm öppnar senare idag: läs och förbered, det finns inga kurser för dagen) eller "stängt"."""
    if any_open(t):
        return "öppen"
    return "morgon" if status("SE", t) == "före öppning" else "stängt"


def hours_today(market: str, t=None) -> str:
    """Dagens öppettider uttryckt i svensk tid."""
    lt = _local(market, t)
    if not is_trading_day(market, lt.date()):
        return "stängt idag"
    m = MARKETS[market]
    o = datetime.combine(lt.date(), m["open"], m["tz"]).astimezone(TZ)
    c = datetime.combine(lt.date(), close_time(market, lt.date()), m["tz"]).astimezone(TZ)
    return f"{o:%H:%M}–{c:%H:%M}"


def next_round(t: datetime | None = None, rounds: list[str] | None = None) -> datetime:
    """Nästa schemalagda beslutsrunda (SCHEDULED_ROUNDS, eller `rounds` för en annan bots schema) då minst en börs
    är öppen. Rundor då allt är stängt avslutas direkt och räknas inte."""
    from datetime import timedelta
    from .config import SCHEDULED_ROUNDS
    t = (t or now()).astimezone(TZ)
    for day in range(14):
        d = (t + timedelta(days=day)).date()
        for hhmm in rounds or SCHEDULED_ROUNDS:
            h, m = map(int, hhmm.split(":"))
            r = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
            if r > t and any_open(r):
                return r
    return t + timedelta(days=1)


def next_publish(t: datetime | None = None, rounds: list[str] | None = None) -> datetime:
    """När panelen tidigast kan visa nya repliker från en bot med schemat `rounds`. Bara Termys rundor
    (SCHEDULED_ROUNDS) publicerar panelen, så det är Termys första runda efter botens egen nästa runda."""
    from datetime import timedelta
    own = next_round(t, rounds)
    return next_round(own - timedelta(seconds=1)) if rounds else own

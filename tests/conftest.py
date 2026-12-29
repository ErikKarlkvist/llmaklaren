"""Gemensamt för testerna. All data hamnar i en tillfällig mapp, och nätverket är avstängt:
testerna får aldrig röra den riktiga portföljen eller hämta något från Yahoo, FI eller RSS."""
import json
import os
import shutil
import socket
import tempfile
from pathlib import Path

import pandas as pd
import pytest
from datetime import datetime, timedelta

_TMP = Path(tempfile.mkdtemp(prefix="yolobot-test-"))
os.environ["YOLOBOT_DATA"] = str(_TMP / "data")
os.environ["YOLOBOT_DASHBOARD"] = str(_TMP / "dashboard")
# Testerna får aldrig hitta den riktiga anslutningen till Supabase (miljövariabel eller ~/.config/stockbot/db_url)
os.environ.pop("STOCKBOT_DB_URL", None)
os.environ.pop("STOCKBOT_API_URL", None)
os.environ.pop("STOCKBOT_API_KEY", None)
os.environ["STOCKBOT_DB_FILE"] = str(_TMP / "ingen-db-url")

from bot import config as C  # noqa: E402  (måste importeras efter miljövariablerna)

assert C.DATA == _TMP / "data", "testerna skulle annars skriva i den riktiga data/"


@pytest.fixture(autouse=True)
def clean_data():
    shutil.rmtree(C.DATA, ignore_errors=True)
    shutil.rmtree(C.DASHBOARD, ignore_errors=True)
    C.DATA.mkdir(parents=True)
    yield


REAL_CONNECT = socket.socket.connect
REAL_CREATE_CONNECTION = socket.create_connection


def allow_local_network(monkeypatch):
    """Släpper på nätverket igen (för panelens webbserver och webbläsare). Mockade datakällor ligger kvar."""
    monkeypatch.setattr(socket.socket, "connect", REAL_CONNECT)
    monkeypatch.setattr(socket, "create_connection", REAL_CREATE_CONNECTION)


@pytest.fixture(autouse=True)
def stops_voluntary(monkeypatch):
    """Testerna kör alltid det som gäller efter brytdatumet: Termy har inget automatiskt stopp eller vinstskydd.
    Övergången för äldre poster har ett eget test."""
    from bot import bots as B
    monkeypatch.setitem(B.BOTS["main"]["rules"], "legacy_before", "2000-01-01")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*a, **k):
        raise RuntimeError("Nätverk är avstängt i testerna. Mocka anropet.")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)


@pytest.fixture
def open_markets(monkeypatch):
    """Båda börserna öppna, oavsett när testet körs."""
    from bot import hours
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: True)


@pytest.fixture
def closed_markets(monkeypatch):
    from bot import hours
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: False)


def write_latest(prices: dict, usd=10.0, omx=2500.0, spx=6000.0):
    """En minimal latest.json som trade.py läser kurser ur."""
    d = {"ts": "2026-11-30 10:00", "fx": {"USD": usd},
         "markets": {"SE": {"status": "öppen", "bench": omx}, "US": {"status": "öppen", "bench": spx}},
         "signals": [{"ticker": t, "market": C.market_of(t), "last": px, "chg": 0.0, "rel": 0.0, "vol_ratio": 1.0}
                     for t, px in prices.items()],
         "triggers": [], "news": [], "insider": [], "macro": {}, "earnings": []}
    (C.DATA / "latest.json").write_text(json.dumps(d), encoding="utf-8")
    return d


@pytest.fixture
def latest():
    return write_latest


def bars(last: float, days=3, start=100.0, age_days=0):
    """15-minutersstaplar 10:00–16:45 svensk tid för några dagar, som slutar på `last`.
    Sista dagen är idag, eller `age_days` dagar sedan (Yahoo före dagens första stapel)."""
    idx = []
    end = datetime.now(C.TZ).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=age_days)
    for d in range(days - 1, -1, -1):
        day = end - timedelta(days=d)
        idx += [day.replace(hour=10) + timedelta(minutes=15 * i) for i in range(28)]
    n = len(idx)
    close = [start + (last - start) * i / (n - 1) for i in range(n)]
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": [1000] * n},
                        index=pd.DatetimeIndex(idx))


@pytest.fixture
def offline(monkeypatch, open_markets):
    """Alla datakällor ersatta. `px` styr sista kursen per ticker. `px["_age_days"] = 1` ger gårdagens staplar."""
    px = {}

    def fetch_bars(tickers, *a, **k):
        out, age = {}, px.get("_age_days", 0)
        for t in tickers:
            if t == "SEK=X":
                out[t] = bars(10.0, start=10.0, age_days=age)
            elif t in ("^OMX", "^GSPC"):
                out[t] = bars(2500.0, start=2500.0, age_days=age)
            else:
                out[t] = bars(px.get(t, 100.0), start=px.get(t, 100.0) if t not in px else 100.0, age_days=age)
        return out

    import tick
    from bot import data as D, discover, edge as E, extras as X, macrocal as MC, nav as NAV, optflow as OF, reddit as RD, sec as SEC
    monkeypatch.setattr(D, "fetch_bars", fetch_bars)
    # staplarna slutar 16:45: klockan står på 17:00 oavsett när testet körs. `px["_clock"]` = (timme, minut) flyttar den
    monkeypatch.setattr(D, "clock", lambda: datetime.now(C.TZ).replace(
        hour=px.get("_clock", (17, 0))[0], minute=px.get("_clock", (17, 0))[1], second=0, microsecond=0))
    monkeypatch.setattr(D, "fetch_news", lambda: [])
    monkeypatch.setattr(D, "fetch_ticker_news", lambda *a, **k: [])
    monkeypatch.setattr(D, "fetch_premarket", lambda *a, **k: {})
    monkeypatch.setattr(D, "fetch_company_releases", lambda *a, **k: [])
    monkeypatch.setattr(tick, "load_insider", lambda: [])
    monkeypatch.setattr(X, "upcoming_earnings", lambda days=4: [])
    monkeypatch.setattr(X, "shorts", lambda force=False: {})
    monkeypatch.setattr(X, "_eps_frame", lambda ticker: None)
    monkeypatch.setattr(E, "macro", lambda *a, **k: {})
    monkeypatch.setattr(E, "analyst", lambda *a, **k: [])
    monkeypatch.setattr(E, "attention", lambda *a, **k: {})
    monkeypatch.setattr(discover, "run", lambda *a, **k: {})
    monkeypatch.setattr(MC, "_fetch", lambda now: [])
    monkeypatch.setattr(OF, "_chains", lambda ticker, today: [])
    monkeypatch.setattr(SEC, "agent", lambda: None)          # ingen kontaktuppgift till SEC i testerna
    monkeypatch.setattr(RD, "_page", lambda n: {"pages": 1, "results": []})
    monkeypatch.setattr(NAV, "_items", lambda slug, limit: [])
    monkeypatch.setattr(NAV, "_closes", lambda tickers: {})
    from bot import rulebots as RB                # Momos dagskurser: px["_closes"] = {ticker: [kurser]}
    monkeypatch.setattr(RB, "daily_closes", lambda tickers: {t: c for t, c in px.get("_closes", {}).items() if t in tickers})
    from bot import decil as DC                   # forskningsmomentum: px["_screen"] = [rader], px["_history"] = {ticker: {"c": [...], "v": [...]}}
    monkeypatch.setattr(DC, "screen", lambda: list(px.get("_screen", [])))
    monkeypatch.setattr(DC, "history", lambda tickers, today=None: {t: h for t, h in px.get("_history", {}).items() if t in tickers})
    monkeypatch.setattr(DC, "series", lambda tickers, start: {t: c for t, c in px.get("_series", {}).items() if t in tickers})
    # learn.py startas annars i bakgrunden vid dagens första tick
    (C.DATA / "learn.json").write_text("{}", encoding="utf-8")
    return px

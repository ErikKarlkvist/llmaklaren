"""Rapporter i siffror: utfall mot konsensus (vinst per aktie) från Yahoo, som trigger och i q.py ticker."""
import json
from datetime import datetime, timedelta

import pandas as pd

import q
import tick
from bot import config as C, extras as X, store


def frame(rows):
    """Som yfinance: index är rapporttiden i New York-tid, nyaste först."""
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="America/New_York") for d, *_ in rows], name="Earnings Date")
    return pd.DataFrame({"EPS Estimate": [r[1] for r in rows], "Reported EPS": [r[2] for r in rows],
                         "Surprise(%)": [r[3] for r in rows]}, index=idx)


NAN = float("nan")
NOW = datetime(2026, 12, 17, 23, 0, tzinfo=C.TZ)


def test_yahoos_tabell_blir_rader():
    rows = X.eps_rows(frame([("2027-03-24 16:00", 43.59, NAN, NAN), ("2026-12-17 16:00", 38.44, 39.93, 3.87),
                             ("2026-09-09 01:00", 1.40, 1.54, NAN), ("2026-06-09 01:00", NAN, -0.4, NAN)]), "US")
    assert rows[0] == {"date": "2027-03-24", "est": 43.59, "actual": None, "surprise": None, "after": True}
    assert rows[1] == {"date": "2026-12-17", "est": 38.44, "actual": 39.93, "surprise": 3.87, "after": True}
    assert rows[2]["surprise"] == 10.0                           # Yahoo utelämnade den: räknas ut
    assert rows[3]["surprise"] is None and rows[3]["est"] is None
    # svensk rapport 07:00 svensk tid står som 01:00 i New York: samma dag i Stockholm
    assert X.eps_rows(frame([("2026-12-08 01:00", 0.81, 0.93, 15.42)]), "SE")[0]["date"] == "2026-12-08"
    assert X.eps_text(rows[1]) == "EPS 39,93 mot väntat 38,44 (+3,9 %)"
    assert X.eps_text(rows[3]) == "EPS -0,40 (ingen konsensus hos Yahoo)" and X.eps_text(rows[0]) == ""


def test_nytt_utfall_blir_trigger_en_dag(monkeypatch):
    monkeypatch.setattr(C, "WATCHLIST", {"MU": ["micron"], "NVDA": ["nvidia"]})
    before = {"MU": frame([("2026-12-17 16:00", 38.44, NAN, NAN), ("2026-09-30 16:00", 31.82, 33.42, 5.03)]),
              "NVDA": frame([("2026-11-19 16:00", 1.0, 1.1, 10.0)])}
    calls = []
    monkeypatch.setattr(X, "_eps_frame", lambda t: calls.append(t) or before[t])
    res = X.eps_results(NOW - timedelta(hours=3))
    assert res["MU"]["last"]["date"] == "2026-09-30" and res["MU"]["next"]["date"] == "2026-12-17"
    assert X.eps_triggers(res, now=NOW) == []                    # första hämtningen: inget är nytt
    # en timme senare: bara bolaget som väntar på sitt utfall hämtas om
    calls.clear()
    X.eps_results(NOW - timedelta(hours=1, minutes=30))
    assert calls == ["MU"]
    before["MU"] = frame([("2027-03-24 16:00", 43.59, NAN, NAN), ("2026-12-17 16:00", 38.44, 39.93, 3.87),
                          ("2026-09-30 16:00", 31.82, 33.42, 5.03)])
    res = X.eps_results(NOW)
    assert res["MU"]["new"] == "2026-12-17" and res["MU"]["hist"][0]["surprise"] == 5.03
    assert X.eps_triggers(res, now=NOW) == [{"ticker": "MU", "why": "rapportutfall 2026-12-17: EPS 39,93 mot väntat 38,44 (+3,9 %)"}]
    [held] = X.eps_triggers(res, held={"MU"}, now=NOW)
    assert held["strong"] and held["held"] and held["why"].endswith(", och vi har en position")
    assert X.eps_triggers(res, now=NOW + timedelta(days=1)) == []            # nästa dag: redan sedd
    calls.clear()
    X.eps_results(NOW + timedelta(minutes=30))                   # inget väntas längre: en gång per dygn
    assert calls == []


def test_ett_fel_hos_yahoo_stoppar_inget(monkeypatch):
    monkeypatch.setattr(C, "WATCHLIST", {"MU": ["micron"]})
    calls = []
    monkeypatch.setattr(X, "_eps_frame", lambda t: calls.append(t) or 1 / 0)
    assert X.eps_results(NOW)["MU"]["last"] is None and X.eps_triggers(X.eps_results(NOW), now=NOW) == []
    X.eps_results(NOW + timedelta(hours=2))
    assert calls == ["MU"]                                       # ett bolag som felar hämtas om först efter ett dygn
    X.eps_results(NOW + timedelta(hours=25))
    assert calls == ["MU", "MU"]


def test_utfallet_i_tick_och_q_ticker(offline, monkeypatch, capsys):
    today = datetime.now(C.TZ)
    day = today.strftime("%Y-%m-%d")
    X.EPS.write_text(json.dumps({"NVDA": {"last": {"date": "2026-08-20", "est": 1.0, "actual": 1.1, "surprise": 10.0}, "hist": [],
                                          "next": {"date": day, "est": 1.2, "actual": None, "surprise": None},
                                          "fetched": (today - timedelta(hours=2)).isoformat(timespec="seconds"), "new": None}}),
                         encoding="utf-8")
    monkeypatch.setattr(X, "_eps_frame", lambda t: frame([(day + " 16:00", 1.2, 1.5, 25.0), ("2026-08-20 16:00", 1.0, 1.1, 10.0)])
                        if t == "NVDA" else None)
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    assert [t["why"] for t in trig if t["ticker"] == "NVDA"] == [f"rapportutfall {day}: EPS 1,50 mot väntat 1,20 (+25,0 %)"]
    with store.connect() as con:
        assert [r[0] for r in con.execute("SELECT type FROM events WHERE ticker='NVDA'")] == ["rapportutfall"]
    capsys.readouterr()
    q.ticker("NVDA")
    assert f"rapportutfall {day}: EPS 1,50 mot väntat 1,20 (+25,0 %) · före det +10,0 %" in capsys.readouterr().out

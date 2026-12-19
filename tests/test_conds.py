"""Villkorade köp som ticken sköter (bot/conds.py), och utgångar som sätts på ett köp som inte fyllts än."""
import json
import sys
from datetime import datetime, timedelta

import pytest

import tick
import trade
from bot import bots as B, conds as CO, config as C, data as D, exits as EX, instruments as I, ledger as L


def run(monkeypatch, *argv):
    """Kör trade.py som från kommandoraden."""
    import runpy
    monkeypatch.setattr(sys, "argv", ["trade.py", *argv])
    runpy.run_path(str(C.ROOT / "trade.py"), run_name="__main__")


@pytest.fixture
def stats(monkeypatch):
    """Styr underliggandes läge idag (mot VWAP och gårdagens stängning) utan att bygga staplar för det."""
    st = {}
    monkeypatch.setattr(D, "day_stats", lambda df: st.get("now"))
    return st


def waiting():
    return [o for o in L.orders() if o["status"] == "väntar"]


def test_flaggorna_lases_och_fel_avvisas():
    rest, c = CO.take(["cert", "bull", "JBL", "2", "700", "[rapport] x", "--VWAP", "--efter", "20.30", "--över", "250,5", "--dagar", "2"])
    assert rest == ["cert", "bull", "JBL", "2", "700", "[rapport] x"]
    assert c == {"vwap": True, "after": "20:30", "over": 250.5, "days": 2}
    assert CO.take(["buy", "BOL.ST", "5", "[styrka] x"]) == (["buy", "BOL.ST", "5", "[styrka] x"], None)
    for bad in (["--efter", "kväll"], ["--över", "-3"], ["--dagar", "9", "--vwap"], ["--dagar", "2"], ["--efter"]):
        with pytest.raises(ValueError):
            CO.take(["buy", "BOL.ST", "5", "x"] + bad)


def test_sista_dag_raknas_i_handelsdagar():
    fri = datetime(2026, 12, 18, 19, 0, tzinfo=C.TZ)
    assert CO.expiry("US", 1, fri) == "2026-12-21"            # över helgen
    assert CO.expiry("US", 0, fri) == "2026-12-18"
    assert CO.expiry("SE", 2, datetime(2026, 12, 23, 10, 0, tzinfo=C.TZ)) == "2026-12-29"     # julafton och juldagen stängt, sedan helg


def test_villkor_per_hall():
    now = datetime(2026, 12, 21, 16, 0, tzinfo=C.TZ)
    up = {"last": 105.0, "chg": 0.03, "vs_vwap": 0.01}
    down = {"last": 95.0, "chg": -0.03, "vs_vwap": -0.01}
    bull = {"und": "JBL", "dir": 1, "vwap": True, "holds": True, "expires": "2026-12-21"}
    assert CO.met(bull, up, now) and not CO.met(bull, down, now) and not CO.met(bull, None, now)
    assert CO.met({**bull, "dir": -1}, down, now) and not CO.met({**bull, "dir": -1}, up, now)
    assert not CO.met({**bull, "after": "16:15"}, up, now) and CO.met({**bull, "after": "16:00"}, up, now)
    assert not CO.met({**bull, "over": 106}, up, now) and CO.met({**bull, "over": 105}, up, now)
    assert "om JBL över VWAP och över gårdagens stängning" in CO.describe(bull)
    assert "om JBL under VWAP" in CO.describe({**bull, "dir": -1})


def test_kop_vantar_tills_kursen_ar_over_vwap(offline, latest, stats, monkeypatch):
    latest({"BOL.ST": 480.0})
    offline["BOL.ST"] = 480.0
    run(monkeypatch, "buy", "BOL.ST", "2", "[styrka] test", "--vwap", "--håller")
    [o] = waiting()
    assert CO.load()[o["id"]]["und"] == "BOL.ST"
    stats["now"] = {"last": 480.0, "chg": 0.02, "vs_vwap": -0.004}       # under VWAP: väntar
    tick.main(force=True)
    assert [w["note"] for w in waiting()] == ["väntar på villkor"] and not L.state()[1]
    stats["now"] = {"last": 480.0, "chg": 0.02, "vs_vwap": 0.003}
    tick.main(force=True)
    assert L.state()[1]["BOL.ST"]["qty"] == 2 and not waiting()
    tick.main(force=True)
    assert CO.load() == {}                                                # städat när ordern är fylld


def test_villkoret_provas_inte_pa_gammal_kurs(offline, latest, stats, monkeypatch):
    latest({"BOL.ST": 480.0})
    offline.update({"BOL.ST": 480.0, "_age_days": 1})                     # Yahoo har bara gårdagens staplar
    run(monkeypatch, "buy", "BOL.ST", "2", "[styrka] test", "--håller")
    stats["now"] = {"last": 480.0, "chg": 0.02, "vs_vwap": 0.01}
    tick.main(force=True)
    assert waiting() and not L.state()[1]


def test_ordern_makuleras_nar_tiden_gatt_ut(offline, latest, stats, monkeypatch):
    latest({"BOL.ST": 480.0})
    offline["BOL.ST"] = 480.0
    run(monkeypatch, "buy", "BOL.ST", "2", "[styrka] test", "--vwap", "--dagar", "0")
    stats["now"] = {"last": 480.0, "chg": 0.0, "vs_vwap": -0.01}
    tick.main(force=True)
    [o] = waiting()
    conds = CO.load()
    conds[o["id"]]["expires"] = (datetime.now(C.TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
    CO.save(conds)
    stats["now"] = {"last": 480.0, "chg": 0.0, "vs_vwap": 0.01}           # för sent: villkoret räknas inte längre
    tick.main(force=True)
    [o] = L.orders()
    assert (o["status"], o["note"]) == ("makulerad", "villkoret slog inte in i tid") and not L.state()[1] and CO.load() == {}


def test_bear_cert_kraver_kurs_under_vwap(offline, latest, stats, monkeypatch):
    latest({"BOL.ST": 480.0})
    offline["BOL.ST"] = 480.0
    run(monkeypatch, "cert", "bear", "BOL", "2", "700", "[nyhet] test", "--vwap", "--efter", "00:00")
    [o] = waiting()
    c = CO.load()[o["id"]]
    assert (c["und"], c["dir"], c["ticker"]) == ("BOL.ST", -1, o["ticker"])
    stats["now"] = {"last": 480.0, "chg": -0.02, "vs_vwap": 0.002}
    tick.main(force=True)
    assert waiting()
    stats["now"] = {"last": 480.0, "chg": -0.02, "vs_vwap": -0.002}
    tick.main(force=True)
    assert o["ticker"] in L.state()[1]


def test_villkor_avvisas_innan_ordern_laggs(latest, monkeypatch):
    latest({"BOL.ST": 480.0})
    for argv, msg in ((["mini", "long", "^OMX", "5", "700", "[makro] x", "--vwap"], "index har ingen volym"),
                      (["option", "call", "BOL", "500", "2027-01", "1", "[nyhet] x", "--vwap"], "bara att sätta på buy, cert och mini"),
                      (["buy", "BOL.ST", "2", "[styrka] x", "--efter", "sent"], "förstår inte --efter")):
        with pytest.raises(SystemExit, match=msg):
            run(monkeypatch, *argv)
    assert not L.orders()


def test_varje_bot_har_sina_egna_villkor(offline, latest, stats, monkeypatch):
    latest({"BOL.ST": 480.0})
    offline["BOL.ST"] = 480.0
    with B.use("fri"):
        trade.cond_attach(trade.buy("BOL.ST", 2, "[styrka] test"), "BOL.ST", 1, {"vwap": True})
        assert len(CO.load()) == 1
    assert CO.load() == {}                                                # Termys fil är orörd
    stats["now"] = {"last": 480.0, "chg": 0.0, "vs_vwap": 0.01}
    tick.main(force=True)
    with B.use("fri"):
        assert L.state()[1]["BOL.ST"]["qty"] == 2
    assert not L.state()[1]


def test_utgang_pa_kop_som_inte_fyllts_an(offline, latest, monkeypatch):
    """Fritz: ett derivat som fylls måndag 15:30 stod utan utgång till nästa runda."""
    latest({"BOL.ST": 480.0})
    offline["BOL.ST"] = 480.0
    run(monkeypatch, "cert", "bull", "BOL", "2", "700", "[rapport] test")
    [o] = waiting()
    run(monkeypatch, "exit", "BOL", "--mål", "20", "--under", "460")      # underliggande duger som namn
    assert EX.load()[o["ticker"]] == {"target": 0.2, "under": 460.0}
    tick.main(force=True)                                                 # köpet fylls: planen följer med
    assert o["ticker"] in L.state()[1]
    plan = EX.load()[o["ticker"]]
    assert (plan["target"], plan["under"]) == (0.2, 460.0)
    offline["BOL.ST"] = 455.0                                             # underliggande bryter nivån: ticken säljer
    tick.main(force=True)
    assert [x["reason"][:7] for x in L.orders() if x["side"] == "SÄLJ"] == ["Villkor"]

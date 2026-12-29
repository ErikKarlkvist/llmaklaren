"""Skydd mot fel som hittades i genomgången 2026-11-30: gamla kurser vid öppning, växlingar i insynsregistret,
derivat i panelen, dubbla tickar och väckningar som aldrig startar."""
import fcntl
import json
import stat
from datetime import datetime

import pandas as pd
import pytest

import q
import report
import tick
from bot import config as C, data as D, instruments as I, ledger as L, lock, wake


def test_gardagens_kurs_fyller_inte_order(offline):
    """09:00 har Yahoo bara gårdagens stängning. Ordern ska vänta på dagens första kurs."""
    offline["BOL.ST"] = 480.0
    offline["_age_days"] = 1
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    assert L.state()[1] == {}
    assert [o["status"] for o in L.orders()] == ["väntar"]
    offline["_age_days"] = 0
    tick.main(force=True)
    assert L.state()[1]["BOL.ST"]["qty"] == 5


def test_gardagens_kurs_loser_inte_ut_stopp_eller_trigger(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    offline["BOL.ST"] = 400.0                                  # långt under stoppen, men gammal kurs
    offline["_age_days"] = 1
    tick.main(force=True)
    assert not [o for o in L.orders() if o["side"] == "SÄLJ"]
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert latest["triggers"] == []


def test_frusna_kurser_fyller_inte_order_och_ger_varning(offline, capsys):
    """23 december 2026 stannade Yahoos Stockholmskurser kl. 13 fast börsen var öppen. Staplarna här slutar 16:45."""
    offline["BOL.ST"] = 480.0
    offline["_clock"] = (18, 0)                                # 75 minuter sedan senaste stapeln
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    assert [o["status"] for o in L.orders()] == ["väntar"]
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert latest["markets"]["SE"]["frozen"] == "16:45" and latest["triggers"] == []
    capsys.readouterr()
    q.brief()
    assert "kurserna i Stockholm står stilla sedan ca 16:45" in capsys.readouterr().out
    offline["_clock"] = (17, 0)                                # kurserna rör sig igen
    tick.main(force=True)
    assert L.state()[1]["BOL.ST"]["qty"] == 5
    capsys.readouterr()
    q.brief()
    assert "står stilla" not in capsys.readouterr().out


def test_frusna_kurser_loser_inte_ut_stopp(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    offline["BOL.ST"] = 400.0
    offline["_clock"] = (18, 0)
    tick.main(force=True)
    assert not [o for o in L.orders() if o["side"] == "SÄLJ"]


def test_en_enskild_aktie_utan_avslut_ar_inte_en_frusen_bors():
    now = datetime(2026, 12, 30, 14, 30, tzinfo=C.TZ)

    def df(hh, mm):
        return pd.DataFrame({"Close": [1.0]}, index=pd.DatetimeIndex([now.replace(hour=hh, minute=mm)]))
    b = {"A.ST": df(14, 0), "B.ST": df(14, 0), "C.ST": df(11, 0), "AAPL": df(9, 0)}
    assert D.frozen(b, set(b), ["SE"], now) == (set(), {})                       # New York är stängt och bedöms inte
    b["B.ST"] = df(12, 45)
    assert D.frozen(b, set(b), ["SE"], now) == ({"B.ST", "C.ST"}, {"SE": "12:45"})   # A.ST rör sig och får handlas
    b = {"A.ST": df(14, 0), "^OMX": df(12, 45)}
    assert D.frozen(b, set(b), ["SE"], now) == ({"^OMX"}, {})                    # index bedöms för sig


def _row(typ, volume, price, person="A Person", ticker="INVE-B.ST"):
    return {"ticker": ticker, "person": person, "role": "Styrelseledamot", "type": typ, "currency": "SEK",
            "volume": volume, "price": price, "value": round(volume * price), "status": "Aktuell",
            "published": "2026-11-30 09:30:10", "issuer": "Testbolaget AB"}


def test_insyn_kop_och_salj_samma_dag_ar_inget_kop():
    rows = [_row("Förvärv", 100_000, 412.23), _row("Avyttring", 100_000, 419.97)]
    assert D.insider_net_buys(rows) == []


def test_insyn_nettokop_raknas_per_person():
    rows = [_row("Förvärv", 10_000, 400.0), _row("Avyttring", 4_000, 400.0), _row("Förvärv", 1_000, 400.0, person="B")]
    net = {r["person"]: r["value"] for r in D.insider_net_buys(rows)}
    assert net == {"A Person": 2_400_000, "B": 400_000}


def test_insynstrigger_bygger_pa_netto(offline, monkeypatch):
    rows = [_row("Förvärv", 100_000, 412.23), _row("Avyttring", 100_000, 419.97),
            _row("Förvärv", 10_000, 300.0, ticker="HM-B.ST")]
    offline.update({"INVE-B.ST": 415.0, "HM-B.ST": 300.0})    # insynspriset måste ligga nära aktiens kurs
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    assert [(t["ticker"], t["strong"]) for t in trig if t["why"].startswith("insynsköp")] == [("HM-B.ST", True)]


def test_panelen_varderar_mini_future_till_aktuell_kurs(offline):
    offline["BOL.ST"] = 100.0
    iid = I.make_mini("long", "BOL.ST", 5)
    L.add_order(iid, "KÖP", 0, "test", amount=1000)
    tick.main(force=True)                                       # köps för ca 20 kr per enhet (100 / 5)
    qty = L.state()[1][iid]["qty"]
    offline["BOL.ST"] = 110.0                                   # underliggande +10 % ger ca +50 %
    tick.main(force=True)
    report.main()
    [p] = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))["positions"]
    assert p["last"] == pytest.approx(30.0, abs=0.1)
    assert p["value"] == pytest.approx(qty * 30.0, rel=0.01)
    assert p["pnl_pct"] > 0.4


def test_laset_slapper_bara_in_en_at_gangen():
    with lock.held():
        with open(C.DATA / ".lock", "w") as other:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(C.DATA / ".lock", "w") as other:                 # och det släpps efteråt
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)


STRONG = [{"ticker": "BOL.ST", "why": "nyhet (MFN): test", "strong": True}]


def _fake_claude(tmp_path, monkeypatch, body):
    exe = tmp_path / "claude"
    exe.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(C, "CLAUDE_BIN", str(exe))
    monkeypatch.setattr(wake, "_near_scheduled", lambda now: False)
    monkeypatch.setattr(wake, "START_SEC", 1)


def test_vackning_som_inte_startar_raknas_inte(tmp_path, monkeypatch):
    _fake_claude(tmp_path, monkeypatch, "echo 'Not logged in'; exit 1")
    with pytest.raises(wake.WakeFailed, match="Not logged in"):
        wake.maybe_wake(STRONG, ["SE"])
    st = json.loads(wake.STATE.read_text(encoding="utf-8"))
    assert all(v.get("count", 0) == 0 for k, v in st.items() if k != "last_error")
    assert wake.last_error()["msg"] == "Not logged in"


def test_vackning_som_startar_raknas_och_nollar_felet(tmp_path, monkeypatch):
    _fake_claude(tmp_path, monkeypatch, "echo 'Not logged in'; exit 1")
    with pytest.raises(wake.WakeFailed):
        wake.maybe_wake(STRONG, ["SE"])
    _fake_claude(tmp_path, monkeypatch, "sleep 3")
    assert wake.maybe_wake(STRONG, ["SE"])
    assert wake.last_error() is None
    assert wake.maybe_wake(STRONG, ["SE"]) is None              # samma trigger väcker inte två gånger

"""Rättelser från kodsvepet 2026-12-10: riskreglerna med väntande order, avräkning av optioner, helgdagar i
utvärderingen, växelkurs som saknas, och insynsdata som inte ska loggas om, räknas makulerad eller ge kluster varje dag."""
import json
from datetime import date, timedelta

import pytest

import tick
import trade
from bot import config as C, data as D, hours, instruments as I, ledger as L, review, store


def nej(fn, *a, match):
    with pytest.raises(SystemExit, match=match):
        fn(*a)


# --- riskregler ------------------------------------------------------------------------------------------

def test_kassan_raknar_vantande_kop(latest):
    latest({"BOL.ST": 480.0})
    trade.buy("BOL.ST", 20, "[styrka] test")                  # 9 600 kr
    nej(trade.buy, "BOL.ST", 1, "[styrka] test", match="väntande köp")   # 9 600 + 480 > 10 000, fast inget är fyllt än


def test_derivattaket_raknar_vantande_order_i_samma_instrument(latest):
    latest({"BOL.ST": 480.0})
    iid = I.make_cert("bull", "BOL.ST", 2)
    L.add_order(iid, "KÖP", 0, "test", amount=1000)
    cash, pos = L.state()
    trade.NOTES.clear()
    trade.deriv_checks(iid, 1000, 1000.0, *trade.latest(), cash, pos)
    assert "2000 kr är 20% av portföljen" in trade.NOTES[0]              # 1 000 väntar redan i samma instrument


def test_vantande_option_kostar_premien_i_kronor_utan_vaxling(latest):
    latest({"BOL.ST": 480.0}, usd=10.0)
    iid = I.make_option("call", "BOL.ST", 480, "2027-01")
    o = {"ticker": iid, "qty": "2", "amount": ""}
    assert trade.order_cost(o, {iid: 500.0}, {"USD": 10.0}) == 1000.0    # var 9 500 (växlad som en USA-aktie)


def test_avvisad_derivatorder_lamnar_inget_instrument_kvar(latest):
    latest({"BOL.ST": 480.0})
    nej(trade.cert, "bull", "BOL.ST", 2, 20000, "[nyhet] test", match="räcker inte")    # mer än kassan
    assert not [v for v in I.load().values() if v["kind"] == "cert"]


# --- optioner vid förfall ----------------------------------------------------------------------------------

def test_forfallen_option_avraknas_fast_borsen_stangt(monkeypatch):
    iid = I.make_option("call", "BOL.ST", 400, "2026-11")       # förföll 2026-11-20
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: True)
    L.add_order(iid, "KÖP", 1, "test")
    assert L.fill_pending({iid: 100.0, "BOL.ST": 480.0}, {})
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: False)
    L.add_order(iid, "KÖP", 1, "test")
    L.add_order(iid, "SÄLJ", 1, "Förfall")
    filled = L.fill_pending({iid: 8000.0, "BOL.ST": 480.0}, {})
    assert [f["side"] for f in filled] == ["SÄLJ"]              # förfallet avräknas, ett nytt köp väntar på öppen börs


# --- utvärderingen räknar bara handelsdagar ------------------------------------------------------------------

def test_avstatt_beslut_mats_pa_handelsdagar_inte_helgdagar():
    skip = {"id": 1, "ts": "2026-12-03 10:00", "ticker": "BOL.ST", "dir": 1, "price": 100.0, "market": "SE",
            "why": "rapport", "reason": "x"}
    closes = {"BOL.ST": {"2026-12-04": 102.0, "2026-12-05": 102.0, "2026-12-06": 102.0}}   # fre, lör, sön
    eq = [{"ts": "2026-12-03 09:00", "bench_se": "2500"}, {"ts": "2026-12-06 12:00", "bench_se": "2500"}]
    [r] = review.skipped([skip], closes, eq)
    assert r["days"] == 1 and not r["done"]


# --- tick ----------------------------------------------------------------------------------------------------

def test_saknad_vaxelkurs_ger_forra_tickens(offline, monkeypatch):
    tick.main(force=True)
    real = D.fetch_bars
    monkeypatch.setattr(D, "fetch_bars", lambda tickers, *a, **k: {t: v for t, v in real(tickers).items() if t != "SEK=X"})
    tick.main(force=True)
    assert json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["fx"]["USD"] == pytest.approx(10.0)


# --- insyn ---------------------------------------------------------------------------------------------------

def _row(person, price, volume=10_000, ticker="SAND.ST", typ="Förvärv", currency="SEK", day=None, status="Aktuell"):
    day = day or date.today().isoformat()
    return {"ticker": ticker, "person": person, "role": "VD", "type": typ, "currency": currency, "volume": volume,
            "price": price, "value": round(volume * price), "status": status, "published": f"{day} 09:30:00", "issuer": "X AB"}


def test_insynstriggern_andras_inte_med_vaxelkursen(offline, monkeypatch):
    """Texten är nyckeln för loggning och väckning. Med beloppet i SEK ändrades den varje tick."""
    offline["AZN.ST"] = 1600.0
    rows = [_row("A", 120.0, volume=600, ticker="AZN.ST", currency="GBP")]
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    whys = []
    for gbp in (13.0, 13.01):
        offline["GBPSEK=X"] = gbp
        tick.main(force=True)
        whys += [t["why"] for t in json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
                 if t["why"].startswith("insyn")]
    assert len(whys) == 2 and whys[0] == whys[1] and "GBP" in whys[0]


def test_makulerad_post_tas_bort_ur_databasen():
    store.put_insider([_row("A", 300.0)])
    store.put_insider([_row("A", 300.0, status="Makulerad")])
    assert store.recent_insider(7) == []


def test_kluster_bara_dagen_det_bildas_och_utan_flaggade_personer(offline, monkeypatch):
    offline["SAND.ST"] = 300.0
    monkeypatch.setattr(tick, "load_insider", lambda: [])
    yday = (date.today() - timedelta(days=1)).isoformat()
    store.put_insider([_row(p, 300.0 + i, day=yday) for i, p in enumerate("ABC")])   # olika priser: inget program
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    assert not [t for t in trig if t["why"].startswith("insynskluster")]
    store.put_insider([_row("D", 301.0)])                                 # en fjärde idag: klustret växer
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    assert [t["why"][:30] for t in trig if t["why"].startswith("insynskluster")] == ["insynskluster: 4 personer har "]
    # en nettosäljare vars försäljning är osäker (pris långt från kursen) räknas inte som köpare
    rows = D.insider_clean([_row("A", 300.0), _row("B", 301.0), _row("C", 302.0), _row("C", 150.0, volume=30_000, typ="Avyttring")],
                           {"SAND.ST": 300.0}, {})
    assert D.insider_clusters(rows) == []


@pytest.mark.parametrize("raw, iso", [("2026-12-07 09:30:00", "2026-12-07 09:30:00"), ("07/12/2026 09:30:00", "2026-12-07 09:30:00"),
                                      ("7.12.2026", "2026-12-07"), ("", "")])
def test_fi_datum_blir_iso(raw, iso):
    assert D.iso_date(raw) == iso

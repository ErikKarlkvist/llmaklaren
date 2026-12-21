"""Insynsdata som städas (valuta, fel bolag, programköp, kluster), nyheter som kopplas rätt, 5 dagar mot index och minis med paritet."""
import json
from datetime import date, timedelta

import pytest

import tick
import trade
from bot import config as C, data as D, instruments as I, store


def _row(person, price, volume=10_000, ticker="SKF-B.ST", typ="Förvärv", currency="SEK", day="2026-12-07"):
    return {"ticker": ticker, "person": person, "role": "VD", "type": typ, "currency": currency, "volume": volume,
            "price": price, "value": round(volume * price), "status": "Aktuell", "published": f"{day} 09:30:00",
            "issuer": "Testbolaget AB"}


def test_insyn_langt_fran_kursen_ar_osaker():
    # SKF Vertevo à 63 kr matchas på "skf", men SKF-B kostar 261 kr
    rows = D.insider_clean([_row("A", 63.0), _row("B", 258.0)], {"SKF-B.ST": 261.0}, {})
    assert [r["flag"] for r in rows] == ["osäker", ""]
    # räntepapper där pris = volym är skräp
    [junk] = D.insider_clean([_row("C", 120e6, volume=120e6, ticker="SWED-A.ST")], {"SWED-A.ST": 250.0}, {})
    assert junk["flag"] == "osäker"


def test_insyn_i_annan_valuta_raknas_om_till_sek():
    [r] = D.insider_clean([_row("A", 120.0, volume=600, ticker="AZN.ST", currency="GBP")], {"AZN.ST": 1600.0}, {"GBP": 13.0})
    assert r["value_sek"] == round(600 * 120 * 13.0) and r["flag"] == ""
    [net] = D.insider_net_buys([r])                              # texten bär postens valuta, tröskeln räknas i SEK
    assert (net["value"], net["currency"], net["value_sek"]) == (72_000, "GBP", 936_000)
    [u] = D.insider_clean([_row("B", 10.0, currency="JPY")], {}, {})       # okänd valuta: går inte att bedöma
    [nu] = D.insider_net_buys([u])
    assert u["value_sek"] is None and nu["value_sek"] is None and nu["flag"] == "osäker"   # ingen trigger i tick


def test_samma_pris_samma_dag_ar_program():
    rows = D.insider_clean([_row(p, 162.84, ticker="SECU-B.ST") for p in "ABC"] + [_row("D", 161.0, ticker="SECU-B.ST")],
                           {"SECU-B.ST": 163.0}, {})
    assert [r["flag"] for r in rows] == ["program"] * 3 + [""]


def test_program_och_osaker_i_tick(offline, monkeypatch):
    offline.update({"SKF-B.ST": 261.0, "SECU-B.ST": 163.0})
    rows = [_row("A", 63.0, volume=20_000)] + [_row(p, 162.84, volume=5_000, ticker="SECU-B.ST") for p in "ABC"]
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    monkeypatch.setitem(C.WATCHLIST, "SECU-B.ST", ["securitas"])
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    ins = [t for t in trig if t["why"].startswith("insyn")]
    assert {t["ticker"] for t in ins} == {"SECU-B.ST"}                    # SKF Vertevo ger ingen trigger
    assert all(t["why"].startswith("insynsprogram") and not t.get("strong") for t in ins)


def test_kluster_av_insynskop(offline, monkeypatch):
    offline["SAND.ST"] = 300.0
    old = [_row(p, 300.0 + i, ticker="SAND.ST", day=(date.today() - timedelta(days=i)).isoformat())
           for i, p in enumerate("ABC")]
    store.put_insider(old)
    monkeypatch.setattr(tick, "load_insider", lambda: [])
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    [k] = [t for t in trig if t["why"].startswith("insynskluster")]
    assert k["ticker"] == "SAND.ST" and k["strong"] and "3 personer" in k["why"]
    from bot import edge as E
    assert E.event_type(k["why"]) == "insynskluster"


def test_volvo_cars_kopplas_inte_till_ab_volvo():
    news = [{"source": "Di", "title": "Volvo Cars försäljning föll i november", "link": "x"},
            {"source": "Di", "title": "Volvo tar order på 500 lastbilar", "link": "y"}]
    assert [n["link"] for n in D.match_news(news) if n["ticker"] == "VOLV-B.ST"] == ["y"]


def test_konkurrentnyhet_blir_inte_stark(offline, monkeypatch):
    from bot import ledger as L
    iid = I.make_mini("long", "TSLA", 3, 10.0)
    L.add_order(iid, "KÖP", 0, "test", amount=1000)
    tick.main(force=True)
    news = [{"source": "Yahoo", "title": "Nio shares slide as Citi cuts target on Tesla threat", "link": "n1", "published": ""},
            {"source": "Yahoo", "title": "Tesla stock jumps after delivery beat", "link": "n2", "published": ""}]
    monkeypatch.setattr(D, "fetch_news", lambda: news)
    monkeypatch.setattr(tick.X, "article_text", lambda *a, **k: "", raising=False)
    tick.main(force=True)
    trig = [t for t in json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"] if t["ticker"] == "TSLA"]
    by = {t["why"].split(":")[0]: bool(t.get("strong")) for t in trig if t["why"].startswith("nyhet")}
    assert by == {"nyhet (Yahoo, nämns bara)": False, "nyhet (Yahoo)": True}


def _days(closes):
    """En stapel per dag kl 10:00, sista dagen idag."""
    import pandas as pd
    from datetime import datetime, timedelta
    end = datetime.now(C.TZ).replace(hour=10, minute=0, second=0, microsecond=0)
    idx = pd.DatetimeIndex([end - timedelta(days=len(closes) - 1 - i) for i in range(len(closes))])
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": [1000] * len(closes)}, index=idx)


def test_fem_dagar_mot_index():
    # aktien 100 -> 110 på fem dagar, index 2500 -> 2550 (+2 %): +8 procentenheter mot index
    sig = D.signals({"ABB.ST": _days([99, 100, 102, 104, 106, 108, 110])},
                    {"SE": _days([2490, 2500, 2510, 2520, 2530, 2540, 2550])})
    [s] = sig
    assert s["trend5"] == pytest.approx(0.10, abs=1e-4)
    assert s["rel5"] == pytest.approx(0.08, abs=1e-4)
    assert D.signals({"ABB.ST": _days([100, 110])}, {"SE": _days([1, 1])})[0]["rel5"] is None   # för kort historik


def test_mini_far_paritet_och_avvisas_direkt_om_beloppet_inte_racker(latest):
    latest({"TSLA": 420.0}, usd=10.0)                           # 420 USD / 3 * 10 = 1 400 kr med paritet 1
    trade.mini("long", "TSLA", 3, 1000, "[nyhet] test")        # 10 % på en enskild aktie
    [(iid, spec)] = [(k, v) for k, v in I.load().items() if v["kind"] == "mini"]
    assert spec["parity"] == 10
    assert I.quote(iid, spec, {"TSLA": 420.0}, {"USD": 10.0}) == pytest.approx(140.0)
    assert "paritet 10" in (C.DATA / "journal.md").read_text(encoding="utf-8")
    latest({"BOL.ST": 480.0})
    with pytest.raises(SystemExit, match="räcker inte till en enhet"):
        trade.cert("bull", "BOL.ST", 2, 50, "[nyhet] test")     # ett certifikat kostar ca 100 kr
    assert len([v for v in I.load().values() if v["kind"] == "cert"]) == 0

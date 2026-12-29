"""Monty: boten med riktigt konto hos Montrose. Ticken fyller aldrig hennes order. De väntar på Eriks godkännande
och bokförs först som verkliga avslut, till kursen som faktiskt gällde och med Montroses avgifter."""
import json
import subprocess
import sys

import pytest

import report
import tick
import trade
from bot import bots as B, config as C, ledger as L


def test_ticken_fyller_aldrig_en_order_pa_det_riktiga_kontot(offline):
    offline["BOL.ST"] = 480.0
    tick.main(force=True)
    with B.use("mon"):
        o = trade.buy("BOL.ST", 2, "[övrigt] förslag · gäller upp till 485")
    with B.use("fri"):
        trade.buy("BOL.ST", 2, "[övrigt] papper")
    tick.main(force=True)
    tick.main(force=True)
    with B.use("fri"):
        assert L.state()[1]["BOL.ST"]["qty"] == 2                      # papperportföljen fylls som förut
    with B.use("mon"):
        cash, pos = L.state()
        assert cash == C.START_CASH and not pos and not L.trades()
        row = [r for r in L.orders() if r["id"] == o["id"]][0]
        assert row["status"] == "väntar" and row["note"] == "väntar på godkännande hos Montrose"


def test_verkligt_avslut_bokfors_till_ratt_kurs_med_montroses_avgifter(offline):
    offline["BOL.ST"] = 480.0
    tick.main(force=True)
    with B.use("mon"):
        o = trade.buy("BOL.ST", 4, "[övrigt] förslag")
        trade.filled([o["id"], "483,50", "3"])                         # Erik godkände senare, och bara 3 gick igenom
        t = L.trades()[-1]
        assert (int(t["qty"]), float(t["price"]), float(t["gross_sek"])) == (3, 483.5, 1450.5)
        assert float(t["courtage_sek"]) == pytest.approx(2.18, abs=0.01) and float(t["fx_fee_sek"]) == 0    # 0,15 %
        cash, pos = L.state()
        assert pos["BOL.ST"]["qty"] == 3 and cash == pytest.approx(C.START_CASH - 1450.5 - 2.18, abs=0.01)
        assert [r["status"] for r in L.orders()] == ["fylld"]
        with pytest.raises(SystemExit, match="ingen väntande order"):
            trade.filled([o["id"], "483.50"])                          # samma avslut kan inte bokföras två gånger
        s = trade.sell("BOL.ST", "all", "tar hem") or [r for r in L.orders() if r["side"] == "SÄLJ"][-1]
        trade.filled([s["id"], "500", "--courtage", "1"])              # courtaget som det stod hos mäklaren
        assert not L.state()[1] and float(L.trades()[-1]["courtage_sek"]) == 1.0


def test_morgonrundan_fore_oppning_far_lagga_ett_forslag(offline, monkeypatch):
    """08:50 är Stockholm inte öppet än. Rundan ska ändå gå (läget "morgon"), och ett förslag tas emot och väntar på Erik."""
    from datetime import datetime
    from bot import hours
    assert "08:50" in B.rounds("mon")
    mon = lambda h, m, d=21: datetime(2026, 12, d, h, m, tzinfo=C.TZ)
    monkeypatch.undo()                                                 # riktiga öppettider för lägena
    assert hours.round_mode(mon(8, 50)) == "morgon"                    # måndag före öppning
    assert hours.round_mode(mon(10, 15)) == "öppen"
    assert hours.round_mode(mon(19, 15)) == "öppen"                    # bara New York
    assert hours.round_mode(mon(23, 0)) == "stängt"
    assert hours.round_mode(mon(8, 50, d=20)) == "stängt"              # söndag
    assert hours.round_mode(mon(8, 50, d=25)) == "stängt"              # juldagen


def test_forslag_fore_oppning_vantar_pa_erik(offline, monkeypatch, capsys):
    from bot import hours
    offline["BOL.ST"] = 480.0
    tick.main(force=True)
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: False)
    with B.use("mon"):
        o = trade.buy("BOL.ST", 2, "[rapport] morgonens rapport · gäller upp till 482")
        assert "när Erik godkänt den hos Montrose" in capsys.readouterr().out
        tick.main(force=True)
        row = [r for r in L.orders() if r["id"] == o["id"]][0]
        assert row["status"] == "väntar" and not L.trades()


def test_den_privata_panelen_far_en_egen_sida_med_eget_namn(offline):
    """Artefaktens namn följer sidans <title>: den publika och den privata ska inte skriva över varandras namn."""
    tick.main(force=True)
    report.main()
    assert f"<title>{report.TITLE_PUBLIC}</title>" in (C.ROOT / "dashboard/index.html").read_text(encoding="utf-8")
    live = (C.DASHBOARD / "index-live.html").read_text(encoding="utf-8")
    assert f"<title>{report.TITLE_LIVE}</title>" in live and report.TITLE_PUBLIC not in live.split("</title>")[0]


def test_montroses_courtage_har_golv_och_tak_och_lagre_vaxling():
    with B.use("mon"):
        assert L.costs("SE", 100.0, 1.0) == (1.0, 0.0)                 # golv 1 kr
        assert L.costs("SE", 200_000.0, 1.0) == (99.0, 0.0)            # tak 99 kr i Norden
        assert L.costs("US", 1000.0, 10.0) == (15.0, 12.0)             # 0,15 % och 0,12 % växling, i SEK
    with B.use("fri"):
        assert L.costs("US", 1000.0, 10.0) == (25.0, 25.0)             # papperbotarna har kvar de antagna avgifterna


def test_bara_aktier_och_inga_villkor_pa_det_riktiga_kontot(offline):
    tick.main(force=True)
    run = lambda *a: subprocess.run([sys.executable, str(C.ROOT / "trade.py"), "--bot", "mon", *a], capture_output=True, text=True, cwd=C.ROOT)
    for args in (("cert", "bull", "NVDA", "2", "500", "[övrigt] x"), ("mini", "long", "^OMX", "5", "500", "[övrigt] x"),
                 ("buy", "BOL.ST", "1", "[övrigt] x", "--vwap")):
        r = run(*args)
        assert r.returncode != 0 and "Montrose" in r.stderr, r.stderr
    r = run("buy", "BOL.ST", "1", "[övrigt] förslag")
    assert r.returncode == 0 and "förslag, ingen order" in r.stdout and "filled" in r.stdout
    with B.use("fri"), pytest.raises(SystemExit, match="papperportfölj"):
        trade.filled(["abc", "1"])


def test_monty_borjar_utan_historik_med_egen_strategi_och_syns_i_panelen(offline):
    tick.main(force=True)
    with B.use("fri"):
        trade.buy("BOL.ST", 2, "[övrigt] Nettans affär")
    tick.main(force=True)
    report.main()
    public = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert "mon" not in public["views"] and "Monty" not in [b["name"] for b in public["bots"]]     # aldrig i den publika panelen
    assert "Montrose" not in json.dumps(public["views"], ensure_ascii=False)
    d = json.loads((C.DASHBOARD / "data-live.json").read_text(encoding="utf-8"))
    v = d["views"]["mon"]
    assert v["live"] == "Montrose" and d["views"]["fri"]["live"] is None and d.get("live") is None
    assert v["trades"] == [] and v["positions"] == [] and v["equity"] == C.START_CASH     # inget av Nettans följer med
    assert "riktigt konto hos Montrose" in v["strategy_md"] and "Ärvd från Nettan" in v["strategy_md"] and "certifikat inte finns" in v["strategy_md"]
    assert v["rules"]["courtage"].startswith("0,15") and v["rules"]["slippage"] == 0.0
    assert [b["name"] for b in d["bots"]] == ["Termy", "Nettan", "Monty", "Tessa", "Momo", "Skuggan", "Trendy", "Indy"]
    assert [b["name"] for b in public["bots"]] == ["Termy", "Nettan", "Tessa", "Trendy", "Indy"]      # varken riktiga konton eller Skuggan
    text = (C.ROOT / "docs" / "molnrunda-mon.md").read_text(encoding="utf-8")
    assert "--bot fri" not in text and "filled ORDER-ID" in text and "godkänner" in text


def test_kopplingen_galler_90_dagar_och_q_paminner_i_tid(offline, capsys):
    from datetime import date
    import q
    with B.use("fri"):
        assert B.renewal_line() is None                                    # papperportföljer har ingen koppling
    with B.use("mon"):
        assert "okänt när kopplingen" in B.renewal_line()
        assert B.connected("2026-12-20") == "2027-03-20"
        assert B.renewal(date(2026, 12, 20)) == ("2027-03-20", 90)
        assert B.renewal_line(date(2027, 3, 5)).startswith("Kopplingen till Montrose gäller till 2027-03-20 (15 dagar kvar)")
        assert B.renewal_line(date(2027, 3, 6)).startswith("OBS: kopplingen till Montrose går ut 2027-03-20, om 14 dagar")
        assert B.renewal_line(date(2027, 3, 21)).startswith("OBS: kopplingen till Montrose gick ut 2027-03-20")
        tick.main(force=True)
        q.brief()
        assert "opplingen till Montrose" in capsys.readouterr().out


def test_monty_minns_sina_kurslarm_och_paminns_om_att_ta_bort_dem(offline, capsys):
    """Ett kurslarm hos Montrose ligger kvar tills någon tar bort det. Boten ska själv städa när posten är såld."""
    import q
    offline["BOL.ST"] = 480.0
    tick.main(force=True)
    with B.use("mon"):
        o = trade.buy("BOL.ST", 2, "[rapport] test · gäller upp till 482")
        trade.alarm(["add", "BOL.ST", "9001", "under 455: tesen bruten"])
        L.fill_real(o["id"] if isinstance(o, dict) else L.orders()[-1]["id"], 480.0, {}, None, 1.5)
        capsys.readouterr()
        q.brief()
        out = capsys.readouterr().out
        assert "Kurslarm 9001 på BOL.ST" in out and "STÄDA" not in out
        trade.sell("BOL.ST", "all", "test · gäller ned till 470")
        L.fill_real(L.orders()[-1]["id"], 475.0, {}, None, 1.5)
        q.brief()
        out = capsys.readouterr().out
        assert "STÄDA: kurslarm 9001 på BOL.ST" in out and "alarm drop 9001" in out
        trade.alarm(["drop", "9001"])
        capsys.readouterr()
        q.brief()
        out = capsys.readouterr().out
        assert "Kurslarm 9001" not in out and "STÄDA" not in out
        assert "KURSLARM − BOL.ST" in (C.bot_dir() / "journal.md").read_text(encoding="utf-8")


def test_kurslarm_finns_bara_for_en_bot_med_maklarkoppling():
    with pytest.raises(SystemExit) as e:
        trade.alarm(["add", "BOL.ST", "1", "x"])
    assert "mäklarkoppling" in str(e.value)


def test_larm_pa_ett_case_hon_bara_foljer_ska_inte_stadas(offline, capsys):
    """Ett larm på en aktie hon inte äger är en bevakning, inte ett bortglömt larm."""
    tick.main(force=True)
    with B.use("mon"):
        trade.alarm(["add", "SAAB-B.ST", "9002", "över 760: titta igen"])
        capsys.readouterr()
        trade.alarm([])
        out = capsys.readouterr().out
        assert "Kurslarm 9002 på SAAB-B.ST" in out and "bevakning" in out and "STÄDA" not in out


def test_egna_affarer_utanfor_listan_syns_i_utvarderingen(offline):
    """Ett öppet innehav utanför bevakningslistan saknade kurs i q.py eval och i Minne-raden."""
    from bot import review
    marks, _ = review.current({"signals": [{"ticker": "BOL.ST", "last": 480.0}], "extra": {"FOO.ST": 50.0}, "quotes": {}})
    assert marks == {"BOL.ST": 480.0, "FOO.ST": 50.0}

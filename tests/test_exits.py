"""Utgångar som ticken sköter mellan rundorna: vinstskydd, mål och villkorad försäljning på underliggande nivå."""
import json

import pytest

import report
import tick
import trade
from bot import config as C, exits as EX, hours, instruments as I, ledger as L


def own(offline, tk="BOL.ST", px=480.0, qty=5, guard=True):
    offline[tk] = px
    L.add_order(tk, "KÖP", qty, "test")
    tick.main(force=True)
    assert L.state()[1][tk]["qty"] == qty
    if guard:                                            # stopp och vinstskydd är botens eget val per post
        trade.exit_plan([tk, "--stopp", "4", "--vinstskydd", "på"])


def sells():
    return [o for o in L.orders() if o["side"] == "SÄLJ"]


def step(offline, tk, px):
    offline[tk] = px
    tick.main(force=True)


def test_vinstskydd_behaller_halva_toppvinsten(offline):
    own(offline)
    step(offline, "BOL.ST", 510.0)                       # +6,2 %: över TRAIL_START, stoppet flyttas upp
    assert not sells()
    avg = L.state()[1]["BOL.ST"]["avg_local"]
    assert EX.load()["BOL.ST"]["peak"] == 510.0
    step(offline, "BOL.ST", 500.0)                       # över nivån (ca 495): behåll
    assert not sells()
    step(offline, "BOL.ST", 494.0)
    [o] = sells()
    assert o["reason"].startswith("Vinstskydd") and 494.0 > avg      # säljer med vinst, inte vid −4 %


def test_inget_vinstskydd_fore_starten(offline):
    own(offline)
    step(offline, "BOL.ST", 495.0)                       # +3,1 %: under TRAIL_START
    step(offline, "BOL.ST", 481.0)
    assert not sells()
    p = L.state()[1]["BOL.ST"]
    assert EX.stop_level(EX.load()["BOL.ST"], p) == pytest.approx(p["avg_local"] * (1 - C.STOP_LOSS_PCT))


def test_mal_saljer_allt(offline):
    own(offline)
    trade.exit_plan(["bol", "--mål", "5"])
    step(offline, "BOL.ST", 500.0)                       # +4,1 %
    assert not sells()
    step(offline, "BOL.ST", 505.0)
    [o] = sells()
    assert o["reason"].startswith("Mål") and int(o["qty"]) == 5


def test_villkor_pa_underliggande_laggs_nar_certet_inte_handlas(offline, monkeypatch):
    offline["NVDA"] = 100.0
    tick.main(force=True)
    trade.cert("bull", "NVDA", "2", "1000", "test")
    tick.main(force=True)
    [iid] = L.state()[1]
    trade.exit_plan([iid, "--under", "95"])
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: m == "US")     # kväll: bara New York öppet
    step(offline, "NVDA", 96.0)
    assert not sells()
    step(offline, "NVDA", 94.0)
    [o] = sells()
    assert o["reason"].startswith("Villkor: NVDA") and o["status"] == "väntar"
    tick.main(force=True)                                # fortfarande stängt i Stockholm: ingen dubblett, ingen fyllning
    assert len(sells()) == 1 and sells()[0]["status"] == "väntar"
    monkeypatch.setattr(hours, "is_open", lambda m, t=None: True)          # 15:30 nästa dag
    tick.main(force=True)
    assert sells()[0]["status"] == "fylld" and not L.state()[1]
    tick.main(force=True)
    assert EX.load() == {}                               # planen städas bort när posten är såld


def test_over_for_en_bear(offline):
    offline["NVDA"] = 100.0
    tick.main(force=True)
    trade.cert("bear", "NVDA", "2", "1000", "test")
    tick.main(force=True)
    [iid] = L.state()[1]
    trade.exit_plan([iid, "--över", "103"])
    step(offline, "NVDA", 104.0)
    assert sells()[0]["reason"].startswith("Villkor: NVDA 104.00 över")


@pytest.mark.parametrize("args, msg", [
    (["SAAB-B", "--mål", "10"], "varken ägs"),
    (["BOL", "--under", "490"], "skulle sälja direkt"),
    (["BOL", "--över", "470"], "skulle sälja direkt"),
    (["BOL", "--mål", "tio"], "förstår inte"),
    (["BOL", "--stopp", "150"], "procent från inköp"),
    (["BOL", "--vinstskydd", "kanske"], "på eller av"),
    (["BOL", "--mål"], "Använd"),
])
def test_exit_stoppas(offline, args, msg):
    own(offline, guard=False)
    with pytest.raises(SystemExit, match=msg):
        trade.exit_plan(args)
    assert not any(k in EX.load().get("BOL.ST", {}) for k in EX.KEYS)


def test_clear_tar_bort_mal_men_inte_toppen(offline, capsys):
    own(offline)
    trade.exit_plan(["BOL", "--mål", "10", "--under", "470"])
    step(offline, "BOL.ST", 505.0)
    trade.exit_plan([])
    assert "mål +10%" in capsys.readouterr().out
    trade.exit_plan(["BOL", "clear"])
    assert EX.load()["BOL.ST"] == {"opened": L.state()[1]["BOL.ST"]["opened"], "peak": 505.0}


def test_ny_omgang_i_samma_aktie_borjar_om():
    plans = {"BOL.ST": {"opened": "2026-12-01 10:00", "peak": 600.0, "target": 0.1}}
    plan = EX.touch(plans, "BOL.ST", {"opened": "2026-12-08 10:00", "avg_local": 480.0}, 482.0)
    assert plan == {"opened": "2026-12-08 10:00", "peak": 482.0}
    wait = {"BOL.ST": {"target": 0.1}}                   # mål satt medan köpet väntade följer med in i posten
    assert EX.touch(wait, "BOL.ST", {"opened": "2026-12-08 10:00", "avg_local": 480.0}, 482.0)["target"] == 0.1


def test_optioner_har_mal_men_inget_vinstskydd():
    p = {"kind": "option", "avg_local": 100.0}
    plan = {"peak": 200.0, "target": 0.5}
    assert EX.stop_level(plan, p) is None and EX.trail_level(plan, p) is None
    assert EX.check(plan, p, 120.0, True, "VOLV-B.ST", 300.0, True) is None
    assert EX.check(plan, p, 150.0, True, "VOLV-B.ST", 300.0, True).startswith("Mål")


def test_rapporten_visar_gallande_stopp_och_mal(offline):
    own(offline)
    trade.exit_plan(["BOL", "--mål", "12"])
    step(offline, "BOL.ST", 510.0)
    report.main()
    [p] = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))["positions"]
    assert p["target"] == 0.12 and p["stop"] > p["avg"]  # vinstskyddet ligger över inköp


# --- stopp och vinstskydd är frivilliga (2026-12-21) ---------------------------------------------------

def test_termy_har_inget_stopp_som_han_inte_satt_sjalv(offline):
    own(offline, guard=False)
    step(offline, "BOL.ST", 520.0)                       # +8 %, sedan hela vägen ned: inget vinstskydd, inget stopp
    step(offline, "BOL.ST", 400.0)
    assert not sells()
    p = L.state()[1]["BOL.ST"]
    assert EX.stop_level(EX.load()["BOL.ST"], p) is None and EX.describe(EX.load()["BOL.ST"], p, "BOL.ST") == "inget stopp"


def test_eget_stopp_utan_vinstskydd(offline):
    own(offline, guard=False)
    trade.exit_plan(["BOL", "--stopp", "6"])
    step(offline, "BOL.ST", 520.0)
    step(offline, "BOL.ST", 470.0)                       # föll tillbaka från toppen, men bara −2 % från inköp
    assert not sells()
    step(offline, "BOL.ST", 450.0)                       # −6,3 %
    assert sells()[0]["reason"].startswith("Stopp") and "-6%" in sells()[0]["reason"]


def test_vinstskydd_gar_att_sla_av_och_clear_tar_bort_allt(offline):
    own(offline)
    trade.exit_plan(["BOL", "--vinstskydd", "av"])
    step(offline, "BOL.ST", 520.0)
    step(offline, "BOL.ST", 490.0)                       # med vinstskydd hade den sålts vid ca 500
    assert not sells()
    trade.exit_plan(["BOL", "clear"])
    step(offline, "BOL.ST", 400.0)
    assert not sells()


def test_gamla_poster_behaller_sina_automatiska_stopp(offline, monkeypatch):
    """Innehav från före brytdatumet tappar inte stoppet när regeln ändras."""
    from bot import bots as B
    monkeypatch.setitem(B.BOTS["main"]["rules"], "legacy_before", "9999-01-01")
    own(offline, guard=False)
    step(offline, "BOL.ST", 455.0)                       # −5 %: det gamla stoppet på 4 %
    assert sells()[0]["reason"].startswith("Stopp")
    with B.use("fri"):                                   # Nettan har ingen övergång: aldrig något automatiskt
        assert B.rule("stop", opened="2026-12-01 10:00") is None


def test_stopp_gar_att_satta_pa_kop_som_vantar(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    trade.exit_plan(["BOL", "--stopp", "3", "--vinstskydd", "på"])
    assert EX.own_text(EX.load()["BOL.ST"]) == "stopp −3%, vinstskydd på"
    tick.main(force=True)
    step(offline, "BOL.ST", 464.0)                       # −3,4 %
    assert sells()[0]["reason"].startswith("Stopp")


def test_stopp_pa_en_option_avvisas(offline, latest):
    latest({"BOL.ST": 480.0})
    iid = I.make_option("call", "BOL.ST", 480, "2027-01")
    L.add_order(iid, "KÖP", 1, "test")
    with pytest.raises(SystemExit, match="en option har inget stopp"):
        trade.exit_plan([iid, "--stopp", "20"])

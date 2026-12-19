"""Reddit-omnämnanden för USA-bolagen via ApeWisdom: senaste dygnet mot dygnet innan, med trigger vid en topp."""
import json
from datetime import datetime, timedelta

import pytest

import q
import tick
from bot import config as C, reddit as RD

NOW = datetime(2026, 12, 21, 16, 0, tzinfo=C.TZ)


def row(t, n, prev, rank=1):
    return {"rank": rank, "ticker": t, "name": t, "mentions": n, "upvotes": n * 2, "rank_24h_ago": rank, "mentions_24h_ago": prev}


@pytest.fixture
def ape(monkeypatch):
    state = {"pages": [[row("NVDA", 296, 80, 2), row("TSLA", 72, 12, 5), row("AAPL", 30, 28, 9), row("XXXX", 500, 1)]], "calls": []}

    def page(n):
        state["calls"].append(n)
        return {"pages": len(state["pages"]), "results": state["pages"][n - 1]}
    monkeypatch.setattr(RD, "_page", page)
    return state


def test_bara_bevakade_usa_bolag_sparas_med_kvot_mot_dygnet_innan(ape):
    t = RD.mentions(force=True, now=NOW)["tickers"]
    assert list(t) == ["NVDA", "TSLA", "AAPL"]                      # XXXX står inte på listan
    assert t["TSLA"] == {"n": 72, "prev": 12, "ratio": 6.0, "upvotes": 144, "rank": 5}


def test_hogst_ett_varv_i_timmen(ape):
    RD.mentions(now=NOW)
    RD.mentions(now=NOW + timedelta(minutes=30))
    assert ape["calls"] == [1]
    RD.mentions(now=NOW + timedelta(minutes=61))
    assert ape["calls"] == [1, 1]


def test_blаddrar_inte_forbi_bruset_och_aldrig_mer_an_max(ape):
    ape["pages"] = [[row("NVDA", 50, 40)], [row("AAPL", 2, 2)], [row("TSLA", 1, 1)]]
    assert list(RD.mentions(force=True, now=NOW)["tickers"]) == ["NVDA", "AAPL"] and ape["calls"] == [1, 2]
    ape["pages"], ape["calls"] = [[row("NVDA", 50, 40)]] * 9, []
    RD.mentions(force=True, now=NOW)
    assert ape["calls"] == list(range(1, RD.MAX_PAGES + 1))


def test_tjansten_nere_ger_det_sparade(ape, monkeypatch):
    RD.mentions(force=True, now=NOW)
    monkeypatch.setattr(RD, "_page", lambda n: (_ for _ in ()).throw(RuntimeError("429")))
    r = RD.mentions(force=True, now=NOW + timedelta(hours=2))
    assert r["tickers"]["NVDA"]["n"] == 296 and r["ts"].startswith("2026-12-21T16:00")


def test_trigger_en_gang_per_dag_vid_en_topp(ape):
    res = RD.mentions(force=True, now=NOW)
    trig = RD.triggers(res, NOW)
    assert [t["ticker"] for t in trig] == ["NVDA", "TSLA"]          # AAPL: 30 mot 28 är ingen topp
    assert trig[1]["why"] == "uppmärksamhet: Reddit 72 omnämnanden senaste dygnet mot 12 dygnet innan (6x), plats 5"
    assert RD.triggers(res, NOW) == []
    nasta = NOW + timedelta(days=1)
    assert RD.triggers(res, nasta) == []                            # gamla siffror (tjänsten nere) är ingen nyhet
    assert len(RD.triggers(RD.mentions(force=True, now=nasta), nasta)) == 2     # färska siffror nästa dag får gå igen


def test_fa_omnamnanden_ar_ingen_trigger_hur_stor_kvoten_an_ar(ape):
    ape["pages"] = [[row("NVDA", C.REDDIT_MIN - 1, 1)]]
    assert RD.triggers(RD.mentions(force=True, now=NOW), NOW) == []


def test_ticken_lagger_reddit_i_laget_och_q_visar_det(offline, ape, capsys):
    tick.main(force=True)
    d = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert d["reddit"]["tickers"]["TSLA"]["ratio"] == 6.0
    assert any(t["why"].startswith("uppmärksamhet: Reddit 72") for t in d["triggers"])
    capsys.readouterr()
    q.brief()
    assert "Reddit senaste dygnet (omnämnanden, mot dygnet innan): NVDA 296 (3.7x) · TSLA 72 (6x)" in capsys.readouterr().out
    q.ticker("TSLA")
    assert "Reddit: 72 omnämnanden senaste dygnet mot 12 dygnet innan (6x), plats 5" in capsys.readouterr().out

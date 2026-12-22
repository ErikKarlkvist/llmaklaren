"""Bevakningslistan som boten själv ändrar."""
import pytest

from bot import config as C, watchlist as W


@pytest.fixture(autouse=True)
def fake_check(monkeypatch):
    """Ingen Yahoo: allt är likvidt utom tickers som börjar på ILL."""
    def check(t):
        if t.startswith("ILL"):
            raise ValueError(f"{t}: för illikvid")
        return {"market": C.market_of(t), "turnover": 100e6, "last": 10.0}
    monkeypatch.setattr(W, "check", check)


def test_startlistan():
    assert len(W.current()) == len(C.SEED_SE) + len(C.SEED_US) == 50


def test_lagg_till_och_ta_bort():
    W.add("SNDK", ["sandisk"], "test")
    assert "SNDK" in W.current()
    se, us = C._load_watch()
    assert us["SNDK"] == ["sandisk"]
    assert W.drop("SNDK", "test", held=set()) == "SNDK"
    assert "SNDK" not in W.current()


def test_svensk_ticker_utan_suffix():
    assert W.normalize("bol") == "BOL.ST"
    assert W.normalize("nvda") == "NVDA"


def test_redan_bevakad_och_illikvid():
    with pytest.raises(ValueError, match="redan"):
        W.add("NVDA", ["nvidia"], "test")
    with pytest.raises(ValueError, match="illikvid"):
        W.add("ILLQ", ["illq"], "test")
    assert "ILLQ" not in W.current()


def test_sokord_kravs():
    with pytest.raises(ValueError, match="sökord"):
        W.add("SNDK", [""], "test")
    with pytest.raises(ValueError, match="sökord"):
        W.add("SNDK", ["ab"], "test")


def test_tak_for_listan(monkeypatch):
    monkeypatch.setattr(C, "WATCH_MAX", 51)
    W.add("SNDK", ["sandisk"], "test")
    with pytest.raises(ValueError, match="full"):
        W.add("MU", ["micron"], "test")


def test_max_andringar_per_dag(monkeypatch):
    monkeypatch.setattr(C, "WATCH_MAX_CHANGES_PER_DAY", 2)
    W.add("SNDK", ["sandisk"], "test")
    W.drop("SNDK", "test", held=set())
    with pytest.raises(ValueError, match="ändringar idag"):
        W.add("MU", ["micron"], "test")


def test_agd_aktie_kan_inte_tas_bort():
    with pytest.raises(ValueError, match="ägs"):
        W.drop("BOL", "test", held={"BOL.ST"})


def test_startlistans_aktie_kan_tas_bort_och_tillbaka():
    W.drop("COIN", "test", held=set())
    assert "COIN" not in W.current()
    assert "COIN" not in C._load_watch()[1]
    W.add("COIN", ["coinbase"], "test")
    assert "COIN" in W.current() and W.load()["removed"] == {}


def test_marknad_fran_ticker():
    assert C.market_of("VOLV-B.ST") == "SE"
    assert C.market_of("NVDA") == "US"
    assert C.market_of("^OMX") == "SE" and C.market_of("^GSPC") == "US"


def test_egna_platser_per_bot(monkeypatch):
    """Fyra LLM-botar delar på listans 80. Gemensamma aktier och de på prov tar ingen bots plats."""
    from bot import bots as B
    assert C.WATCH_SLOTS * sum(b["kind"] == "llm" for b in B.BOTS.values()) == C.WATCH_MAX
    monkeypatch.setattr(C, "WATCH_SLOTS", 2)
    monkeypatch.setattr(C, "WATCH_MAX_CHANGES_PER_DAY", 99)
    W.add("AAA", ["aaa"], "test", by="mon")
    W.add("AUT", ["aut"], "på prov", auto=True)
    W.add("BBB", ["bbb"], "test", by="mon")
    assert W.slots_used(W.load(), "mon") == 2
    with pytest.raises(ValueError, match="platser är fulla"):
        W.add("CCC", ["ccc"], "test", by="mon")
    W.add("CCC", ["ccc"], "test", by="fri")                         # en annans platser är orörda
    W.drop("AAA", "test", held=set(), by="mon")
    W.add("DDD", ["ddd"], "test", by="mon")
    W.drop("COIN", "test", held=set(), by="mon")
    W.add("COIN", ["coinbase"], "test", by="mon")                   # startlistan är gemensam, också för en full bot
    assert W.slots_used(W.load(), "mon") == 2


def test_full_lista_byter_ut_en_gemensam(monkeypatch):
    monkeypatch.setattr(C, "WATCH_MAX", 51)
    W.add("AUT", ["aut"], "på prov", auto=True)
    with pytest.raises(ValueError, match="full.*AUT"):
        W.add("SNDK", ["sandisk"], "test", by="mon")
    assert "AUT" not in W.shared(W.load(), held={"AUT"})            # det någon äger föreslås inte
    W.drop("AUT", "gav plats", held=set(), by="mon")
    W.add("SNDK", ["sandisk"], "test", by="mon")
    assert "SNDK" in W.current() and len(W.current()) == 51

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
    assert "egen plats" in W.add("NVDA", ["nvidia"], "test")       # i startlistan: boten tar den på en egen plats
    with pytest.raises(ValueError, match="redan av dig"):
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
    with pytest.raises(ValueError, match="platser är fulla"):       # också en aktie i startlistan tar en plats när man tar den
        W.add("NVDA", ["nvidia"], "test", by="mon")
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


def test_ingen_tar_bort_det_en_annan_bot_foljer():
    """Boten nekades en aktie som redan bevakades, och nästa bot kunde sedan ta bort den för båda."""
    W.add("AUT", ["aut"], "på prov", auto=True)
    W.add("ZZZ", ["zzz"], "fris skäl", by="fri")
    for t in ("AUT", "ABB.ST", "ZZZ"):
        W.add(t, ["sökord"], "mons skäl", by="mon")
    assert W.slots_used(W.load(), "mon") == 3 and W.slots_used(W.load(), "fri") == 1
    for t in ("AUT", "ABB.ST"):
        with pytest.raises(ValueError, match="annan förvaltare"):
            W.drop(t, "test", held=set(), by="fri")
        assert t not in W.shared(W.load())
    W.drop("ZZZ", "klar", held={"ZZZ"}, by="fri")                   # lämnar sin plats, och mon tar över raden
    z = W.load()["added"]["ZZZ"]
    assert "ZZZ" in W.current() and (z["by"], z["reason"], z["words"]) == ("mon", "mons skäl", ["zzz"])
    assert W.slots_used(W.load(), "mon") == 3 and W.slots_used(W.load(), "fri") == 0
    W.drop("ABB.ST", "klar", held=set(), by="mon")                  # gemensam igen, och kvar på listan
    assert "ABB.ST" in W.current() and "ABB.ST" in W.shared(W.load())
    W.drop("ZZZ", "klar", held=set(), by="mon")
    assert "ZZZ" not in W.current() and list(W.load()["follow"]) == ["AUT"]


def test_ny_aktie_provas_innan_nagot_byts_ut(monkeypatch):
    monkeypatch.setattr(C, "WATCH_MAX", 50)
    with pytest.raises(ValueError, match="illikvid"):
        W.add("ILLQ", ["illq"], "test")
    with pytest.raises(ValueError, match="sökord"):
        W.add("SNDK", ["ab"], "test")
    monkeypatch.setattr(C, "WATCH_MAX_CHANGES_PER_DAY", 1)
    with pytest.raises(ValueError, match="två ändringar"):
        W.add("SNDK", ["sandisk"], "test")


def test_gammal_fil_utan_by_och_follow():
    C.WATCH_FILE.parent.mkdir(parents=True, exist_ok=True)
    C.WATCH_FILE.write_text('{"added": {"OLD": {"words": ["old"], "added": "2026-12-01T10:00:00+01:00", "reason": "x"}}}', encoding="utf-8")
    assert W.slots_used(W.load(), "main") == 1 and W.owners(W.load(), "OLD") == ["main"]

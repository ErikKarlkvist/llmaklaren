"""Riskreglerna i trade.py: de ska stoppa order som bryter mot dem, och släppa igenom resten."""
import pytest

import trade
from bot import config as C, ledger as L


def nej(fn, *a, match=""):
    with pytest.raises(SystemExit) as e:
        fn(*a)
    assert str(e.value).startswith("Nej"), e.value
    assert match in str(e.value), e.value


def test_kop_av_nagot_yahoo_inte_har_stoppas(latest, monkeypatch):
    latest({"BOL.ST": 400.0})
    monkeypatch.setattr(trade.D, "fetch_bars", lambda *a, **k: {})
    trade._OUTSIDE.clear()
    nej(trade.buy, "FOO.ST", 1, "test", match="Yahoo har ingen kurs")


def test_kop_utan_kurs_stoppas():
    nej(trade.buy, "BOL.ST", 1, "test", match="kurs")


def test_inget_tak_per_aktie_men_kassan_ar_gransen(latest):
    """Taket på 25 % per aktie togs bort 2026-12-19: boten väljer själv storlek."""
    latest({"BOL.ST": 480.0})
    nej(trade.buy, "BOL.ST", 21, "test", match="räcker inte")   # 10 080 kr av 10 000 i kassan
    trade.buy("BOL.ST", 5, "test")
    trade.buy("BOL.ST", 12, "test")                         # 8 160 kr i en aktie går bra
    assert [o["qty"] for o in L.orders()] == ["5", "12"]
    assert "KÖP 5 BOL.ST" in (C.DATA / "journal.md").read_text(encoding="utf-8")


def test_inget_tak_pa_antal_innehav(latest):
    tks = ["BOL.ST", "ABB.ST", "SAND.ST", "SKF-B.ST", "TELIA.ST", "SAAB-B.ST", "VOLV-B.ST"]
    latest({t: 100.0 for t in tks})
    for t in tks:                                            # sju små poster går bra, kassan och storleken styr
        trade.buy(t, 1, "test")
    assert len(L.orders()) == len(tks)


def test_manga_kop_pa_en_vecka_varnar_men_stoppar_inte(latest, capsys):
    latest({"TELIA.ST": 40.0})
    for _ in range(C.MAX_BUYS_PER_WEEK):
        trade.buy("TELIA.ST", 1, "test")
    assert "OBS" not in capsys.readouterr().out
    trade.buy("TELIA.ST", 1, "test")
    assert f"OBS: {C.MAX_BUYS_PER_WEEK + 1} köp den här veckan" in capsys.readouterr().out
    assert len(L.orders()) == C.MAX_BUYS_PER_WEEK + 1


def test_kassan_raknar_med_vantande_kop(latest):
    latest({"BOL.ST": 400.0, "ABB.ST": 400.0, "SAND.ST": 400.0, "SKF-B.ST": 400.0, "NVDA": 200.0})
    for t in ["BOL.ST", "ABB.ST", "SAND.ST", "SKF-B.ST"]:
        trade.buy(t, 6, "test")                              # 4 × 2 400 kr väntar
    nej(trade.buy, "NVDA", 1, "test", match="kassa")         # 2 000 kr till räcker inte


# Storlekstaken är riktmärken sedan 2026-12-19: boten varnas med lärdomen bakom, men avgör själv.

def test_stort_certifikat_pa_aktie_varnar_men_laggs(latest, capsys):
    latest({"NVDA": 150.0, "AAPL": 200.0})
    trade.cert("bull", "NVDA", "3", "1000", "test")
    assert "OBS" not in capsys.readouterr().out                # 10 %: inom riktmärket
    trade.cert("bull", "AAPL", "3", "1500", "test")           # som TSLA-minin 30/11
    out = capsys.readouterr().out
    assert "OBS: 1500 kr är 15% av portföljen i en derivatposition på en enskild aktie." in out
    assert "TSLA-minin" in out and len(L.orders()) == 2


def test_stort_certifikat_pa_index_varnar_forst_over_15_procent(latest, capsys):
    latest({"^OMX": 2500.0})
    trade.cert("bull", "^OMX", "3", "1500", "test")
    assert "OBS" not in capsys.readouterr().out
    trade.cert("bear", "^OMX", "3", "1600", "test")
    out = capsys.readouterr().out
    assert "på index." in out and "TSLA-minin" not in out


def test_derivat_totalt_varnar_och_raknar_vantande(latest, capsys):
    latest({"NVDA": 150.0, "AAPL": 200.0, "MSFT": 400.0, "^OMX": 2500.0})
    trade.cert("bull", "NVDA", "3", "1000", "test")
    trade.cert("bull", "AAPL", "3", "1000", "test")
    trade.cert("bull", "^OMX", "3", "1500", "test")
    assert "derivat totalt" not in capsys.readouterr().out
    trade.cert("bull", "MSFT", "3", "1000", "test")            # 4 500 kr av 10 000
    assert "OBS: derivat totalt blir 45% av portföljen." in capsys.readouterr().out
    assert len(L.orders()) == 4


def test_stor_aktiepost_varnar(latest, capsys):
    latest({"BOL.ST": 480.0, "ABB.ST": 400.0})
    trade.buy("BOL.ST", 5, "test")
    assert "OBS" not in capsys.readouterr().out
    trade.buy("BOL.ST", 12, "test")
    assert "OBS: 82% av portföljen i en aktie (innehav och väntande köp)" in capsys.readouterr().out   # 5 + 12 st
    trade.buy("ABB.ST", 1, "test")
    assert "OBS" not in capsys.readouterr().out


def test_ordern_visar_botens_eget_facit(offline, latest, capsys):
    """Risken ska boten minnas, inte hindras av: facit för verktyget, skälet och aktien står där ordern läggs."""
    import tick
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "[styrka] första")
    tick.main(force=True)
    offline["BOL.ST"] = 440.0
    L.add_order("BOL.ST", "SÄLJ", 5, "sälj")
    tick.main(force=True)
    capsys.readouterr()
    trade.buy("BOL.ST", 2, "[styrka] igen")
    out = capsys.readouterr().out
    assert "Minne: aktie 1 st, -2" in out and "sämst BOL -2" in out
    assert "skälet relativ styrka 1 st" in out and "tidigare i BOL 1 st" in out
    trade.buy("ABB.ST", 1, "[insyn] nytt skäl, ny aktie")
    out = capsys.readouterr().out
    assert "Minne: aktie 1 st" in out and "skälet insyn" not in out and "tidigare i ABB" not in out



def test_okand_underliggande(latest):
    latest({})
    with pytest.raises(SystemExit, match="okänd underliggande"):
        trade.cert("bull", "FOO", "3", "1000", "test")


# --- botens repliker ---------------------------------------------------------------------------

def bot_lines():
    import json
    return json.loads((C.DATA / "bot.json").read_text(encoding="utf-8"))["lines"]


def test_repliker_effekt_fore_eller_efter():
    trade.bot(["Värde 10 000 kr.", "Plan: vänta.", "crab|Krabbmarknad"])
    assert bot_lines()[2] == {"text": "Krabbmarknad", "fx": "crab"}
    trade.bot(["Värde 10 000 kr.", "Plan: vänta.", "Krabbmarknad i kassan.|crab"])
    assert bot_lines()[2] == {"text": "Krabbmarknad i kassan.", "fx": "crab"}


def test_repliker_okand_effekt_blir_text():
    trade.bot(["a b c", "d e f", "pris 3|4 kr"])
    assert bot_lines()[2] == {"text": "pris 3|4 kr"}


@pytest.mark.parametrize("lines, msg", [
    (["en", "två"], "3–5"),
    (["a", "b", "c", "d", "e", "f"], "3–5"),
    (["rocket|a", "crab|b", "c"], "Högst en"),
    (["x" * 95, "b", "c"], "För lång"),
])
def test_repliker_stoppas(lines, msg):
    with pytest.raises(SystemExit, match=msg):
        trade.bot(lines)


# --- heta tips -----------------------------------------------------------------------------------

def tips_block():
    import json
    return json.loads((C.DATA / "tips.json").read_text(encoding="utf-8"))


def test_tips_ren_lank():
    trade.tips(["Titel|Därför|https://www.di.se/nyheter/koppar"])
    assert tips_block()["tips"] == [{"title": "Titel", "why": "Därför", "url": "https://www.di.se/nyheter/koppar", "site": "di.se"}]


def test_tips_nyhets_id_blir_lank():
    from bot import store
    link = "https://mfn.se/a/boliden/rapport"
    store.put_news("2026-11-30 09:00", [{"link": link, "source": "MFN", "ticker": "BOL.ST", "title": "Rapport", "text": "x"}])
    trade.tips([f"Bolidens rapport|Innehavet rapporterar|{store.news_id(link)}"])
    assert tips_block()["tips"][0]["url"] == link and tips_block()["tips"][0]["site"] == "mfn.se"


def test_tips_ersatter_och_toms():
    trade.tips(["A|b|https://a.se/1", "C|d|https://c.se/2"])
    trade.tips(["E|f|https://e.se/3"])
    assert [t["title"] for t in tips_block()["tips"]] == ["E"]
    trade.tips(["clear"])
    assert tips_block()["tips"] == []


@pytest.mark.parametrize("items, msg", [
    ([], "1–6"),
    (["a|b|https://x.se"] * 7, "1–6"),
    (["bara en titel"], "Titel\\|Varför"),
    (["Titel|https://x.se"], "Titel\\|Varför"),
    (["T|varför|javascript:alert(1)"], "http"),
    (["T|varför|ftp://x.se/fil"], "http"),
    (["T|varför|https://x.se/a b"], "http"),
    (["T|varför|0123456789"], "Hittade ingen nyhet"),
    (["x" * 61 + "|varför|https://x.se"], "För lång titel"),
    (["T|" + "x" * 161 + "|https://x.se"], "För lång beskrivning"),
])
def test_tips_stoppas(items, msg):
    with pytest.raises(SystemExit, match=msg):
        trade.tips(items)


# --- fråga boten ---------------------------------------------------------------------------------

def talk_block():
    import json
    return json.loads((C.DATA / "talk.json").read_text(encoding="utf-8"))


def test_think_sparar_tre_tankar_och_ersatter():
    trade.think(["NVDA på ryktet", "För låg volym", "Optionsflöde i USA"])
    trade.think(["BOL  mot koppar", "SKF utan kursstöd", "Ekonomisk kalender"])
    t = talk_block()["thoughts"]
    assert (t["considered"], t["rejected"], t["wish"]) == ("BOL mot koppar", "SKF utan kursstöd", "Ekonomisk kalender")
    assert t["written"]


def test_ask_och_answer(capsys):
    trade.ask(["Varför", "sålde du inte TSLA?"])
    trade.ask(["Vilken funktion vill du ha?"])
    trade.think(["a", "b", "c"])                                  # tankarna rör inte frågorna
    q1, q2 = talk_block()["questions"]
    assert (q1["id"], q1["q"], q2["id"]) == (1, "Varför sålde du inte TSLA?", 2) and "a" not in q1
    trade.answer("1", "Stoppet låg kvar och ryktet levde.")
    capsys.readouterr()
    trade.ask([])                                                 # listar bara obesvarade
    out = capsys.readouterr().out
    assert "[2]" in out and "[1]" not in out
    q1 = talk_block()["questions"][0]
    assert q1["a"] == "Stoppet låg kvar och ryktet levde." and q1["answered"]
    assert talk_block()["thoughts"]["wish"] == "c"


def test_ask_haller_listan_kort_men_tappar_inga_oppna():
    for i in range(12):
        trade.ask([f"Fråga {i}"])
        if i != 0:
            trade.answer(i + 1, "svar")                           # fråga 1 förblir obesvarad
    qs = talk_block()["questions"]
    assert len(qs) == trade.TALK_KEEP and qs[0]["id"] == 1 and not qs[0].get("a") and qs[-1]["id"] == 12


@pytest.mark.parametrize("call, msg", [
    (lambda: trade.think(["bara", "två"]), "tre texter"),
    (lambda: trade.think(["a", " ", "c"]), "Tom text"),
    (lambda: trade.think(["a", "x" * 241, "c"]), "För lång"),
    (lambda: trade.ask(["x" * 201]), "För lång"),
    (lambda: trade.answer("99", "svar"), "Hittade ingen fråga"),
    (lambda: [trade.ask([f"q{i}"]) for i in range(6)], "obesvarade"),
])
def test_talk_stoppas(call, msg):
    with pytest.raises(SystemExit, match=msg):
        call()


def test_ask_vacker_boten_direkt_och_skriver_ut_svaret(monkeypatch, capsys):
    from bot import wake
    seen = []

    def fake(qid, question, wait=None):
        seen.append((qid, question))
        trade.answer(qid, "TSLA +9 % i minin, behåller på fusionsryktet.")     # det den väckta boten gör
        return "klar"
    monkeypatch.setattr(wake, "ask_now", fake)
    trade.ask(["Vad tycker du om Tesla?"], now=True)
    assert seen == [(1, "Vad tycker du om Tesla?")] and "Svar: TSLA +9 %" in capsys.readouterr().out
    trade.ask(["--later", "En till"], now=True)                                 # --later väcker inte
    assert len(seen) == 1 and "väntar på nästa runda" in capsys.readouterr().out


def test_ask_ligger_kvar_nar_vackningen_misslyckas(monkeypatch, capsys):
    from bot import wake

    def fail(qid, question, wait=None):
        raise wake.WakeFailed("Not logged in")
    monkeypatch.setattr(wake, "ask_now", fail)
    trade.ask(["Hur går det?"], now=True)
    assert "ligger kvar till nästa runda" in capsys.readouterr().out
    assert talk_block()["questions"][0]["q"] == "Hur går det?" and "a" not in talk_block()["questions"][0]


def test_fragelaget_ger_inga_rad_och_kraver_svar():
    from bot import wake
    p = wake.ASK_PROMPT.format(qid=7, question="Vad tycker du om Tesla?")
    assert "trade.py answer 7" in p and "Vad tycker du om Tesla?" in p and "aldrig råd" in p and "FRÅGELÄGE" in p


def test_kopordern_visar_avgifter_tur_och_retur(latest, capsys):
    latest({"NVDA": 150.0, "BOL.ST": 480.0}, usd=10.0)
    trade.buy("NVDA", 1, "[styrka] test")            # 1 USD minimicourtage + 0,25 % växling åt varje håll på 1 500 kr
    assert "tur och retur ca 1,9 %" in capsys.readouterr().out
    trade.buy("BOL.ST", 5, "[styrka] test")          # 0,25 % courtage åt varje håll + slippage
    assert "tur och retur ca 0,6 %" in capsys.readouterr().out
    assert trade.round_trip("US", 1000.0, 10.0) == pytest.approx(0.011)   # över 400 USD: 0,25 % + 0,25 % åt varje håll + slippage

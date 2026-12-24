"""Substansvärde och rabatt för investmentbolag (bot/nav.py): läsningen av pressmeddelanden, historiken och q.py nav."""
import json
from datetime import date, datetime

from bot import config as C, nav as NAV

PUB = date(2026, 12, 3)


def test_laser_vardet_per_aktie_med_datum_ur_meningen():
    assert NAV.parse("Substansvärdet den 30 november 2026", "Den 30 november 2026 var substansvärdet 513 kronor per aktie.", PUB) \
        == [("2026-11-30", 513.0)]
    # totalen i miljarder är inte värdet per aktie
    assert NAV.parse("Investor: Delårsredogörelse januari-september 2026",
                     "Det justerade substansvärdet uppgick till 1 258,0 mdr kr (411 kr per aktie) per den 30 september 2026.",
                     date(2026, 10, 16)) == [("2026-09-30", 411.0)]
    # datum i rubriken, i ISO-form
    assert NAV.parse("Svolders substansvärde 2026-12-18: 64 SEK per aktie", "", date(2026, 12, 21)) == [("2026-12-18", 64.0)]


def test_datum_utan_ar_och_ur_rubriken():
    # "per 30 november" får årtalet från publiceringen, och fjolårets jämförelsetal blir en egen äldre mätning
    got = NAV.parse("Creades substansvärde 1 januari – 30 november 2026",
                    "Creades substansvärde per 30 november uppgår till 94 kronor per aktie. "
                    "Den 31 december 2025 uppgick substansvärdet till 83 kronor per aktie.", PUB)
    assert got == [("2025-12-31", 83.0), ("2026-11-30", 94.0)]
    # inget datum i meningen: rubrikens sista datum gäller
    assert NAV.parse("Investment AB Öresund: Öresunds substansvärde 1 januari-30 november 2026",
                     "Substansvärdet[1] ökade med 18,7 procent till 131 kronor per aktie SIX Return Index steg", PUB) \
        == [("2026-11-30", 131.0)]
    # rapport utan månad i rubriken: kvartalet
    assert NAV.parse("VNV Global AB (publ) Delårsrapport avseende tredje kvartalet och niomånadersperioden 2026",
                     "– Substansvärde: 4,38 mdr SEK – Substansvärde per aktie: 34,20 SEK – Substansvärdesförändring", date(2026, 10, 27)) \
        == [("2026-09-30", 34.2)]


def test_tva_matningar_i_samma_rapport():
    got = NAV.parse("Delårsrapport januari - september 2026",
                    "Substansvärdet uppgick till 216 kronor per aktie vid periodens utgång jämfört med 216 kronor per aktie "
                    "vid ingången av året. Substansvärdet per den 2 november uppgick till 223 kronor per aktie.", date(2026, 11, 3))
    assert got == [("2026-09-30", 216.0), ("2026-11-02", 223.0)]


def test_forandringar_och_jamforelsetal_ar_inga_matningar():
    # "motsvarande 74 kronor per aktie" är en ökning, och talet efter "jämfört med" är fjolårets
    got = NAV.parse("Delårsrapport 1 januari – 30 september 2026",
                    "Substansvärdet den 30 september 2026 var 223,3 mdkr, eller 517 kronor per aktie. Under årets första nio "
                    "månader ökade substansvärdet med 17 procent, motsvarande 74 kronor per aktie.", date(2026, 10, 7))
    assert got == [("2026-09-30", 517.0)]
    assert NAV.parse("Lundbergs delårsrapport januari - september 2026",
                     "Substansvärdet efter uppskjuten skatt uppgick den 30 september 2026 till 163,4 mdkr (659 kronor per aktie) "
                     "jämfört med 145,5 mdkr (587 kronor per aktie) den 31 december 2025.", date(2026, 11, 24)) == [("2026-09-30", 659.0)]
    assert NAV.parse("Delårsrapport", "Substansvärdet per aktie ökade under kvartalet med 13 kronor per aktie.", PUB) == []
    # ett pressmeddelande utan datum som inte är en rapport ger ingenting
    assert NAV.parse("Bolaget säljer ett innehav", "Affären ökar substansvärdet till 120 kronor per aktie.", PUB) == []


def test_jamforelsetal_i_parentes():
    assert NAV.parse("AB Traction: Delårsrapport januari - september 2026",
                     "Resultat per aktie uppgick till 24,99 (2,63) kr Substansvärdet per aktie uppgick till 308 (281) kr/aktie "
                     "Substansvärdet per aktie ökade med 9 (1) procent", date(2026, 10, 19)) == [("2026-09-30", 308.0)]


def _feed(monkeypatch, items, closes):
    monkeypatch.setattr(NAV, "COMPANIES", {"INDU-C.ST": ("industrivarden", "Industrivärden")})
    monkeypatch.setattr(NAV, "_items", lambda slug, limit: items)
    monkeypatch.setattr(NAV, "_closes", lambda tickers: {"INDU-C.ST": closes})


def _item(day, nav, pub):
    return {"title": f"Substansvärdet den {day}", "text": f"Den {day} var substansvärdet {nav} kronor per aktie.", "pub": pub, "url": "https://mfn.se/a/x"}


def test_refresh_sparar_historik_med_kurs_och_rabatt(monkeypatch):
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01"), _item("31 oktober 2026", 509, "2026-11-02")],
          {"2026-10-30": 519.0, "2026-11-30": 528.5, "2026-12-22": 540.4})       # 31/10 är en lördag: fredagens kurs gäller
    now = datetime(2026, 12, 22, 20, 0, tzinfo=C.TZ)
    b = NAV.refresh(now=now)
    pts = b["companies"]["INDU-C.ST"]["points"]
    assert [(p["date"], p["nav"], p["price"], p["disc"]) for p in pts] == [("2026-10-31", 509.0, 519.0, 2.0), ("2026-11-30", 513.0, 528.5, 3.0)]
    s = NAV.status("INDU-C.ST")
    assert (s["nav"], s["then"], s["now"], s["n"]) == (513.0, 3.0, 5.3, 2)
    assert "substansvärde 513 kr (2026-11-30): +3,0 % då, +5,3 % mot kursen nu" in NAV.text(s)
    # inom sex timmar frågas MFN inte igen
    monkeypatch.setattr(NAV, "_items", lambda slug, limit: 1 / 0)
    assert NAV.refresh(now=now) == b


def test_orimligt_tal_mot_kursen_kastas_och_trasigt_flode_behaller_det_gamla(monkeypatch):
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01"), _item("31 oktober 2026", 74, "2026-11-02")],
          {"2026-10-30": 519.0, "2026-11-30": 528.5})
    b = NAV.refresh(force=True)
    assert [p["nav"] for p in b["companies"]["INDU-C.ST"]["points"]] == [513.0]     # 74 kr mot kursen 519 är felläst

    def broken(slug, limit):
        raise RuntimeError("MFN svarar inte")
    monkeypatch.setattr(NAV, "_items", broken)
    monkeypatch.setattr(NAV, "_closes", broken)
    b = NAV.refresh(force=True)
    assert [p["nav"] for p in b["companies"]["INDU-C.ST"]["points"]] == [513.0]


def test_rattelse_skriver_over_och_ny_matning_syns_i_oversikten(monkeypatch):
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01")], {"2026-11-30": 528.5})
    NAV.refresh(force=True)
    _feed(monkeypatch, [_item("30 november 2026", 515, "2026-12-02")], {"2026-11-30": 528.5})
    b = NAV.refresh(force=True)
    assert [(p["nav"], p["pub"]) for p in b["companies"]["INDU-C.ST"]["points"]] == [(515.0, "2026-12-02")]
    assert [s["ticker"] for s in NAV.recent(today=date(2026, 12, 3))] == ["INDU-C.ST"]
    assert NAV.recent(today=date(2026, 12, 20)) == []


def test_q_nav_visar_listan_och_ett_bolags_historik(monkeypatch, capsys, latest):
    import q
    latest({})
    q.nav()
    assert "Inga substansvärden hämtade än" in capsys.readouterr().out
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01"), _item("31 oktober 2026", 509, "2026-11-02")],
          {"2026-10-30": 519.0, "2026-11-30": 528.5})
    NAV.refresh(force=True)
    q.nav()
    out = capsys.readouterr().out
    assert "INDU-C  substansvärde 513 kr (2026-11-30): +3,0 % då" in out and "jämför ett bolag med sin egen historik" in out
    q.nav("indu-c")
    out = capsys.readouterr().out
    assert "2026-10-31  substans      509  kurs   519.00    +2,0 %" in out and "Källa: https://mfn.se/a/x" in out
    q.nav("VOLV-B")
    assert "Inget substansvärde för VOLV-B" in capsys.readouterr().out


def test_ticken_hamtar_substansvarden_utan_trigger(offline, monkeypatch):
    import tick
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01")], {"2026-11-30": 528.5})
    tick.main(force=True)
    assert json.loads(NAV.FILE.read_text(encoding="utf-8"))["companies"]["INDU-C.ST"]["points"][0]["nav"] == 513.0
    d = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert not [t for t in d["triggers"] if "ubstans" in json.dumps(t, ensure_ascii=False)]


# Fynden från granskningen 2026-12-24

def test_brutet_rakenskapsar_gissar_aldrig_ett_kalenderkvartal():
    # Svolders år går september–augusti: "Delårsrapport I" slutar 30 november, inte 30 september
    args = ("Svolders delårsrapport I 2025/2026", "Substansvärdet uppgick till 56,40 SEK per aktie.", date(2025, 12, 12))
    assert NAV.parse(*args) == [("2025-09-30", 56.4)]                  # så läses ett bolag med kalenderår
    assert NAV.parse(*args, quarters=False) == []
    assert "SVOL-B.ST" in NAV.OWN_YEAR
    # veckovärdet har datumet i rubriken och läses som förut
    assert NAV.parse("Svolders substansvärde 2026-12-18: 64 SEK per aktie", "", date(2026, 12, 21), quarters=False) == [("2026-12-18", 64.0)]


def test_manad_och_ar_i_lopande_text_ar_inget_matdatum():
    # "i januari 2026" hör till en investering, inte till substansvärdet: bokslutet gäller 31 december
    got = NAV.parse("Kinneviks bokslutskommuniké 2025",
                    "Vi slutförde investeringen i januari 2026) Finansiell ställning ■ Substansvärde om 35,9 Mdkr (130kr per aktie)",
                    date(2026, 2, 4))
    assert got == [("2025-12-31", 130.0)]
    # i rubriken gäller månad och år fortfarande
    assert NAV.parse("Delårsrapport januari-september 2026", "Substansvärdet var 360,0 kr per aktie.", date(2026, 11, 5)) == [("2026-09-30", 360.0)]


def test_arstal_limmas_inte_ihop_med_vardet():
    assert NAV.parse("Rapport", "Substansvärde per aktie 30 september 2026 216 kr per aktie.", date(2026, 10, 20)) == [("2026-09-30", 216.0)]


def test_andra_tal_per_aktie_i_samma_stycke_ar_inte_substansvardet():
    pub, title = date(2026, 10, 20), "Delårsrapport januari - september 2026"
    assert NAV.parse(title, "Substansvärdet steg 4 procent * Börskursen var 280 kronor per aktie", pub) == []
    assert NAV.parse(title, "Substansvärdet steg 4 procent och börskursen var 280 kronor per aktie", pub) == []
    assert NAV.parse(title, "Substansvärdet påverkades av utdelning på 150 kronor per aktie", pub) == []
    assert NAV.parse(title, "Substansvärdet minskade från 230 kr per aktie till 216 kr per aktie", pub) == []
    # listan med tankstreck: varje punkt läses för sig
    assert NAV.parse(title, "– Substansvärde: 4,38 mdr SEK – Substansvärde per aktie: 34,20 SEK – Resultat per aktie: 1,20 SEK", pub) \
        == [("2026-09-30", 34.2)]


def test_dott_flode_syns_i_halsan_och_provas_igen_efter_en_timme(monkeypatch):
    from bot import health
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01")], {"2026-11-30": 528.5})
    now = datetime(2026, 12, 22, 20, 0, tzinfo=C.TZ)
    NAV.refresh(now=now)
    assert health.problems() == []

    def broken(slug, limit):
        raise RuntimeError("MFN svarar inte")
    monkeypatch.setattr(NAV, "_items", broken)
    b = NAV.refresh(force=True, now=now)
    assert any(p.startswith("substansvärde (MFN): 1 av 1 anrop misslyckades") for p in health.problems())
    assert b["companies"]["INDU-C.ST"]["points"][0]["nav"] == 513.0
    calls = []
    monkeypatch.setattr(NAV, "_items", lambda slug, limit: calls.append(slug) or [])
    NAV.refresh(now=now.replace(hour=20, minute=30))                     # för tidigt
    assert calls == []
    NAV.refresh(now=now.replace(hour=21, minute=5))                      # en timme senare, inte sex
    assert calls == ["industrivarden"]


def test_dagens_matning_far_kurs_forst_nar_dagen_ar_stangd(monkeypatch):
    _feed(monkeypatch, [_item("22 december 2026", 520, "2026-12-22")], {"2026-12-21": 538.0, "2026-12-22": 541.0})
    b = NAV.refresh(force=True, now=datetime(2026, 12, 22, 11, 0, tzinfo=C.TZ))
    assert "price" not in b["companies"]["INDU-C.ST"]["points"][0]       # dagens stapel är inte en stängning
    assert NAV.status("INDU-C.ST") == {}
    b = NAV.refresh(force=True, now=datetime(2026, 12, 23, 9, 0, tzinfo=C.TZ))
    assert b["companies"]["INDU-C.ST"]["points"][0]["price"] == 541.0


def test_matning_aldre_an_kurshistoriken_sparas_inte(monkeypatch):
    _feed(monkeypatch, [_item("30 november 2026", 513, "2026-12-01"), _item("30 november 2020", 300, "2020-12-01")], {"2026-11-30": 528.5})
    b = NAV.refresh(force=True)
    assert [p["date"] for p in b["companies"]["INDU-C.ST"]["points"]] == ["2026-11-30"]


def test_motsvarande_efter_ett_belopp_ar_vardet_men_efter_procent_en_forandring():
    pub = date(2026, 4, 24)
    assert NAV.parse("Flat Capitals delårsrapport januari-mars 2026",
                     "Substansvärdet uppgick till 3 659 535 tSEK, motsvarande 7,35 SEK per aktie vilket innebär en minskning.", pub) \
        == [("2026-03-31", 7.35)]
    assert NAV.parse("Delårsrapport januari-mars 2026", "Under kvartalet ökade substansvärdet med 17 procent, motsvarande 74 kronor per aktie.", pub) == []
    assert NAV.parse("Delårsrapport januari-mars 2026",
                     "Nedskrivningen innebär en negativ påverkan på substansvärde om 226,4 MSEK, motsvarande cirka 0,30 SEK per aktie.", pub) == []


def test_jamforelsedatum_i_parentes_ar_inte_matdatumet():
    # Öresund: fjolårets värde och datum står i parentes mellan dagens datum och talet
    got = NAV.parse("Investment AB Öresund: Delårsrapport 1 januari-30 september 2026",
                    "Koncernens substansvärde uppgick den 30 september 2026 till 5.956 Mkr (5.284 Mkr den 31 december 2025) "
                    "motsvarande 131 kronor per aktie[4], vilket är en ökning.", date(2026, 10, 9))
    assert got == [("2026-09-30", 131.0)]
    got = NAV.parse("Investment AB Öresund: Delårsrapport 1 januari-30 september 2026",
                    "Delårsperioden 1 januari-30 september 2026 * Substansvärdet ökade med 15,6 procent och uppgick till 5.956 Mkr "
                    "motsvarande 131 kronor per aktie", date(2026, 10, 9))
    assert got == [("2026-09-30", 131.0)]


def test_rattat_datum_samma_dag_tar_bort_den_felaktiga_punkten(monkeypatch):
    # Svolder 2025-11-17: först "2025-10-14: 57 SEK", sedan samma dag "... ska vara per 2025-11-14"
    wrong = {"title": "Svolders substansvärde 2025-10-14: 57 SEK per aktie", "text": "", "pub": "2025-11-17", "url": "https://mfn.se/a/fel"}
    right = {"title": "Svolders substansvärde 2025-10-14: 57 SEK per aktie ska vara per 2025-11-14", "pub": "2025-11-17",
             "text": "Svolders substansvärde 2025-11-14 uppgick till 57 SEK per aktie.", "url": "https://mfn.se/a/ratt"}
    _feed(monkeypatch, [right, wrong], {"2025-10-14": 60.0, "2025-11-14": 58.0})
    b = NAV.refresh(force=True)
    assert [(p["date"], p["nav"]) for p in b["companies"]["INDU-C.ST"]["points"]] == [("2025-11-14", 57.0)]
    # två mätningar i samma rapport (samma adress) står kvar även om värdet råkar vara lika
    rep = {"title": "Delårsrapport januari - september 2026", "pub": "2026-11-03", "url": "https://mfn.se/a/rapport",
           "text": "Substansvärdet uppgick till 216 kronor per aktie vid periodens utgång. Substansvärdet per den 2 november uppgick till 216 kronor per aktie."}
    _feed(monkeypatch, [rep], {"2026-09-30": 202.0, "2026-11-02": 219.0})
    b = NAV.refresh(force=True)
    assert [p["date"] for p in b["companies"]["INDU-C.ST"]["points"]][-2:] == ["2026-09-30", "2026-11-02"]

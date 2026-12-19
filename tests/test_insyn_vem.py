"""Insynsdata, svepet 2026-12-19: samma post triggar bara första dagen, reviderade poster räknas inte, triggern säger
vem som köpt (personen själv eller en närstående), kandidaternas insynsköp sparas, och historik per person."""
import json
from datetime import date, timedelta

import q
import tick
from bot import config as C, data as D, discover, store

HEAD = ("Publiceringsdatum;Emittent;LEI-kod;Anmälningsskyldig;Person i ledande ställning;Befattning;Närstående;Korrigering;"
        "Beskrivning av korrigering;Är förstagångsrapportering;Är kopplad till aktieprogram;Karaktär;Instrumenttyp;"
        "Instrumentnamn;ISIN;Transaktionsdatum;Volym;Volymsenhet;Pris;Valuta;Handelsplats;Status;")


def fi_csv(*lines):
    """FI:s export: UTF-16, semikolon, decimalkomma och hårda blanksteg i befattningen."""
    return ("\n".join((HEAD,) + lines) + "\n").encode("utf-16")


def fi_line(when, issuer, reporter, person, related, typ, vol, price, status="Aktuell", role="Styrelseledamot"):
    return (f"{when};{issuer};LEI;{reporter};{person};{role};{'Ja' if related else ''};;;;;{typ};Aktie;{issuer};SE0;"
            f"{when[:10]} 00:00:00;{vol},0;Antal;{price};SEK;NASDAQ STOCKHOLM AB;{status};")


def _row(person, price, volume=10_000, ticker="EQT.ST", typ="Förvärv", day=None, reporter="", status="Aktuell", role="Styrelseledamot"):
    return {"ticker": ticker, "person": person, "role": role, "type": typ, "currency": "SEK", "volume": volume,
            "price": price, "value": round(volume * price), "status": status, "reporter": reporter,
            "published": f"{day or date.today().isoformat()} 09:30:00", "issuer": "Testbolaget AB"}


def _insider_triggers():
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    return [t for t in trig if t["why"].startswith("insynsköp")]


def test_fi_csv_ger_narstaende_och_ren_befattning():
    rows = D.parse_insider(fi_csv(
        fi_line("2026-12-14 12:12:24", "EQT AB", "Investor Aktiebolag", "Marcus Wallenberg", True, "Förvärv", 10000, "285,10"),
        fi_line("2026-12-17 17:59:18", "Securitas AB", "Jorge Couto", "Jorge Couto", False, "Förvärv", 28000, "161,68",
                role="Annan\xa0ledande\xa0befattningshavare")))
    assert [(r["person"], r["reporter"], r["value"]) for r in rows] == [
        ("Marcus Wallenberg", "Investor Aktiebolag", 2_851_000), ("Jorge Couto", "", 4_527_040)]
    assert rows[1]["role"] == "Annan ledande befattningshavare"


def test_reviderad_post_raknas_inte_och_tas_bort():
    # SECU-B 17/12: förvärvet rättades till en avyttring. FI märker den gamla posten "Reviderad".
    buy = _row("Jorge Couto", 161.68, volume=28_000, ticker="SECU-B.ST")
    assert D.insider_net_buys([buy])[0]["value"] == 4_527_040
    store.put_insider([buy])
    fixed = [{**buy, "status": "Reviderad"}, {**buy, "type": "Avyttring", "published": buy["published"][:10] + " 19:26:13"}]
    assert D.insider_net_buys(fixed) == []
    store.put_insider(fixed)
    assert [r["type"] for r in store.recent_insider(7)] == ["Avyttring"]


def test_triggern_sager_vem_och_via_narstaende(offline, monkeypatch):
    offline["EQT.ST"] = 288.0
    monkeypatch.setitem(C.WATCHLIST, "EQT.ST", ["eqt"])
    monkeypatch.setattr(tick, "load_insider", lambda: [
        _row("Marcus Wallenberg", 288.0, volume=400_000, reporter="Investor Aktiebolag"),
        _row("Anna Egen", 288.0, volume=3_000, role="Annan medlem i bolagets administrations-, lednings- eller kontrollorgan")])
    tick.main(force=True)
    whys = {t["why"]: t.get("strong") for t in _insider_triggers()}
    assert whys == {
        "insynsköp 115 200 000 SEK netto av Marcus Wallenberg (Styrelseledamot), via närstående Investor Aktiebolag": True,
        "insynsköp 864 000 SEK netto av Anna Egen (Annan medlem i bolagets administrations-, lednings- eller kontrollorgan)": False}
    # delvis själv, delvis via bolag: en rad, och det syns
    [e] = D.insider_net_buys([_row("A", 100.0), _row("A", 100.0, reporter="Bolaget AB")])
    assert D.insider_who(e) == "A (Styrelseledamot), delvis via närstående Bolaget AB"


def test_samma_insynspost_triggar_bara_forsta_dagen(offline, monkeypatch):
    # EQT 14–16/12: FI:s hämtning täcker tre dagar, så samma köp gav en stark trigger tre morgnar i rad
    offline["EQT.ST"] = 288.0
    monkeypatch.setitem(C.WATCHLIST, "EQT.ST", ["eqt"])
    yday = (date.today() - timedelta(days=1)).isoformat()
    rows = [_row("Marcus Wallenberg", 288.0, volume=400_000, day=yday)]
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    tick.main(force=True)
    assert len(_insider_triggers()) == 1
    tick.main(force=True)                                   # samma dag: står kvar i läget, loggas inte en gång till
    assert len(_insider_triggers()) == 1
    with store.connect() as con:                            # som om första ticken gick igår
        con.execute("UPDATE events SET date=?, ts=? WHERE type='insyn'", (yday, yday + " 12:16"))
    tick.main(force=True)
    assert _insider_triggers() == []
    rows.append(_row("Marcus Wallenberg", 290.0, volume=10_000))       # personen köper mer: nytt belopp, ny trigger
    tick.main(force=True)
    assert [t["why"][:28] for t in _insider_triggers()] == ["insynsköp 118 100 000 SEK ne"]


def test_kandidatens_insynskop_sparas_med_person(monkeypatch):
    # IPCO 17/12: kandidatlistan visade 5,4 MSEK men tabellen insider hade ingen post
    raw = [{**_row("William Lundin", 239.6, volume=22_700, role="Verkställande direktör (VD)"), "issuer": "INTERNATIONAL PETROLEUM CORPORATION"}]
    for r in raw:
        del r["ticker"]
    monkeypatch.setattr(D, "fetch_insider", lambda days_back=2: raw)
    monkeypatch.setattr(discover.yf, "Search", lambda *a, **k: type("S", (), {"quotes": [{"symbol": "IPCO.ST", "exchange": "STO"}]})())
    monkeypatch.setattr(discover.W, "check", lambda t: None)
    [c] = discover.insider_unwatched()
    assert c["ticker"] == "IPCO.ST" and c["people"] == [{"who": "William Lundin (Verkställande direktör (VD))", "kr": 5_438_920}]
    saved = store.recent_insider(7, "IPCO.ST")
    assert [(r["person"], r["value"]) for r in saved] == [("William Lundin", 5_438_920)]
    assert "William Lundin" in q.insider_lines(saved)[0]


def test_kluster_raknar_inte_kandidaternas_poster(offline, monkeypatch):
    monkeypatch.setattr(tick, "load_insider", lambda: [])
    store.put_insider([_row(p, 100.0 + i, ticker="IPCO.ST") for i, p in enumerate("ABC")])
    tick.main(force=True)
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    assert not [t for t in trig if t["why"].startswith("insynskluster")]


def test_insynshistorik_per_person(monkeypatch, capsys):
    lines = [fi_line(f"{y}-12-0{i + 1} 10:00:00", "EQT AB", "Investor Aktiebolag", "Marcus Wallenberg", True, "Förvärv", 1000, "250,00")
             for i, y in enumerate((2026, 2025, 2024))]
    lines.append(fi_line("2025-05-02 10:00:00", "SAAB AB", "Marcus Wallenberg", "Marcus Wallenberg", False, "Avyttring", 500, "400,00"))
    lines.append(fi_line("2025-05-02 09:00:00", "SAAB AB", "Marcus Wallenberg", "Marcus Wallenberg", False, "Förvärv", 500, "400,00", status="Reviderad"))

    class R:
        content = fi_csv(*lines)

        def raise_for_status(self):
            pass
    seen = {}
    monkeypatch.setattr(D.requests, "get", lambda url, **k: seen.update(k["params"]) or R())
    q.insyn("Marcus Wallenberg")
    out = capsys.readouterr().out
    assert seen["PersonILedandeStällningNamn"] == "Marcus Wallenberg"
    assert "4 poster 2024-12-03 till 2026-12-01" in out                   # den reviderade räknas inte
    assert "månad 12: 2024, 2025, 2026" in out and "via närstående Investor Aktiebolag" in out
    assert "2025 SAAB AB" in out and "sälj       200 000" in out

"""Kandidater utanför bevakningslistan: egna platser per börs, volym mot tid på dagen, tät sökning när börsen
är öppen, och extrema rörelser som blir triggers på prov. Bakgrunden: Yubico +22,7 % den 3 december 2026, som
boten såg först efter stängning."""
import json
from datetime import datetime, timedelta

import pytest

from bot import config as C, discover, edge, hours, store, watchlist as W


def quote(sym, chg, vol, avg=1_000_000, px=200.0, cap=20e9, exch="NMS"):
    return {"symbol": sym, "shortName": sym.split(".")[0].title() + " AB", "regularMarketPrice": px,
            "regularMarketChangePercent": chg, "regularMarketVolume": vol, "averageDailyVolume3Month": avg,
            "marketCap": cap, "exchange": exch}


@pytest.fixture
def yahoo(monkeypatch):
    """Falsk screener: `q["SE"]` och `q["US"]` är det Yahoo svarar. Räknar anropen per börs."""
    q = {"SE": [], "US": [], "calls": {"SE": 0, "US": 0}}

    def screen(query, **k):
        m = "US" if isinstance(query, str) else "SE"
        q["calls"][m] += 1
        return {"quotes": q[m]}
    monkeypatch.setattr(discover.yf, "screen", screen)
    monkeypatch.setattr(discover, "insider_unwatched", lambda: [])
    monkeypatch.setattr(W, "check", lambda t: {"market": C.market_of(t), "turnover": 100e6, "last": 10.0})
    monkeypatch.setattr(hours, "session_fraction", lambda m, t=None: 0.1)
    monkeypatch.setattr(discover, "today_bars", lambda tickers: {})         # inga staplar: screenerns kvot gäller
    return q


def test_usa_tranger_inte_ut_stockholm(yahoo):
    """Gårdagens färdiga rörelser i USA (full volym) låg förut före allt i Stockholm på förmiddagen."""
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000)]
    yahoo["US"] = [quote(f"US{i}", 30 - i, 4_000_000) for i in range(25)]
    d = discover.run(open_mkts=["SE"])
    cands = d["candidates"]
    assert cands[0]["ticker"] == "YUBICO.ST" and cands[0]["live"]
    us = [c for c in cands if c["market"] == "US"]
    assert len(us) == C.CAND_SLOTS and not any(c["live"] for c in us)


def test_volymen_jamfors_med_tid_pa_dagen(yahoo):
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000)]
    yahoo["US"] = [quote("PANW", 15.0, 2_500_000)]
    by = {c["ticker"]: c for c in discover.run(open_mkts=["SE"], bench_chg={"SE": 0.007})["candidates"]}
    assert by["YUBICO.ST"]["vol_ratio"] == 2.5          # en fjärdedel av en normal dag, när en tiondel av dagen gått
    assert by["YUBICO.ST"]["rel"] == pytest.approx(0.11)
    assert by["PANW"]["vol_ratio"] == 2.5 and by["PANW"]["rel"] == 0.15     # stängd börs: hel dag, inget index


def test_sessionsandel():
    d = datetime(2026, 12, 3, tzinfo=C.TZ)
    assert hours.session_fraction("SE", d.replace(hour=8)) == 0.0
    assert hours.session_fraction("SE", d.replace(hour=9, minute=30)) == pytest.approx(30 / 505)
    assert hours.session_fraction("SE", d.replace(hour=20)) == 1.0
    assert hours.session_fraction("SE", datetime(2026, 12, 5, 12, tzinfo=C.TZ)) == 1.0     # lördag


def _age(part, minutes):
    d = json.loads(discover.OUT.read_text(encoding="utf-8"))
    d["parts"][part]["ts"] = (datetime.now(C.TZ) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    discover.OUT.write_text(json.dumps(d), encoding="utf-8")


def test_oppen_bors_soks_om_varje_tick_och_stangd_var_tredje_timme(yahoo):
    yahoo["SE"], yahoo["US"] = [quote("YUBICO.ST", 11.7, 250_000)], [quote("PANW", 15.0, 2_500_000)]
    discover.run(open_mkts=["SE"])
    n = dict(yahoo["calls"])
    assert discover.run(open_mkts=["SE"])["fresh"] == []            # nyss sökt
    assert yahoo["calls"] == n
    _age("SE", 15)
    _age("US", 15)
    assert discover.run(open_mkts=["SE"])["fresh"] == ["SE"]        # nästa tick: bara den öppna börsen
    assert yahoo["calls"]["US"] == n["US"]
    _age("US", 181)
    assert discover.run(open_mkts=["SE"])["fresh"] == ["US"]
    assert discover.run(open_mkts=["SE", "US"])["fresh"] == ["US"]  # USA öppnade: söks om direkt
    assert discover.run(open_mkts=[])["fresh"] == ["SE", "US"]      # och en gång till vid stängning


def test_tomt_svar_fran_yahoo_skriver_inte_over(yahoo):
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000)]
    discover.run(open_mkts=["SE"])
    yahoo["SE"] = []
    _age("SE", 15)
    d = discover.run(open_mkts=["SE"])
    assert d["fresh"] == [] and d["candidates"][0]["ticker"] == "YUBICO.ST"


def test_extrem_kandidat_blir_trigger_och_bevakas_pa_prov(yahoo):
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000), quote("LUGN.ST", 3.0, 250_000), quote("TUNN.ST", 12.0, 100_000)]
    trig = discover.promote(discover.run(open_mkts=["SE"], bench_chg={"SE": 0.007}))
    assert [t["ticker"] for t in trig] == ["YUBICO.ST"]             # LUGN rör sig för lite, TUNN har för låg volym
    t = trig[0]
    assert t["strong"] and t["price"] == 200.0 and "bevakas på prov" in t["why"]
    assert edge.event_type(t["why"]) == "kandidat"
    added = W.load()["added"]["YUBICO.ST"]
    assert added["auto"] and added["words"] == ["yubico"]
    # nu är den bevakad: nästa sökning ger varken kandidat eller ny trigger
    _age("SE", 15)
    d = discover.run(open_mkts=["SE"])
    assert "YUBICO.ST" not in [c["ticker"] for c in d["candidates"]] and discover.promote(d) == []


def test_bara_farska_rader_pa_oppen_bors_blir_triggers(yahoo):
    yahoo["SE"], yahoo["US"] = [quote("YUBICO.ST", 11.7, 250_000)], [quote("PANW", 15.0, 9_000_000)]
    d = discover.run(open_mkts=["SE"])
    assert [t["ticker"] for t in discover.promote({**d, "fresh": []})] == []    # samma rader som förra ticken
    assert [t["ticker"] for t in discover.promote(d)] == ["YUBICO.ST"]         # PANW: börsen är stängd


def test_hogst_tva_pa_prov_per_dag(yahoo):
    yahoo["SE"] = [quote(f"BOLAG{i}.ST", 12.0 + i, 400_000) for i in range(3)]
    trig = discover.promote(discover.run(open_mkts=["SE"]))
    assert len(trig) == 3 and len(W.load()["added"]) == C.CAND_AUTO_PER_DAY == 2
    assert [t["strong"] for t in trig] == [True, True, False]       # den tredje loggas men väcker ingen runda
    assert "ej tillagd" in trig[2]["why"]


def test_exakt_volym_ur_staplarna_avgor(yahoo, monkeypatch):
    """Screenern antar jämn handel över dagen, så kvoten blir för hög strax efter öppning. Staplarna avgör."""
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000), quote("OPPNING.ST", 12.0, 250_000)]
    monkeypatch.setattr(discover, "today_bars", lambda tickers: {"YUBICO.ST": {"live": True, "last": 200.0, "vol_ratio": 4.7},
                                                                 "OPPNING.ST": {"live": True, "last": 200.0, "vol_ratio": 1.2}})
    trig = discover.promote(discover.run(open_mkts=["SE"]))
    assert [t["ticker"] for t in trig] == ["YUBICO.ST"] and "4.7x volym" in trig[0]["why"]


def test_exakt_volym_raknas_som_for_bevakade_aktier(monkeypatch):
    import pandas as pd
    from bot import data as D
    idx = pd.date_range(end=datetime.now(C.TZ).replace(hour=10, minute=0, second=0, microsecond=0), periods=3 * 96, freq="15min")
    df = pd.DataFrame({"Close": 100.0, "High": 100.0, "Low": 100.0, "Volume": 1000.0}, index=idx)
    df.loc[df.index.date == idx[-1].date(), "Volume"] = 3000.0
    monkeypatch.setattr(D, "fetch_bars", lambda tickers, *a, **k: {t: df for t in tickers})
    assert discover.exact_volume(["YUBICO.ST"]) == {"YUBICO.ST": 3.0}
    assert discover.exact_volume([]) == {}


def test_gammal_eller_fel_kurs_blir_ingen_kandidat(yahoo, monkeypatch):
    """BLUE.ST 7–11 december 2026: screenern visade 78,50 kr och −10 % på 4x volym varje morgon, aktien stod i 1,15."""
    tz = C.MARKETS["SE"]["tz"]
    today = datetime.now(tz).replace(hour=10, minute=0, second=0, microsecond=0)
    old = quote("BLUE.ST", -10.0, 400_000, px=78.5) | {"regularMarketTime": (today - timedelta(days=9)).timestamp()}
    new = quote("YUBICO.ST", 11.7, 250_000) | {"regularMarketTime": today.timestamp()}
    assert not discover.quote_day_ok(old, "SE", live=True) and not discover.quote_day_ok(old, "SE", live=False)
    assert discover.quote_day_ok(new, "SE", live=True)
    # stängd börs: fredagens kurs gäller på måndag morgon
    monday = datetime(2026, 12, 14, 8, 0, tzinfo=tz)
    friday = {"regularMarketTime": datetime(2026, 12, 11, 17, 29, tzinfo=tz).timestamp()}
    assert discover.quote_day_ok(friday, "SE", live=False, now=monday) and not discover.quote_day_ok(friday, "SE", live=True, now=monday)
    yahoo["SE"] = [old, new]
    assert [c["ticker"] for c in discover.run(open_mkts=["SE"])["candidates"]] == ["YUBICO.ST"]
    # utan tidsstämpel: aktiens egna staplar avgör. Fel kurs eller ingen handel idag ger ingen trigger
    yahoo["SE"] = [quote("BLUE.ST", -10.0, 400_000, px=78.5), quote("STILLA.ST", 12.0, 250_000), quote("YUBICO.ST", 11.7, 250_000)]
    monkeypatch.setattr(discover, "today_bars", lambda tickers: {"BLUE.ST": {"live": True, "last": 1.15, "vol_ratio": 4.1},
                                                                 "STILLA.ST": {"live": False, "last": 200.0, "vol_ratio": None},
                                                                 "YUBICO.ST": {"live": True, "last": 203.0, "vol_ratio": 3.0}})
    assert [t["ticker"] for t in discover.promote(discover.run(force=True, open_mkts=["SE"]))] == ["YUBICO.ST"]


def test_sokord_ur_bolagsnamnet():
    assert discover.words_for("Yubico AB", "YUBICO.ST") == ["yubico"]
    assert discover.words_for("Palo Alto Networks, Inc.", "PANW") == ["palo alto networks"]
    assert discover.words_for("AB", "ABC-B.ST") == ["abc"]
    assert discover.words_for("Aktiebolaget SKF", "SKF-B.ST") == ["skf"]            # som FI skriver namnen
    assert discover.words_for("Telefonaktiebolaget LM Ericsson", "ERIC-B.ST") == ["ericsson"]
    assert discover.words_for("Investment AB Latour (publ)", "LATO-B.ST") == ["investment ab latour", "latour"]


def test_pa_prov_utan_handelser_foreslas_for_borttag(yahoo):
    W.add("YUBICO.ST", ["yubico"], "på prov", auto=True)
    W.add("SNDK", ["sandisk"], "rundans val")
    d = W.load()
    for t in d["added"]:
        d["added"][t]["added"] = (datetime.now(C.TZ) - timedelta(days=6)).isoformat()
    W._save(d)
    stale = discover.stale_added()
    assert [s["ticker"] for s in stale] == ["YUBICO.ST"] and "på prov" in stale[0]["why"]


def test_ticken_loggar_kandidaten_som_handelse(offline, open_markets, yahoo, monkeypatch):
    import tick
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000)]
    monkeypatch.setattr(discover, "run", lambda *a, **k: REAL_RUN(*a, **k))
    tick.main(force=True)
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    mine = [t for t in latest["triggers"] if t["ticker"] == "YUBICO.ST"]
    assert len(mine) == 1 and mine[0]["strong"] and "price" not in mine[0]
    with store.connect() as db:
        rows = db.execute("SELECT type, price, strong FROM events WHERE ticker='YUBICO.ST'").fetchall()
    assert [tuple(r) for r in rows] == [("kandidat", 200.0, 1)]
    assert "YUBICO.ST" in W.current()


REAL_RUN = discover.run


def test_lagesraden_visar_varje_bors_for_sig(yahoo):
    import q
    yahoo["SE"] = [quote("YUBICO.ST", 11.7, 250_000)]
    yahoo["US"] = [quote(f"US{i}", 30 - i, 4_000_000) for i in range(5)]
    line = q.cand_line(discover.run(open_mkts=["SE"])["candidates"])
    assert line.startswith("Stockholm: YUBICO") and "New York (stängd): US0" in line and "US3" not in line

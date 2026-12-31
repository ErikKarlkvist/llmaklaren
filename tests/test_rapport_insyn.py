"""Montys önskelista 2026-12-29: listan över rapportutfall, insynsköp efter en stark rapport och interna insynsaffärer."""
import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

import q
import tick
from bot import config as C, data as D, discover, edge as E, extras as X, store
from conftest import write_latest

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=C.TZ)
SOLD = "Stig Säljare"


def _row(person, volume=10_000, price=100.0, ticker="RUSTA.ST", typ="Förvärv", day="2026-12-17", traded="", reporter="", status="Aktuell"):
    return {"ticker": ticker, "issuer": "Testbolaget AB", "person": person, "role": "VD", "type": typ, "currency": "SEK",
            "volume": volume, "price": price, "value": round(volume * price), "status": status, "reporter": reporter,
            "published": f"{day} 14:00:00", **({"traded": traded} if traded else {})}


def _net(*rows, prices=None):
    return D.insider_net_buys(D.insider_clean(list(rows), prices or {}, {}))


def _eps(day="2026-12-08", surprise=15.42, **k):
    return {"last": {"date": day, "est": 0.81, "actual": 0.93, "surprise": surprise, **k}, "hist": [], "next": None, "new": None,
            "fetched": "2026-12-29T08:00:00+01:00"}


def _triggers(prefix):
    trig = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"]
    return [t for t in trig if t["why"].startswith(prefix)]


# --- rapportutfall -------------------------------------------------------------------------------------------

def _frame(when, est, act):
    return pd.DataFrame({"EPS Estimate": [est], "Reported EPS": [act], "Surprise(%)": [float("nan")]},
                        index=pd.DatetimeIndex([pd.Timestamp(when, tz="America/New_York")]))


def test_bolag_som_just_lagts_pa_listan_ger_ett_utfall(monkeypatch):
    # Jabil rapporterade före öppning 16/12 och lades på bevakning 15:33 samma dag: utfallet räknades aldrig som nytt
    now = datetime(2026, 12, 16, 15, 46, tzinfo=C.TZ)
    frames = {"NVDA": _frame("2026-11-17 16:00", 2.48, 2.68), "JBL": _frame("2026-12-16 07:00", 4.05, 4.96),
              "OLD": _frame("2026-12-01 07:00", 1.0, 2.0)}
    monkeypatch.setattr(X, "_eps_frame", frames.get)
    monkeypatch.setattr(C, "WATCHLIST", {"NVDA": ["nvidia"]})
    X.eps_results(now - timedelta(hours=1))
    monkeypatch.setattr(C, "WATCHLIST", {"NVDA": ["nvidia"], "JBL": ["jabil"], "OLD": ["old"]})
    trig = X.eps_triggers(X.eps_results(now), now=now)
    assert [t["ticker"] for t in trig] == ["JBL"]                    # en gammal rapport är fortfarande ingen nyhet
    assert trig[0]["why"].startswith("rapportutfall 2026-12-16: EPS 4,96 mot väntat 4,05")
    assert X.eps_triggers(X.eps_results(now + timedelta(days=1)), now=now + timedelta(days=1)) == []


def test_rapport_efter_stangning_marks():
    [r] = X.eps_rows(_frame("2026-12-14 16:00", 1.89, 2.04), "US")
    assert r["after"] is True
    assert "after" not in X.eps_rows(_frame("2026-12-16 07:00", 4.05, 4.96), "US")[0]
    assert "after" not in X.eps_rows(_frame("2026-12-08 01:00", 0.81, 0.93), "SE")[0]


def test_rorelsen_raknas_fran_sista_kursen_fore_rapporten():
    rows = [("2026-12-11 21:45", 100.0, 0.0), ("2026-12-14 08:45", 102.0, 0.0), ("2026-12-14 16:00", 104.0, 0.02),
            ("2026-12-14 21:45", 105.0, 0.03), ("2026-12-15 08:45", 106.0, 0.04), ("2026-12-15 16:00", 120.0, 0.13)]
    r = {"date": "2026-12-14"}
    assert X.move_since(rows, r, "US", 127.5, NOW) == {"move": pytest.approx(0.25), "base": "2026-12-11"}      # morgonsynken 14/12
    assert X.move_since(rows, {**r, "after": True}, "US", 127.2, NOW) == {"move": pytest.approx(0.2), "base": "2026-12-14"}
    # på bevakning först samma dag: gårdagens stängning räknas ut ur dagens rörelse
    late = [("2026-12-16 15:46", 118.0, 0.18), ("2026-12-16 21:45", 120.0, 0.20)]
    assert X.move_since(late, {"date": "2026-12-16"}, "US", 125.0, NOW) == {"move": pytest.approx(0.25), "base": "2026-12-15"}
    # inga kurser kring rapporten, eller börsen har inte öppnat sedan dess
    assert X.move_since([("2026-12-22 16:00", 9.0, 0.0)], {"date": "2026-12-16"}, "US", 9.0, NOW) is None
    assert X.move_since(rows, {**r, "after": True}, "US", 105.0, datetime(2026, 12, 15, 9, 0, tzinfo=C.TZ)) is None


def test_listan_over_utfall(monkeypatch, capsys):
    write_latest({"JBL": 250.0, "GME": 18.0, "NVDA": 100.0, "RUSTA.ST": 110.0})
    X.EPS.write_text(json.dumps({"GME": _eps("2026-12-08", -9.09), "RUSTA.ST": _eps("2026-12-08", 15.42), "JBL": _eps("2026-12-16", 22.35),
                                 "ABB.ST": _eps("2026-12-10", None), "NVDA": _eps("2026-11-17", 8.28),
                                 "MSFT": {"last": None, "hist": [], "next": None}}), encoding="utf-8")
    store.put_signals("2026-12-15 21:45", [{"ticker": "JBL", "market": "US", "last": 200.0, "chg": 0, "rel": 0, "vs_vwap": 0, "vol_ratio": 1, "trend5": 0}])
    store.put_signals("2026-12-07 17:15", [{"ticker": "RUSTA.ST", "market": "SE", "last": 100.0, "chg": 0, "rel": 0, "vs_vwap": 0, "vol_ratio": 1, "trend5": 0}])
    asked = []
    monkeypatch.setattr(X, "closes", lambda ts, start: asked.append(list(ts)) or {"GME": [("2026-12-07", 20.0), ("2026-12-08", 19.0)]})
    q.utfall(30, now=NOW)
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("4 rapportutfall senaste 30 dagarna")
    assert [x.split()[0] for x in out[1:5]] == ["JBL", "RUSTA", "GME", "ABB"]            # störst avvikelse först, utan konsensus sist
    assert "+22,4 %" in out[1] and "EPS 0,93 mot 0,81" in out[1] and "kursen +25.0% sedan stängningen 2026-12-15" in out[1]
    assert "kursen +10.0%" in out[2] and "kursen -10.0%" in out[3] and "kursen: saknas" in out[4]
    assert asked == [["GME"]]                                       # bara aktien som inte bevakades då hämtas från Yahoo
    monkeypatch.setattr(X, "closes", lambda ts, start: 1 / 0)       # Yahoo nere: listan kommer ändå
    q.utfall(14, now=NOW)
    assert capsys.readouterr().out.startswith("1 rapportutfall senaste 14 dagarna")
    X.EPS.unlink()
    q.utfall(30, now=NOW)
    assert capsys.readouterr().out.startswith("0 rapportutfall")


# --- rapport och insyn -----------------------------------------------------------------------------------------

def test_insynskop_efter_stark_rapport():
    [tr] = X.eps_insider_triggers({"RUSTA.ST": _eps()}, _net(_row("Anna Vd", 8_178, 84.06, traded="2026-12-16")), NOW)
    assert tr == {"ticker": "RUSTA.ST", "strong": True,
                  "why": "rapport+insyn: EPS +15,4 % (2026-12-08), 687 443 SEK köpt 2026-12-16 av Anna Vd (VD), EPS 0,93 mot väntat 0,81"}
    assert E.event_type(tr["why"]) == "rapport+insyn" and E.event_type("rapport 2026-12-16") == "rapport"


@pytest.mark.parametrize("eps, row", [
    (_eps(surprise=4.9), {}),                                       # för liten överraskning
    (_eps(surprise=None), {}),
    (_eps(day="2026-11-16"), {}),                                   # 31 dagar före köpet
    (_eps(day="2026-12-18"), {}),                                   # köpet kom före rapporten
    ({"last": None}, {}),
    (_eps(), {"volume": 4_000}),                                    # under TRIG_INSIDER_KR
    (_eps(), {"typ": "Avyttring"}),
])
def test_ingen_trigger_utan_bade_rapport_och_kop(eps, row):
    assert X.eps_insider_triggers({"RUSTA.ST": eps}, _net(_row("A", **row)), NOW) == []


def test_gransdagarna_raknas_med():
    for day in ("2026-11-17", "2026-12-17"):
        assert len(X.eps_insider_triggers({"RUSTA.ST": _eps(day, 5.0)}, _net(_row("A")), NOW)) == 1


def test_osakra_program_och_interna_kop_ger_ingen_signal():
    eps = {"RUSTA.ST": _eps()}
    odd = _net(_row("A"), prices={"RUSTA.ST": 200.0})
    program = _net(*[_row(p) for p in "ABC"])
    intern = _net(_row("A"), _row("B", typ="Avyttring"))
    assert [{e["flag"] for e in x} for x in (odd, program, intern)] == [{"osäker"}, {"program"}, {"intern"}]
    assert [X.eps_insider_triggers(eps, x, NOW) for x in (odd, program, intern)] == [[], [], []]


def test_samma_kop_triggar_bara_forsta_dagen(offline, monkeypatch):
    offline["RUSTA.ST"] = 100.0
    monkeypatch.setitem(C.WATCHLIST, "RUSTA.ST", ["rusta"])
    ago = lambda n: (date.today() - timedelta(days=n)).isoformat()  # noqa: E731
    monkeypatch.setattr(X, "eps_results", lambda: {"RUSTA.ST": _eps(ago(10))})
    rows = [_row("Anna Vd", 6_000, day=ago(2)), _row("Anna Vd", 7_000, day=ago(1))]
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    tick.main(force=True)
    [tr] = _triggers("rapport+insyn")
    assert tr["strong"] and "1 300 000 SEK" in tr["why"]
    tick.main(force=True)                                            # samma dag: står kvar, loggas en gång
    assert len(_triggers("rapport+insyn")) == 1
    with store.connect() as con:
        assert con.execute("SELECT count(*) FROM events WHERE type='rapport+insyn'").fetchone()[0] == 1
        con.execute("UPDATE events SET date=?", (ago(1),))           # som om den loggades igår
    tick.main(force=True)
    assert _triggers("rapport+insyn") == []
    rows.pop(0)                                                      # äldsta posten faller ur FI:s fönster: nytt belopp, samma köp
    tick.main(force=True)
    assert _triggers("rapport+insyn") == []
    rows.append(_row("Anna Vd", 9_000, day=ago(0)))                  # hon köper igen: ny signal
    tick.main(force=True)
    assert len(_triggers("rapport+insyn")) == 1


# --- interna affärer -------------------------------------------------------------------------------------------

def test_kop_fran_en_annan_insynsperson_marks_internt():
    # Vimian: en i ledningen sålde 250 000 aktier till en styrelseledamots bolag, och styrelseledamoten köpte sedan mer över börsen
    v = {"ticker": "VIMIAN.ST"}
    rows = [_row("Karin Köpare", 250_000, 43.85, day="2026-12-23", traded="2026-12-21", reporter="Bolaget AB", **v),
            _row(SOLD, 250_000, 43.85, typ="Avyttring", day="2026-12-23", traded="2026-12-21", **v),
            _row("Karin Köpare", 2_191_595, 43.8327, day="2026-12-26", traded="2026-12-22", reporter="Bolaget AB", **v)]
    net = {e["flag"]: e for e in _net(*rows)}
    assert net["intern"]["value"] == 10_962_500 and net["intern"]["sellers"] == [SOLD]
    assert net[""]["value"] == 96_063_526 and net[""]["last"] == "2026-12-22"      # det riktiga köpet döljs inte


def test_affarsdagen_avgor_nar_den_finns():
    buy, sell = _row("A", day="2026-12-18", traded="2026-12-16"), _row("B", typ="Avyttring", day="2026-12-17", traded="2026-12-16")
    assert D.insider_internal([buy, sell]) == {0: "B"}               # anmälda olika dagar, gjorda samma dag
    assert D.insider_internal([buy, {**sell, "traded": "2026-12-15", "published": buy["published"]}]) == {}
    old = [{k: v for k, v in r.items() if k != "traded"} for r in (buy, sell)]                 # ur databasen: anmälningsdagen
    assert D.insider_internal(old) == {} and D.insider_internal([old[0], {**old[1], "published": buy["published"]}]) == {0: "B"}


def test_vad_som_inte_ar_internt():
    buy = _row("A")
    for other in (_row("A", typ="Avyttring"), _row("B", 9_000, typ="Avyttring"), _row("B", typ="Avyttring", ticker="ABB.ST"),
                  _row("B", typ="Avyttring", status="Reviderad"), _row("B")):
        assert D.insider_internal([buy, other]) == {}
    # delavslut: två köp motsvarar en försäljning, och tvärtom
    assert D.insider_internal([_row("A", 4_000), _row("A", 6_000), _row("B", typ="Avyttring")]) == {0: "B", 1: "B"}
    assert D.insider_internal([buy, _row("B", 4_000, typ="Avyttring"), _row("B", 6_000, typ="Avyttring")]) == {0: "B"}


def test_internt_kop_raknas_inte_i_kluster():
    rows = [_row("A", price=101.0), _row("B", price=102.0), _row("C"), _row("D", typ="Avyttring")]
    clean = D.insider_clean(rows, {}, {})
    assert D.insider_clusters(clean) == []
    assert D.insider_clusters(D.insider_clean([*rows, _row("C", 3_000, day="2026-12-18")], {}, {}))[0]["persons"] == 3


def test_intern_affar_i_tick_och_q(offline, monkeypatch, capsys):
    offline["VIMIAN.ST"] = 43.85
    monkeypatch.setitem(C.WATCHLIST, "VIMIAN.ST", ["vimian"])
    today = date.today().isoformat()
    rows = [_row("Karin Köpare", 250_000, 43.85, "VIMIAN.ST", day=today), _row(SOLD, 250_000, 43.85, "VIMIAN.ST", "Avyttring", day=today)]
    monkeypatch.setattr(tick, "load_insider", lambda: rows)
    tick.main(force=True)
    assert _triggers("insynsköp") == []
    [tr] = _triggers("internaffär")
    assert not tr.get("strong") and tr["why"] == ("internaffär: 10 962 500 SEK till Karin Köpare (VD), "
                                                  "Stig Säljare sålde lika mycket samma dag")
    assert E.event_type(tr["why"]) == "internaffär"
    capsys.readouterr()
    q.ticker("VIMIAN.ST")
    [line] = [x for x in capsys.readouterr().out.splitlines() if "Köpare" in x and "Förvärv" in x]
    assert line.endswith("10 962 500 SEK (internt: Stig Säljare sålde lika mycket samma dag)")


def test_intern_affar_bland_kandidaterna(monkeypatch, capsys):
    def raw(issuer, *rows):
        return [{**{k: v for k, v in r.items() if k != "ticker"}, "issuer": issuer} for r in rows]
    vimian = raw("Vimian Group AB", _row("Karin Köpare", 250_000, 43.85), _row(SOLD, 250_000, 43.85, typ="Avyttring"))
    more = raw("Vimian Group AB", _row("Karin Köpare", 2_000_000, 48.0, day="2026-12-18"))
    others = [r for i in range(7) for r in raw(f"Bolag{i}", _row("X", 10_000 + i))]
    rows = []
    monkeypatch.setattr(D, "fetch_insider", lambda days_back=2: rows)
    monkeypatch.setattr(discover.yf, "Search", lambda name, **k: type("S", (), {"quotes": [{"symbol": name.split()[0].upper() + ".ST", "exchange": "STO"}]})())
    monkeypatch.setattr(discover.W, "check", lambda t: None)
    rows[:] = vimian + others
    cands = discover.insider_unwatched()
    assert len(cands) == 7 and cands[-1]["ticker"] == "VIMIAN.ST"    # sist, men inte utträngd av de sex största
    assert cands[-1]["why"] == "internaffär 11.0 MSEK, lika mycket såldes" and cands[-1]["insider_kr"] == 0
    discover.OUT.write_text(json.dumps({"ts": "2026-12-23 12:00", "candidates": cands[-1:]}), encoding="utf-8")
    q.candidates()
    assert "10 962 500 kr netto (internt: Stig Säljare sålde lika mycket samma dag)" in capsys.readouterr().out
    rows[:] = vimian + more
    [c] = discover.insider_unwatched()
    assert c["why"] == "insynsköp 96.0 MSEK senaste 3 dagarna, och 11.0 MSEK internt" and c["insider_kr"] == 96_000_000

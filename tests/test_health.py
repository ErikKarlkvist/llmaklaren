"""Datakällornas hälsa: en källa som strular får inte skriva över bra data med tom, och det ska synas."""
import json

import pandas as pd
import pytest

import q
import tick
from bot import config as C, edge as E, extras as X, health as HL


class Yahoo:
    """yf.Ticker som svarar för vissa bolag och är strypt för resten."""
    ok = set()

    def __init__(self, t):
        self.t = t

    @property
    def calendar(self):
        return {"Earnings Date": [pd.Timestamp("2027-01-27").date()]} if self.t in Yahoo.ok else {}

    @property
    def upgrades_downgrades(self):
        if self.t not in Yahoo.ok:
            return pd.DataFrame()
        return pd.DataFrame([{"Firm": "X", "Action": "up", "FromGrade": "Hold", "ToGrade": "Buy"}],
                            index=pd.DatetimeIndex([pd.Timestamp.now() - pd.Timedelta(hours=2)]))


@pytest.fixture
def yahoo(monkeypatch):
    monkeypatch.setattr(X.yf, "Ticker", Yahoo)
    monkeypatch.setattr(E.yf, "Ticker", Yahoo)
    Yahoo.ok = set(C.WATCHLIST)
    return Yahoo


def test_strypt_yahoo_skriver_inte_over_rapportdatumen(yahoo):
    """2026-12-21 hämtades alla cachar om på en gång, Yahoo ströp anropen och rapportdatumen blev en tom fil i tolv timmar."""
    full = X.earnings(force=True)
    assert len(full) == len(C.WATCHLIST) and not HL.problems()
    yahoo.ok = set()
    assert X.earnings(force=True) == full                          # det vi visste står kvar
    [p] = HL.problems()
    assert p.startswith("rapportdatum:") and "senast hel" in p
    assert not X._fresh(X.EARNINGS, 11) and X._fresh(X.EARNINGS, 12)   # och den försöker igen inom en timme


def test_strypt_yahoo_tappar_inte_analytikerna(yahoo):
    assert len(E.analyst(force=True)) == len(C.WATCHLIST_US)
    yahoo.ok = set()
    assert len(E.analyst(force=True)) == len(C.WATCHLIST_US)
    assert any(p.startswith("analytiker:") for p in HL.problems())


def test_wikipedia_behaller_sidorna_som_inte_svarade(monkeypatch):
    monkeypatch.setattr(E, "WIKI_PAUSE", 0)
    calls = {"n": 0, "fail": False}

    class R:
        def json(self):
            if calls["fail"]:
                raise ValueError("strypt")
            return {"items": [{"views": 100}] * 29 + [{"views": 400}]}
    monkeypatch.setattr(E.requests, "get", lambda *a, **k: R())
    full = E.attention(force=True)
    assert len(full) == len(E.WIKI)
    calls["fail"] = True
    assert E.attention(force=True) == full
    assert any(p.startswith("wikipedia:") for p in HL.problems())


def test_halsan_flaggar_en_tom_kalla_och_laget_sager_det(offline, capsys):
    tick.main(force=True)
    (C.DATA / "earnings.json").write_text("{}", encoding="utf-8")
    rows = {r["name"]: r for r in q.health_rows()}
    assert rows["rapportdatum"]["flag"] == "tomt" and not rows["kurser (Yahoo)"]["flag"]
    q.brief()
    assert "OBS datakällor som strular (q.py health):" in capsys.readouterr().out
    q.health()
    assert "! rapportdatum" in capsys.readouterr().out

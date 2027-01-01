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


def test_wikipedia_hamtas_i_sma_omgangar_och_slutar_nar_den_stryps(monkeypatch):
    """Wikimedia svarade 429 efter ett tjugotal anrop i följd: 2 av 46 sidor kom in, och resten föll bort."""
    monkeypatch.setattr(E, "WIKI_PAUSE", 0)
    state = {"calls": 0, "limit": 99}

    class R:
        def __init__(self, code):
            self.status_code = code

        def json(self):
            return {"items": [{"views": 100}] * 29 + [{"views": 400}]}

    def get(*a, **k):
        state["calls"] += 1
        return R(429 if state["calls"] > state["limit"] else 200)
    monkeypatch.setattr(E.requests, "get", get)
    first = E.attention()
    assert len(first) == E.WIKI_MAX == state["calls"] and not HL.problems()     # en liten omgång per körning
    state.update(calls=0, limit=3)
    second = E.attention()
    assert len(second) == E.WIKI_MAX + 3 and state["calls"] == 4               # slutar vid första 429, behåller resten
    state.update(calls=0, limit=99)
    for _ in range(len(E.WIKI) // E.WIKI_MAX + 1):
        done = E.attention()
    assert len(done) == len(E.WIKI)
    state["calls"] = 0
    assert E.attention() == done and state["calls"] == 0                        # allt är hämtat för idag: inga anrop


def test_halsan_flaggar_en_tom_kalla_och_laget_sager_det(offline, capsys):
    tick.main(force=True)
    (C.DATA / "earnings.json").write_text("{}", encoding="utf-8")
    rows = {r["name"]: r for r in q.health_rows()}
    assert rows["rapportdatum"]["flag"] == "tomt" and not rows["kurser (Yahoo)"]["flag"]
    q.brief()
    assert "OBS datakällor som strular (q.py health):" in capsys.readouterr().out
    q.health()
    assert "! rapportdatum" in capsys.readouterr().out


def test_en_runda_som_inte_skrev_i_dagboken_syns(offline):
    """Den dagliga kontrollen ska se om en bots runda aldrig gick: varje runda skriver en dagboksrad."""
    from datetime import datetime
    from bot import bots as B
    now = datetime(2026, 12, 15, 6, 0, tzinfo=C.TZ)                 # tisdag morgon: måndagen den 14 kontrolleras
    with B.use("fri"):
        C.bot_dir().mkdir(parents=True, exist_ok=True)
        (C.bot_dir() / "journal.md").write_text("\n\n".join(
            f"**2026-12-14 {t}** runda" for t in ("10:04", "13:20", "16:02", "17:01", "21:03")), encoding="utf-8")
    rows = {r["bot"]: r for r in q.round_rows(now)}
    assert rows["Nettan"]["day"] == "2026-12-14" and rows["Nettan"]["missing"] == ["19:00"]
    assert len(rows["Termy"]["missing"]) == rows["Termy"]["expected"] == 6      # ingen dagbok alls
    assert "Trendy" not in rows and "Skuggan" not in rows                       # regelbotarna har inga rundor
    assert "Momo" not in rows                                                   # inte kopplad till Montrose än och har aldrig gått
    with B.use("momo"):
        B.connected("2026-12-01")
    assert {r["bot"]: r for r in q.round_rows(now)}["Momo"]["missing"] == ["10:15", "15:15"]
    monday = {r["bot"]: r for r in q.round_rows(datetime(2026, 12, 14, 6, 0, tzinfo=C.TZ))}
    assert monday["Nettan"]["day"] == "2026-12-11"                              # över helgen: fredagen


def test_runda_pa_stangningsminuten_en_halvdag_raknas_inte():
    """Julafton 2026: Stockholm stängt, New York halvdag till 19:00. Nettans runda 19:00 hittar allt stängt."""
    from datetime import datetime
    from bot import bots as B
    with B.use("fri"):
        C.bot_dir().mkdir(parents=True, exist_ok=True)
        (C.bot_dir() / "journal.md").write_text("\n\n".join(
            f"**2026-12-24 {t}** runda" for t in ("16:03", "17:04")), encoding="utf-8")
    rows = {r["bot"]: r for r in q.round_rows(datetime(2026, 12, 28, 6, 0, tzinfo=C.TZ))}
    assert rows["Nettan"]["day"] == "2026-12-24"
    assert rows["Nettan"]["missing"] == [] and rows["Nettan"]["expected"] == 2


def test_forsta_dagen_i_manaden_laser_gardagen_ur_arkivet():
    """1 januari 2027: dagboken har roterats, så nyårsaftonens rundor ligger i journal/2026-12.md och räknas ändå."""
    from datetime import datetime, timedelta
    from bot import bots as B, hours
    now = datetime(2027, 1, 1, 6, 0, tzinfo=C.TZ)
    with B.use("fri"):
        times = [r for r in (B.rounds("fri") or C.SCHEDULED_ROUNDS) if hours.any_open(datetime(2026, 12, 31, *map(int, r.split(":")), tzinfo=C.TZ) + timedelta(minutes=1))]
        (C.bot_dir() / "journal").mkdir(parents=True, exist_ok=True)
        (C.bot_dir() / "journal" / "2026-12.md").write_text("\n\n".join(
            f"**2026-12-31 {t}** runda" for t in times), encoding="utf-8")
        (C.bot_dir() / "journal.md").write_text("**2027-01-01 05:00** ny månad", encoding="utf-8")
    rows = {r["bot"]: r for r in q.round_rows(now)}
    assert times and rows["Nettan"]["day"] == "2026-12-31"
    assert rows["Nettan"]["missing"] == [] and rows["Nettan"]["expected"] == len(times)
    assert rows["Termy"]["missing"]               # Termy har inget arkiv: hans rundor saknas, i stället för att inte kontrolleras


def test_makro_far_terminerna_nar_yahoo_inte_ger_fem_dagar(monkeypatch):
    """Nyår 2026: med period 5d gav Yahoo inga staplar för terminerna (koppar +10 % på nyårsafton syntes inte)."""
    idx = pd.date_range("2026-12-01", "2026-12-31", freq="B")

    def download(tickers, period=None, **k):
        cols = {}
        for t in tickers:
            empty = period == "5d" and t.endswith("=F")
            vals = [float("nan")] * len(idx) if empty else [5.0] * (len(idx) - 1) + [5.5]
            cols[(t, "Close")] = vals
        return pd.DataFrame(cols, index=idx)
    monkeypatch.setattr(E.yf, "download", download)
    out = E.macro()
    assert out["HG=F"]["last"] == 5.5 and out["HG=F"]["chg"] == 0.1
    assert set(out) == set(E.MACRO)


def test_halsan_varnar_nar_halva_makron_saknas(offline, monkeypatch):
    few = {tk: {"name": n, "last": 1.0, "chg": 0.0} for tk, n in list(E.MACRO.items())[:5]}
    monkeypatch.setattr(E, "macro", lambda *a, **k: few)
    tick.main(force=True)
    rows = {r["name"]: r for r in q.health_rows()}
    assert rows["makro"]["flag"] == f"bara 5 av {len(E.MACRO)}"

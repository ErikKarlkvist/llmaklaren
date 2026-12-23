"""Det rundan behöver för att pröva reglerna: rubriker för kandidater, brödtext vid läsning, intradagskurva,
förhandelskurs före USA-öppning, skälet som tagg och learn utan dubbletter."""
import json
from datetime import datetime

import pandas as pd
import pytest

import learn
import q
import tick
import trade
from bot import config as C, data as D, discover, extras as X, hours, review, store


# --- skälet som tagg -------------------------------------------------------------------------------

@pytest.mark.parametrize("text, why", [
    ("[rapport] Q2 över förväntan, 3x volym", "rapport"),
    ("[styrka] +2 % mot index fem dagar, ny order", "relativ styrka"),
    ("  [Momentum] bud från Samsung, över VWAP", "nyhetsmomentum"),
    ("[makro] koppar +6 % efter rapporten från Chile", "makro och råvaror"),
    # äldre motiveringar utan tagg, som de faktiskt skrevs
    ("Regel 4: WSJ uppger att OpenAI:s intäkter stått still, ut före rapporten 14/12", "nyhet"),
    ("Regel 4+3: WSJ om all-aktie-fusion SpaceX/Tesla", "nyhet"),
    ("Regel 2 rapport: Q3 SaaS ARR +37%", "rapport"),
    ("Relativ styrka (regel 3): +2,3% mot index idag efter rapporten", "relativ styrka"),
    ("Nyhetsmomentum: regel 5, bud bekräftat", "nyhetsmomentum"),
    ("Koppar +6,8 % bekräftad, BOL +4,2 % idag", "makro och råvaror"),
    ("[hittepå] något", "övrigt"),
])
def test_skal_ur_tagg_regelnummer_eller_nyckelord(text, why):
    assert review.reason_class(text) == why


def test_kop_fran_kommandoraden_kraver_tagg():
    assert trade.need_tag("[nyhet] Meta öppnar Muse i EU") == "[nyhet] Meta öppnar Muse i EU"
    for bad in ("Regel 2 rapport: stark Q2", "[rapprot] stavfel", "text [rapport] för sent"):
        with pytest.raises(SystemExit, match="hakparentes"):
            trade.need_tag(bad)


# --- learn -----------------------------------------------------------------------------------------

def test_learn_mater_inte_en_handelse_med_orimlig_kurs(monkeypatch):
    """Kandidat vid stängning visade −12,5 % (n=39): fem BLUE.ST-händelser på 78,50 kr när aktien stod i 1,15."""
    import pandas as pd
    from datetime import date, timedelta
    from bot import store
    d0 = date.today() - timedelta(days=3)
    while d0.weekday() > 4:
        d0 -= timedelta(days=1)
    ts = f"{d0} 09:01"
    store.put_events([{"ts": ts, "date": str(d0), "ticker": t, "type": "kandidat", "strong": 0, "price": px, "why": "kandidat utanför listan"}
                      for t, px in (("BLUE.ST", 78.5), ("YUBICO.ST", 200.0))])
    idx = pd.DatetimeIndex([d0 - timedelta(days=1), d0])
    closes = {"BLUE.ST": [1.16, 1.15], "YUBICO.ST": [190.0, 204.0], "^OMX": [2500.0, 2500.0], "^GSPC": [6000.0, 6000.0]}
    monkeypatch.setattr(learn.yf, "download", lambda *a, **k: {t: pd.DataFrame({"Close": c}, index=idx) for t, c in closes.items()})
    learn.main()
    res = json.loads((C.DATA / "learn.json").read_text(encoding="utf-8"))
    [row] = res["types"]
    assert row["n"] == 1 and row["eod"] == {"n": 1, "avg": 0.02, "hit": 1.0}
    assert res["n_measured"] == 1 and "BLUE.ST" in res["skipped"][0]


def test_learn_raknar_en_handelse_per_typ_aktie_och_dag():
    ev = [{"type": "nyhet", "ticker": "ATCO-A.ST", "date": "2026-12-09", "ts": f"2026-12-09 09:0{i}"} for i in range(3)]
    ev += [{"type": "volym", "ticker": "ATCO-A.ST", "date": "2026-12-09", "ts": "2026-12-09 09:05"},
           {"type": "nyhet", "ticker": "ATCO-A.ST", "date": "2026-12-10", "ts": "2026-12-10 09:00"},
           {"type": "nyhet", "ticker": "NVDA", "date": "2026-12-09", "ts": "2026-12-09 16:00"}]
    out = learn.first_per_day(ev)
    assert [(e["type"], e["ticker"], e["ts"]) for e in out] == [
        ("nyhet", "ATCO-A.ST", "2026-12-09 09:00"), ("volym", "ATCO-A.ST", "2026-12-09 09:05"),
        ("nyhet", "ATCO-A.ST", "2026-12-10 09:00"), ("nyhet", "NVDA", "2026-12-09 16:00")]


# --- intradagskurva --------------------------------------------------------------------------------

def test_intradag_visar_vwap_och_sedan_nar():
    pts = [("2026-12-08 15:45", 100.0, 0.010, 2.0), ("2026-12-08 16:00", 101.0, 0.004, 2.1),
           ("2026-12-08 16:15", 99.0, -0.010, 2.2), ("2026-12-08 16:30", 98.0, -0.020, 2.3)]
    head, cells = q.intraday(pts)
    assert "kurs 98.00" in head and "VWAP 100.00" in head and "under sedan 16:15" in head
    assert "lägst 98.00 16:30" in head and "högst 101.00 16:00" in head
    assert cells.count("|") == 3 and "16:00 101.00 (+0.4%)" in cells
    assert "över hela dagen" in q.intraday(pts[:2])[0]
    assert q.intraday([]) == []


def test_intradag_glesas_ut_en_lang_dag_men_behaller_sista():
    pts = [(f"2026-12-08 {9 + i // 4:02d}:{(i % 4) * 15:02d}", 100.0 + i, 0.01, 1.0) for i in range(30)]
    lines = q.intraday(pts)
    shown = " | ".join(lines[1:]).split(" | ")
    assert len(shown) == 16 and shown[-1].strip().startswith("16:15 129.00")


# --- förhandel -------------------------------------------------------------------------------------

def frame(rows):
    idx = pd.DatetimeIndex([pd.Timestamp(t, tz="America/New_York") for t, _ in rows])
    return pd.DataFrame({"Close": [c for _, c in rows]}, index=idx)


def test_forhandel_mats_mot_gardagens_ordinarie_stangning():
    now = datetime(2026, 12, 9, 6, 0, tzinfo=C.MARKETS["US"]["tz"])
    f = frame([("2026-12-08 15:45", 400.0), ("2026-12-08 18:00", 390.0),          # efterhandel räknas inte som stängning
               ("2026-12-09 04:15", 372.0), ("2026-12-09 05:45", 360.0)])
    assert D.premarket_from({"TSLA": f}, now) == {"TSLA": {"price": 360.0, "chg": -0.1, "ts": "2026-12-09 11:45"}}
    opened = frame([("2026-12-08 15:45", 400.0), ("2026-12-09 05:45", 360.0), ("2026-12-09 09:30", 365.0)])
    assert D.premarket_from({"TSLA": opened}, now) == {}                           # börsen har öppnat: ingen förhandel
    assert D.premarket_from({"TSLA": frame([("2026-12-08 15:45", 400.0)])}, now) == {}


def test_forhandel_i_innehav_blir_stark_trigger_och_syns_i_laget(offline, monkeypatch, capsys):
    offline["NVDA"] = 100.0
    tick.main(force=True)
    trade.cert("bull", "NVDA", "2", "1000", "[nyhet] test")
    tick.main(force=True)
    asked = []
    monkeypatch.setattr(hours, "premarket", lambda t=None: True)
    monkeypatch.setattr(D, "fetch_premarket", lambda tickers, now=None: asked.append(list(tickers)) or
                        {"NVDA": {"price": 92.0, "chg": -0.08, "ts": "2026-12-09 11:45"}})
    tick.main(force=True)
    assert asked == [["NVDA"]]                                  # bara underliggande, inte certifikatets id
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    [tr] = [t for t in latest["triggers"] if t["why"].startswith("förhandel")]
    assert tr["ticker"] == "NVDA" and tr["strong"] and "-8.0%" in tr["why"]
    q.brief()
    assert "FÖRHANDEL NVDA 92.00 (-8.0%" in capsys.readouterr().out
    monkeypatch.setattr(hours, "premarket", lambda t=None: False)
    tick.main(force=True)
    assert json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["premarket"] == {}


# --- rubriker för kandidater och brödtext ----------------------------------------------------------

def cand(tk, name, mkt):
    return {"ticker": tk, "name": name, "market": mkt, "chg": 0.12, "rel": 0.12, "vol_ratio": 3.0, "price": 100.0,
            "turnover_m": 90, "cap_b": 20.0, "why": "störst uppgång", "live": True}


def test_kandidater_far_rubriker_som_gar_att_lasa(monkeypatch, capsys):
    asked = []

    def yahoo(ticker, days=2):
        asked.append(ticker)
        return [{"source": "Yahoo", "title": f"{ticker} rubrik {i}", "link": f"https://y.test/{ticker}/{i}", "published": ""}
                for i in range(5)]
    monkeypatch.setattr(D, "fetch_ticker_news", yahoo)
    monkeypatch.setattr(D, "fetch_company_releases", lambda words, days=2: [
        {"source": "MFN", "title": "Rusta AB: Delårsrapport Q2 2026/27", "link": "https://mfn.test/rusta-q2", "published": ""}])
    nordic = [{"source": "MFN", "title": "Rusta AB: Delårsrapport Q2 2026/27", "link": "https://mfn.test/rusta-q2", "published": ""},
              {"source": "MFN", "title": "Frustande marknad", "link": "https://mfn.test/annat", "published": ""}]
    cands = [cand("MOD", "Modexus Solutions Inc", "US"), cand("RUSTA.ST", "Rusta AB (publ)", "SE")] \
        + [cand(f"X{i}", f"Bolag {i}", "US") for i in range(4)]
    disc = {"ts": "2026-12-09 16:00", "candidates": cands, "fresh": ["US", "SE"], "stale": []}
    assert discover.headlines(disc, nordic) == 3 * C.CAND_NEWS_PER + C.CAND_NEWS_PER
    assert asked == ["MOD", "X0", "X1", "RUSTA.ST"]            # bara de tre främsta per börs
    con = store.connect()
    rusta = [r["title"] for r in con.execute("SELECT title FROM news WHERE ticker='RUSTA.ST' ORDER BY rowid")]
    assert rusta[0] == "Rusta AB: Delårsrapport Q2 2026/27" and len(rusta) == C.CAND_NEWS_PER   # pressmeddelandet först
    assert discover.headlines(disc, nordic) == 0               # samma rubriker sparas inte två gånger
    assert discover.headlines({**disc, "fresh": []}, nordic) == 0

    (C.DATA / "candidates.json").write_text(json.dumps(disc), encoding="utf-8")
    q.candidates()
    out = capsys.readouterr().out
    assert f"{store.news_id('https://mfn.test/rusta-q2')} [MFN] Rusta AB: Delårsrapport" in out
    assert "[Yahoo] MOD rubrik" in out


def test_insynskandidat_far_orsaken_bredvid_kopet(monkeypatch, capsys):
    """Hansa Biopharma: FDA-avslaget kom fyra dagar före ordförandens köp och syntes inte bland kandidaterna."""
    asked = []
    monkeypatch.setattr(D, "fetch_ticker_news", lambda t, days=2: [])

    def mfn(words, days=2):
        asked.append((words, days))
        return [{"source": "MFN", "title": "Hansa Biopharma: FDA avslår", "link": "https://mfn.test/hansa", "published": ""}]
    monkeypatch.setattr(D, "fetch_company_releases", mfn)
    disc = {"ts": "2026-12-22 18:49", "fresh": [], "stale": [], "candidates": [
        {"ticker": "HNSA.ST", "name": "Hansa Biopharma AB", "market": "SE", "why": "insynsköp 0.7 MSEK", "people": []}]}
    assert discover.headlines(disc) == 0 and asked == []            # bara när insynen sökts om
    assert discover.headlines({**disc, "insider_fresh": True}) == 1
    assert asked == [(["hansa biopharma"], C.CAND_INSIDER_NEWS_DAYS)]
    (C.DATA / "candidates.json").write_text(json.dumps(disc), encoding="utf-8")
    q.candidates()
    assert "[MFN] Hansa Biopharma: FDA avslår" in capsys.readouterr().out


def test_read_hamtar_texten_nar_den_saknas(monkeypatch, capsys):
    store.put_news("2026-12-09 10:00", [{"source": "Yahoo", "ticker": "NVDA", "title": "Rubrik", "link": "https://y.test/a"}])
    nid = store.news_id("https://y.test/a")
    calls = []
    monkeypatch.setattr(X, "article_text", lambda url, *a, **k: calls.append(url) or "Hela artikeln. " * 40)
    q.read(nid)
    assert "Hela artikeln." in capsys.readouterr().out and calls == ["https://y.test/a"]
    q.read(nid)                                                 # nu sparad: ingen ny hämtning
    assert "Hela artikeln." in capsys.readouterr().out and len(calls) == 1


def test_read_visar_fel_nar_texten_inte_gar_att_hamta(monkeypatch, capsys):
    store.put_news("2026-12-09 10:00", [{"source": "Yahoo", "ticker": "NVDA", "title": "Rubrik", "link": "https://y.test/b"}])

    def boom(url, *a, **k):
        raise RuntimeError("403")
    monkeypatch.setattr(X, "article_text", boom)
    q.read(store.news_id("https://y.test/b"))
    assert "kunde inte hämta texten: 403" in capsys.readouterr().out


def test_mfn_matchas_pa_bolaget_i_lanken_nar_rubriken_saknar_namnet():
    news = [{"source": "MFN", "title": "Delårsrapport Q3 2026", "link": "https://mfn.se/a/atlas-copco/delarsrapport-q3", "published": ""},
            {"source": "MFN", "title": "Delårsrapport Q3 2026", "link": "https://mfn.se/cis/a/volvo-cars/delarsrapport-q3", "published": ""},
            {"source": "Di", "title": "Börsen stiger", "link": "https://di.test/a/atlas-copco/x", "published": ""}]
    hits = D.match_news(news)
    assert [(n["ticker"], n["link"]) for n in hits] == [("ATCO-A.ST", "https://mfn.se/a/atlas-copco/delarsrapport-q3")]
    assert D.mfn_slug("https://mfn.se/a/rusta/interim-report") == "rusta" and D.mfn_slug("https://x.test/") == ""

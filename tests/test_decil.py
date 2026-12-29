"""Forskningsmomentum (bot/decil.py): rankningen, Skuggan som följer listan på papper, och Momo på det riktiga kontot,
där LLM-rundan bara får stryka. Ticken fyller aldrig Momos order, och ingen av dem syns i den publika panelen."""
import json
import os
import subprocess
import sys

import pytest

import q
import report
import tick
import trade
from bot import bots as B, config as C, decil as DC, ledger as L, store

N = 70                                                    # bolag i testuniversumet: A00 har starkast momentum, A69 svagast
TK = [f"A{i:02}.ST" for i in range(N)]


def hist(gain, n=300, vol=50_000, last=None):
    """Jämn uppgång med `gain` över de 252 dagarna före den senaste månaden, sedan stilla."""
    lo, hi = 100.0, 100.0 * (1 + gain)
    c = [lo] * (n - DC.LOOKBACK - 1) + [lo + (hi - lo) * i / (DC.LOOKBACK - DC.SKIP) for i in range(DC.LOOKBACK - DC.SKIP)] + [hi] * (DC.SKIP + 1)
    if last:
        c[-1] = last
    return {"c": c, "v": [vol] * len(c), "last": "2026-11-30"}


def universe(order=TK, index_up=True):
    """Historik där `order` är rankningen: första aktien har störst uppgång."""
    h = {t: hist(2.0 - 0.02 * i) for i, t in enumerate(order)}
    h[DC.INDEX] = {"c": [100.0 + (0.1 if index_up else -0.1) * i for i in range(300)], "v": [0] * 300, "last": "2026-11-30"}
    return h


def setup(offline, order=TK, index_up=True):
    with B.use("momo"):
        B.connected()                                                 # Erik har kopplat kontot: Momo och Skuggan har börjat
    offline["_screen"] = [{"ticker": t, "name": f"Bolag {t[:3]} AB", "turn": 5e6} for t in TK]
    offline["_history"] = universe(order, index_up)


def test_ett_aktieslag_per_bolag_och_inga_preferensaktier():
    rows = [{"ticker": "VOLV-A.ST", "name": "Volvo A", "turn": 1e6}, {"ticker": "VOLV-B.ST", "name": "Volvo B", "turn": 9e8},
            {"ticker": "CORE-PREF.ST", "name": "Corem pref", "turn": 5e6}, {"ticker": "SAGA-D.ST", "name": "Sagax D", "turn": 5e6},
            {"ticker": "SAGA-B.ST", "name": "Sagax B", "turn": 5e7}, {"ticker": "BOL.ST", "name": "Boliden", "turn": 5e8}]
    assert [x["ticker"] for x in DC.one_class(rows)] == ["BOL.ST", "SAGA-B.ST", "VOLV-B.ST"]


def test_momentum_ar_12_1_och_trasig_historik_rankas_inte():
    h = hist(0.5)
    assert DC.momentum(h["c"]) == pytest.approx(0.5, abs=0.01)
    h["c"][-1] = 500.0                                                # senaste månaden räknas inte: ett ryck i går ändrar inget
    assert DC.momentum(hist(0.5, last=120.0)["c"]) == pytest.approx(0.5, abs=0.01)
    assert DC.momentum(h["c"]) is None                                # men +230 % på en dag är ett datafel hos Yahoo
    assert DC.momentum(h["c"][:200]) is None                          # för kort historik (nynoterad)


def test_rankningen_sorterar_filtrerar_och_vagrar_tunt_underlag():
    h = universe()
    names = {t: t for t in TK}
    h["A00.ST"]["v"] = [10] * 300                                     # starkast, men handlas knappt: under likviditetsgolvet
    rk = DC.rank(h, names)
    assert [r["ticker"] for r in rk["ranking"][:3]] == ["A01.ST", "A02.ST", "A03.ST"] and len(rk["ranking"]) == DC.KEEP
    assert rk["trend"] is True and rk["eligible"] == N - 1 and rk["universe"] == N
    assert DC.rank(universe(index_up=False), names)["trend"] is False
    with pytest.raises(RuntimeError, match="bara 40 aktier"):         # Yahoo svarade för hälften: ingen lista sparas
        DC.rank({t: v for t, v in h.items() if t in TK[:41] or t == DC.INDEX}, names)
    with pytest.raises(RuntimeError, match="ingen historik för OMXS30"):
        DC.rank({t: v for t, v in h.items() if t != DC.INDEX}, names)


def test_skuggan_koper_listan_och_byter_vid_manadsskiftet(offline):
    setup(offline)
    tick.main(force=True)                                             # räknar listan
    tick.main(force=True)                                             # kurser för listan finns nu: köpen läggs
    tick.main(force=True)                                             # och fylls
    with B.use("skugga"):
        cash, pos = L.state()
        assert sorted(pos) == TK[:10] and all(p["qty"] == 19 for p in pos.values())      # 20 000 × 9,8 % / 100 kr
        assert 0 < cash < 0.06 * 20_000
        assert all(t["reason"].startswith("[momentum] 12-1 mån") for t in L.trades())
        assert float(L.trades()[0]["courtage_sek"]) == pytest.approx(2.85, abs=0.01)     # Montroses 0,15 %, som Momo
    with B.use("momo"):
        assert not L.orders() and L.state()[0] == 20_000              # ticken lägger aldrig förslag på det riktiga kontot
    # nästa månad: A00 och A01 har fallit ur, A10 och A11 har kommit in
    rk = DC.load()
    DC.RANK.write_text(json.dumps({**rk, "month": "2000-01"}), encoding="utf-8")
    setup(offline, order=TK[2:] + TK[:2])
    tick.main(force=True)                                             # ny lista, säljorder
    with B.use("skugga"):
        assert sorted(o["ticker"] for o in L.orders() if o["status"] == "väntar") == ["A00.ST", "A01.ST"]
        assert {o["side"] for o in L.orders() if o["status"] == "väntar"} == {"SÄLJ"}    # köpen väntar på försäljningarna
    tick.main(force=True)
    tick.main(force=True)
    tick.main(force=True)
    with B.use("skugga"):
        assert sorted(L.state()[1]) == TK[2:12]
        assert len([t for t in L.trades() if t["side"] == "KÖP"]) == 12                  # det som låg kvar rördes inte


def test_trendfiltret_saljer_allt_och_koper_inget(offline):
    setup(offline)
    for _ in range(3):
        tick.main(force=True)
    DC.RANK.write_text(json.dumps({**DC.load(), "month": "2000-01"}), encoding="utf-8")
    setup(offline, index_up=False)                                    # OMXS30 under sitt 200-dagarssnitt vid månadsskiftet
    for _ in range(3):
        tick.main(force=True)
    with B.use("skugga"):
        cash, pos = L.state()
        assert not pos and cash > 19_800
        assert all(t["reason"].startswith("Trendfilter") for t in L.trades() if t["side"] == "SÄLJ")
    assert DC.targets(DC.current()) == [] and "TRENDFILTRET HAR SLAGIT TILL" in DC.status({}, {})[0]


def test_ingenting_hander_forran_erik_har_kopplat_kontot(offline):
    setup(offline)
    (C.DATA / "bots" / "momo" / "broker.json").unlink()
    for _ in range(3):
        tick.main(force=True)
    assert not DC.load() and not DC.started("momo") and not DC.started("skugga")
    for b in ("momo", "skugga"):
        with B.use(b):
            assert not L.orders() and not L.equity_rows()             # ingen värdekurva före starten: index mäts från rätt dag
    with B.use("momo"), pytest.raises(SystemExit, match="har inte börjat"):
        trade.plan()
    with B.use("momo"):
        B.connected()
    tick.main(force=True)
    assert DC.current() and DC.started("skugga")
    with B.use("skugga"):
        assert L.equity_rows()


def waiting():
    return [o for o in L.orders() if o["status"] == "väntar"]


def test_momo_lagger_forslag_som_ticken_aldrig_fyller_och_veto_byter_till_nasta(offline, capsys):
    setup(offline)
    tick.main(force=True)
    tick.main(force=True)
    with B.use("momo"):
        trade.plan()
        assert sorted(o["ticker"] for o in waiting()) == TK[:10] and {o["side"] for o in waiting()} == {"KÖP"}
        trade.plan()                                                  # går att köra igen utan dubbletter
        assert len(waiting()) == 10
    tick.main(force=True)
    with B.use("momo"):
        assert L.state() == (20_000, {}) and waiting()[0]["note"] == "väntar på godkännande hos Montrose"
        # veto före köpet: förslaget makuleras och platsen går till nästa aktie i rankningen
        trade.veto(["A03", "Vinstvarning i morse: orderingången föll 30 procent, läst i pressmeddelandet"])
        assert sorted(o["ticker"] for o in waiting()) == sorted(set(TK[:11]) - {"A03.ST"})
        v = DC.vetoes()[-1]
        assert (v["ticker"], v["replaced_by"], v["held"], v["rank"], v["month"]) == ("A03.ST", "A10.ST", False, 4, DC.month())
        assert v["price"] == 100.0 and v["repl_price"] == 100.0 and v["ts"]
        assert "VETO A03.ST" in (C.DATA / "bots" / "momo" / "journal.md").read_text(encoding="utf-8")
        # Erik godkänner ett köp: det bokförs till den verkliga kursen
        o = next(o for o in waiting() if o["ticker"] == "A05.ST")
        trade.filled([o["id"], "101,50"])
        assert L.state()[1]["A05.ST"]["qty"] == int(o["qty"])
        # veto på ett innehav: säljförslag, och ersättaren köps först när försäljningen är bokförd
        trade.veto(["A05.ST", "Vd avgår med omedelbar verkan och revisorn har lämnat sitt uppdrag"])
        sells = [o for o in waiting() if o["side"] == "SÄLJ"]
        assert [o["ticker"] for o in sells] == ["A05.ST"] and sells[0]["reason"].startswith("Veto: Vd avgår")
        assert "A11.ST" not in {o["ticker"] for o in waiting()}
        assert DC.vetoes()[-1]["held"] is True and DC.vetoes()[-1]["replaced_by"] == "A11.ST"
        trade.filled([sells[0]["id"], "99"])
        trade.plan()
        assert "A11.ST" in {o["ticker"] for o in waiting()} and "A05.ST" not in L.state()[1]
        trade.plan()
        assert "A05.ST" not in {o["ticker"] for o in waiting()}       # inget återköp den här månaden
        for bad, why in ((["A05.ST", "samma aktie en gång till, med ett långt skäl"], "redan struken"),
                         (["A40.ST", "står långt ned på listan men jag gillar den inte"], "inte bland månadens tio"),
                         (["BOL.ST", "står inte på listan alls men jag vill stryka den"], "inte bland månadens tio"),
                         (["A06.ST", "känns fel"], "skriv skälet")):
            with pytest.raises(SystemExit, match=why):
                trade.veto(bad)
        out = "\n".join(DC.status(*trade.latest()))
        assert "STRUKEN: Vinstvarning" in out and "reserv" in out
        capsys.readouterr()
        q.brief()                                                     # rundans lägesbild: listan, veton och rubriker för listan
        out = capsys.readouterr().out
        assert "MOMO (momo, hybridbot)" in out and "Listan " + DC.month() in out and "Veton den här månaden: 2" in out
        assert "Nyheter för listan" in out
    with B.use("skugga"):
        assert not DC.vetoed() and sorted(r["ticker"] for r in DC.targets(DC.current(), DC.vetoed())) == TK[:10]   # Skuggan följer hela listan


def test_momo_far_inte_valja_egna_aktier(offline):
    setup(offline)
    tick.main(force=True)
    env = {**os.environ, "STOCKBOT_PORTFOLIO": ""}
    run = lambda *a: subprocess.run([sys.executable, str(C.ROOT / "trade.py"), *a], capture_output=True, text=True, env=env, cwd=C.ROOT)
    for cmd in (("buy", "BOL.ST", "1", "[nyhet] vill ha den"), ("sell", "A01.ST", "all", "tror inte på den"), ("cert", "bull", "^OMX", "2", "500", "[makro] x")):
        r = run("--bot", "momo", *cmd)
        assert r.returncode != 0 and "handlar bara efter månadens lista" in r.stderr
    r = run("--bot", "skugga", "veto", "A01.ST", "en regelbot har ingen runda som kan stryka")
    assert r.returncode != 0 and "regelbot" in r.stderr
    r = run("--bot", "fri", "plan")
    assert r.returncode != 0 and "ingen regelmotor" in r.stderr
    with B.use("momo"):
        assert not L.orders()


def test_varje_veto_mats_mot_ersattaren_till_manadens_slut(offline, capsys):
    setup(offline)
    tick.main(force=True)
    tick.main(force=True)
    with B.use("momo"):
        trade.veto(["A00.ST", "Blankningen har tredubblats och bolaget har skjutit upp rapporten"])
        trade.veto(["A01.ST", "Storägaren säljer hela sin post enligt pressmeddelandet i dag"])
        m = DC.month()
        day = lambda d: f"{m}-{d:02}"
        closes = {"A00.ST": [(day(1), 100.0), (day(28), 80.0)], "A10.ST": [(day(1), 100.0), (day(28), 105.0)],     # rätt: +25 %
                  "A01.ST": [(day(1), 100.0), (day(28), 120.0)], "A11.ST": [(day(1), 100.0), (day(28), 110.0)]}     # fel: −10 %
        for v in DC.vetoes():
            v["ts"] = day(1) + " 10:20"
        DC.VETO.write_text(json.dumps([{**v, "ts": day(1) + " 10:20"} for v in DC.vetoes()]), encoding="utf-8")
        rv = DC.review(closes)
        assert [round(r["gain"], 3) for r in rv["rows"]] == [0.25, -0.1] and (rv["right"], rv["measured"]) == (1, 2)
        assert rv["avg_gain"] == pytest.approx(0.075)
        offline["_series"] = closes
        capsys.readouterr()
        q.veto_review()
        out = capsys.readouterr().out
        assert "Momo" in out and "Skuggan" in out and "1 av 2 egna veton var rätt" in out and "rätt (+25.0%)" in out.replace(",", ".").replace(" %", "%")


def test_varken_momo_eller_skuggan_syns_i_den_publika_panelen(offline):
    setup(offline)
    for _ in range(3):
        tick.main(force=True)
    with B.use("momo"):
        trade.plan()
    report.main()
    public = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert not {"momo", "skugga", "mon"} & set(public["views"]) and not {"momo", "skugga", "mon"} & {b["id"] for b in public["bots"]}
    assert "A00.ST" not in json.dumps({k: v for k, v in public.items() if k != "movers"})          # inget av listan läcker ut
    live = json.loads((C.DASHBOARD / "data-live.json").read_text(encoding="utf-8"))
    assert live["views"]["momo"]["live"] == "Montrose" and live["views"]["momo"]["start_cash"] == 20_000
    assert len(live["views"]["momo"]["pending"]) == 10 and len(live["views"]["skugga"]["positions"]) == 10
    by = {b["id"]: b for b in live["bots"]}
    assert by["momo"]["kind"] == "hybrid" and by["momo"]["live"] == "Montrose" and by["skugga"]["live"] is None
    assert by["momentum"]["name"] == "Trendy" and by["momo"]["name"] == "Momo"


def test_listans_aktier_far_nyheter_fast_de_inte_bevakas(offline, monkeypatch):
    from bot import data as D
    setup(offline)
    tick.main(force=True)
    calls = []

    def yahoo(tk, days=2):
        calls.append(tk)
        return [{"source": "Yahoo", "title": f"{tk} höjer prognosen", "link": f"https://example.com/{tk}", "published": ""}]
    monkeypatch.setattr(D, "fetch_ticker_news", yahoo)
    assert DC.news(force=True) == DC.TOP + DC.NEWS_EXTRA and sorted(calls) == TK[:15]
    assert DC.news() == 0 and len(calls) == 15                        # högst en gång i timmen
    rows = store.connect().execute("SELECT ticker, title FROM news WHERE ticker='A03.ST'").fetchall()
    assert [r["title"] for r in rows] == ["A03.ST höjer prognosen"]
    assert "A03.ST" in DC.news_tickers() and "A20.ST" not in DC.news_tickers()


def test_avslut_utan_vantande_forslag_och_praktiskt_veto(offline, capsys):
    """Granskningens fynd: resten av ett delavslut och ett makulerat förslag som ändå godkändes ska gå att bokföra,
    ett veto före första köpet ska synas i eval, och ett praktiskt veto räknas inte som omdöme."""
    setup(offline)
    tick.main(force=True)
    with B.use("momo"):
        trade.plan()
        o = waiting()[0]
        tk, n = o["ticker"], int(o["qty"])
        trade.filled([o["id"], "100", "1"])                           # bara en aktie gick igenom
        assert L.state()[1][tk]["qty"] == 1
        trade.booked(["KÖP", tk.replace(".ST", ""), str(n - 1), "101"])   # resten kom senare
        assert L.state()[1][tk]["qty"] == n
        with pytest.raises(SystemExit):
            trade.booked(["SÄLJ", tk, str(n + 5), "100"])             # mer än bokföringen äger
        assert not [x for x in waiting() if x["ticker"] == tk]        # den misslyckade avstämningen lämnar ingen order
        other = waiting()[0]["ticker"]
        trade.veto([other, "Går inte att handla hos Montrose", "--praktiskt"])
        v = DC.vetoes()[-1]
        assert v["own"] is False
        rv = DC.review({v["ticker"]: [(v["ts"][:10], v["price"] * 0.5)], v["replaced_by"]: [(v["ts"][:10], v["repl_price"])]})
        assert rv["n"] == 1 and rv["measured"] == 0                   # syns, men räknas inte
    with B.use("fri"), pytest.raises(SystemExit, match="regelmotor"):
        trade.booked(["KÖP", "BOL", "1", "100"])


def test_veton_syns_i_eval_fore_forsta_affaren_och_halsan_vantar_pa_starten(offline, capsys):
    setup(offline)
    (C.DATA / "bots" / "momo" / "broker.json").unlink()
    assert not [r for r in q.health_rows() if r["name"].startswith("momentumlistan")]
    with B.use("momo"):
        B.connected()
    tick.main(force=True)
    assert [r for r in q.health_rows() if r["name"] == "momentumlistan"]
    with B.use("momo"):
        trade.plan()
        trade.veto([waiting()[0]["ticker"], "Vinstvarning i dag enligt pressmeddelandet"])
        capsys.readouterr()
        q.evaluate()
        out = capsys.readouterr().out
    assert "Inga affärer än" in out and "Veton" in out

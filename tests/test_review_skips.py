"""Boten utvärderar sina egna beslut: det den avstod från mäts mot vad som hände sedan, och skäl som slår index
får större insats."""
import json
from datetime import datetime, timedelta

import pytest

import trade
from bot import config as C, review, store

EQ = [{"ts": "2026-12-01 10:00", "bench_se": "2500", "bench_us": "6000"},
      {"ts": "2026-12-02 17:00", "bench_se": "2500", "bench_us": "6000"},
      {"ts": "2026-12-03 17:00", "bench_se": "2500", "bench_us": "6000"},
      {"ts": "2026-12-04 17:00", "bench_se": "2550", "bench_us": "5700"}]


def sk(ticker, d, price=100.0, ts="2026-12-01 10:00", why="rörelse", i=1):
    return {"id": i, "ts": ts, "ticker": ticker, "dir": d, "price": price, "market": C.market_of(ticker), "why": why, "reason": "test"}


def closes(*px):
    return dict(zip(("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"), px))


def test_avstadd_affar_som_hade_slagit_index_ar_missad():
    [r] = review.skipped([sk("YUBICO.ST", 1)], {"YUBICO.ST": closes(100, 104, 108, 112)}, EQ)
    assert r["move"] == 0.12 and r["edge"] == pytest.approx(0.10) and r["verdict"] == "missad" and r["done"]


def test_ratt_att_avsta_och_jamnt():
    c = {"SVAG.ST": closes(100, 99, 98, 97), "LUGN.ST": closes(100, 101, 102, 102.5)}
    a, b = review.skipped([sk("SVAG.ST", 1), sk("LUGN.ST", 1, i=2)], c, EQ)
    assert a["verdict"] == "rätt att avstå" and a["edge"] == pytest.approx(-0.05)
    assert b["verdict"] == "jämnt"                              # +2,5 % mot index +2 %: inom en rundturs kostnad


def test_avstadd_bear_mats_at_andra_hallet():
    [r] = review.skipped([sk("CRM", -1)], {"CRM": closes(100, 97, 94, 90)}, EQ)       # S&P −5 %, aktien −10 %
    assert r["edge"] == pytest.approx(0.05) and r["verdict"] == "missad"


def test_mats_fran_dagen_efter_och_markeras_som_pagaende():
    assert review.skipped([sk("NY.ST", 1)], {"NY.ST": closes(100)}, EQ) == []          # ingen senare dag än
    [r] = review.skipped([sk("NY.ST", 1)], {"NY.ST": closes(100, 105)}, EQ)
    assert r["days"] == 1 and not r["done"] and r["verdict"] == "missad"
    assert review.skipped([sk("BORTA.ST", 1)], {}, EQ) == []                           # bevakas inte längre


def test_sammanstallning_av_avstadda_per_skal():
    c = {"A.ST": closes(100, 104, 108, 112), "B.ST": closes(100, 99, 98, 97), "C.ST": closes(100, 110, 110, 110)}
    rows = review.skipped([sk("A.ST", 1, why="nyhet"), sk("B.ST", 1, why="insyn", i=2), sk("C.ST", 1, why="nyhet", i=3)], c, EQ)
    s = review.skip_summary(rows)
    assert s["total"] == {"n": 3, "edge": pytest.approx(0.0433, abs=1e-4), "missed": 2, "right": 1}
    assert [(g["name"], g["missed"], g["right"]) for g in s["by_why"]] == [("nyhet", 2, 0), ("insyn", 0, 1)]
    assert review.skip_summary([])["total"] is None


def g(measured, beat, alpha):
    return {"measured": measured, "beat": beat, "alpha": alpha}


def test_insatsnivan_foljer_hur_skalet_har_gatt():
    assert review.level(g(2, 2, 0.05)) == 1                     # för få affärer: start
    assert review.level(g(3, 2, 0.02)) == 2                     # slår index 2 av 3
    assert review.level(g(6, 4, 0.02)) == 3                     # håller i sig över sex affärer
    assert review.level(g(6, 3, 0.02)) == 1                     # bara hälften slog index
    assert review.level(g(3, 1, -0.02)) == 0                    # fungerar inte: halv insats
    assert review.level(g(3, 2, -0.01)) == 1                    # blandat
    assert review.level(g(0, 0, None)) == 1


def test_nyhetsmomentum_ar_ett_eget_skal():
    assert review.reason_class("Nyhetsmomentum: kandidat +11 % mot index på 4x volym, NIST-vägledning") == "nyhetsmomentum"
    assert review.reason_class("nyhet om avtal") == "nyhet"


def test_skip_loggar_kursen_och_bara_forsta_beslutet_per_dag(latest, capsys):
    latest({"CRM": 172.7, "VOLV-B.ST": 345.0})
    trade.skip("crm", "ned", "Avstår Bear CRM: bara 18 min efter öppning, prognos under väntat")
    trade.skip("CRM", "bear", "samma sak en runda senare")
    trade.skip("VOLV-B", "upp", "insynsköp men aktien går sämre än index")
    rows = json.loads(review.SKIPS.read_text(encoding="utf-8"))
    assert [(r["id"], r["ticker"], r["dir"], r["price"], r["why"]) for r in rows] == \
        [(1, "CRM", -1, 172.7, "rapport"), (2, "VOLV-B.ST", 1, 345.0, "insyn")]
    assert "redan loggad idag" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        trade.skip("CRM", "kanske", "x")
    with pytest.raises(SystemExit):
        trade.skip("OKÄND", "upp", "x")


def test_q_visar_avstadda_beslut_och_niva(latest, capsys):
    import q
    from bot import ledger as L
    latest({"YUBICO.ST": 112.0})
    from bot import hours
    back, d = [], datetime.now(C.TZ).date()                # de fyra senaste handelsdagarna: testet ska gå också på en söndag
    while len(back) < 4:
        d -= timedelta(days=1)
        if hours.is_trading_day("SE", d):
            back.append(d.isoformat())
    day = lambda n: back[n - 1]
    review.SKIPS.write_text(json.dumps([sk("YUBICO.ST", 1, ts=day(4) + " 10:00")]), encoding="utf-8")
    for n, px in ((4, 100.0), (3, 104.0), (2, 108.0), (1, 112.0)):
        store.put_signals(day(n) + " 17:00", [{"ticker": "YUBICO.ST", "market": "SE", "last": px, "chg": 0, "rel": 0,
                                               "vs_vwap": 0, "vol_ratio": 1, "trend5": 0}])
    import csv
    with L.EQUITY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "bench_se", "bench_us"])
        w.writeheader()
        w.writerows({"ts": day(n) + " 17:00", "bench_se": 2500, "bench_us": 6000} for n in (4, 3, 2, 1))
    rv = review.run(json.loads((C.DATA / "latest.json").read_text(encoding="utf-8")))
    assert rv["skips"]["total"]["missed"] == 1 and rv["skips"]["rows"][0]["edge"] == pytest.approx(0.12)
    q.evaluate()
    out = capsys.readouterr().out
    assert "Avstådda beslut" in out and "missad" in out and "YUBICO" in out


# --- efter försäljning ---------------------------------------------------------------------------------

def sell(ticker, price, reason, ts="2026-12-01 10:00"):
    return {"ts": ts, "ticker": ticker, "side": "SÄLJ", "qty": "1", "price": str(price), "reason": reason}


@pytest.mark.parametrize("reason, kind", [
    ("Stopp: 83.55 under -4% från inköpspris", "stopp"),
    ("Vinstskydd: 106.06 under 106.44, toppen var +12.5%", "vinstskydd"),
    ("Mål: +8.1% från inköp, målet var +8%", "mål"),
    ("Villkor: EQT 284.00 under säljnivån 284.00", "villkor"),
    ("Skälet [styrka] gäller inte längre: Barclays säljrek", "eget beslut"),
    ("", "eget beslut"),
])
def test_saljskal_ur_texten(reason, kind):
    assert review.sale_class(reason) == kind


def test_salt_aktie_som_fortsatte_upp_var_for_tidigt():
    [r] = review.after_sales([sell("EQT.ST", 100, "Villkor: under säljnivån")], {}, {"EQT.ST": closes(100, 104, 108, 112)}, EQ, None)
    assert r["edge"] == pytest.approx(0.10) and r["verdict"] == "för tidigt" and r["why"] == "villkor"


def test_salt_derivat_mats_pa_underliggande_och_bear_at_andra_hallet():
    reg = {"BULL-META-X2-1": {"kind": "cert", "direction": "bull", "underlying": "META", "lev": 2},
           "BEAR-ORCL-X2-1": {"kind": "cert", "direction": "bear", "underlying": "ORCL", "lev": 2}}
    c = {"META": closes(600, 610, 620, 630), "ORCL": closes(100, 103, 106, 110)}     # S&P −5 % till 4/12
    at = {"META": 600.0, "ORCL": 100.0}
    bull, bear = review.after_sales([sell("BULL-META-X2-1", 106, "Vinstskydd: …"), sell("BEAR-ORCL-X2-1", 105, "Mål: +15%")],
                                    reg, c, EQ, lambda tk, ts: at[tk])
    assert bull["ticker"] == "META" and bull["edge"] == pytest.approx(0.10) and bull["verdict"] == "för tidigt"
    assert bear["ticker"] == "ORCL" and bear["edge"] == pytest.approx(-0.15) and bear["verdict"] == "rätt att sälja"
    s = review.skip_summary([bull, bear])
    assert (s["total"]["missed"], s["total"]["right"]) == (1, 1)


def test_kurs_vid_saljet_ur_tickarna():
    rows = {"META": [("2026-12-01 15:45", 600.0), ("2026-12-01 16:00", 605.0), ("2026-12-01 16:15", 610.0)]}
    assert review.price_at(rows, "META", "2026-12-01 16:05") == 605.0
    assert review.price_at(rows, "META", "2026-12-01 15:30") == 600.0      # före första ticken: den första
    assert review.price_at(rows, "NVDA", "2026-12-01 16:05") is None
    assert review.closes_from(rows) == {"META": {"2026-12-01": 610.0}}


# --- per marknad, och hur sent köpet kom ---------------------------------------------------------------

def _pos(ticker, market, alpha, kind="aktie", why="relativ styrka", opened="2026-12-15 16:00", d=1, und=None):
    return {"ticker": ticker, "kind": kind, "market": market, "why": why, "pnl": alpha * 1000, "alpha": alpha,
            "opened": opened, "dir": d, "und": und or ticker}


def test_eval_delas_per_marknad():
    """V51: relativ styrka gick dåligt i Stockholm och bra i USA, och det syntes inte i summan per skäl."""
    rows = [_pos("BOL.ST", "SE", -0.04), _pos("ABB.ST", "SE", -0.03), _pos("BULL-META-X2-1", "US", 0.05, kind="certifikat"),
            _pos("NVDA", "US", 0.01, why="nyhet")]
    se, us = review.summary(rows)["by_market"]
    assert (se["name"], se["n"], se["beat"], se["alpha"]) == ("Stockholm", 2, 0, -0.035)
    assert (us["market"], us["n"], us["beat"]) == ("US", 2, 2)
    assert [(g["name"], g["n"]) for g in us["by_kind"]] == [("certifikat", 1), ("aktie", 1)]
    assert {g["name"]: g["alpha"] for g in us["by_why"]} == {"relativ styrka": 0.05, "nyhet": 0.01}
    assert [g["alpha"] for g in se["by_why"]] == [-0.035]
    sk_rows = review.skipped([sk("YUBICO.ST", 1, i=1), sk("NVDA", 1, i=2)],
                             {"YUBICO.ST": closes(100, 104, 108, 112), "NVDA": closes(100, 100, 100, 90)}, EQ)
    mk = {m["market"]: m for m in review.skip_summary(sk_rows)["by_market"]}
    assert mk["SE"]["missed"] == 1 and mk["US"]["right"] == 1 and mk["US"]["by_why"][0]["name"] == "rörelse"


def test_positionen_bar_marknad_underliggande_och_hall():
    trades = [{"ts": "2026-12-15 16:00", "ticker": "BEAR-NVDA-X2-1", "kind": "cert", "market": "SE", "side": "KÖP", "qty": "5",
               "price": "100", "currency": "SEK", "gross_sek": "500", "courtage_sek": "1", "fx_fee_sek": "0", "reason": "[nyhet] x"}]
    [p] = review.positions(trades, EQ, {"BEAR-NVDA-X2-1": 110.0}, {}, {"BEAR-NVDA-X2-1": {"kind": "cert", "direction": "BEAR", "underlying": "NVDA", "lev": 2}})
    assert (p["market"], p["und"], p["dir"], p["index"]) == ("US", "NVDA", -1, "S&P 500")


def test_hur_sent_kom_jag_in():
    def sig(ts, ticker, chg, t5=None):
        return {"ts": ts, "ticker": ticker, "market": C.market_of(ticker), "last": 100.0, "chg": chg, "rel": chg, "vs_vwap": 0.0,
                "vol_ratio": 1.0, "trend5": t5}
    for ts, chg in (("2026-12-15 15:45", 0.06), ("2026-12-15 16:00", 0.08), ("2026-12-15 21:45", 0.10)):
        store.put_signals(ts, [sig(ts, "NVDA", chg, 0.15), sig(ts, "BOL.ST", chg / 4), sig(ts, "TSLA", -chg)])
    rows = review.entry_timing([_pos("NVDA", "US", -0.02), _pos("BOL.ST", "SE", 0.01), _pos("UTANFOR.ST", "SE", 0.0),
                                _pos("BEAR-TSLA-X2-1", "US", 0.03, d=-1, und="TSLA")])
    nvda, bol, ute, bear = rows
    assert (nvda["pre"], nvda["rest"], nvda["share"], nvda["t5"]) == (0.08, 0.02, 0.8, 0.15)   # 80 % av dagens rörelse var gjord
    assert (bol["pre"], bol["rest"], bol["share"]) == (0.02, 0.005, 0.8)
    assert "pre" not in ute                                              # inga nyckeltal: hoppas över
    assert (bear["pre"], bear["rest"]) == (0.08, 0.02)                   # en bear räknas åt sitt håll: aktien hade fallit 8 %
    ts = review.timing_summary(rows)
    assert ts["n"] == 3 and ts["late"]["n"] == 2 and ts["early"] == {"n": 1, "alpha": 0.01, "beat": 1, "measured": 1}
    assert ts["late"]["alpha"] == 0.005 and ts["share"] == 0.8
    assert review.timing_summary([_pos("UTANFOR.ST", "SE", 0.0)]) is None


def test_skip_kraver_tagg_sa_att_skalet_inte_gissas():
    """"Ingen rapport eller insyn bakom" räknades som insyn."""
    import os
    import subprocess
    import sys
    from bot import config as C
    r = subprocess.run([sys.executable, str(C.ROOT / "trade.py"), "skip", "ASTS", "upp", "Ingen rapport eller insyn bakom"],
                       capture_output=True, text=True, env={**os.environ})
    assert r.returncode != 0 and "hakparentes" in r.stderr
    assert review.reason_class("[rörelse] Ingen rapport eller insyn bakom") == "rörelse"


def test_utfall_per_hypotes_ur_motiveringen():
    """V53: Termy räknade utfallet per hypotes för hand. En affär som nämner två hypoteser räknas i båda."""
    pos = [{"reason": "[övrigt] H5: kvällstrigger (H8 utan vinstskydd)", "pnl": -52.0, "alpha": -0.099},
           {"reason": "[insyn] Regel 1 och H1", "pnl": 35.0, "alpha": 0.04},
           {"reason": "[styrka] Regel 3", "pnl": 10.0, "alpha": 0.01}]
    sk = [{"reason": "[övrigt] H5: för sent", "edge": 0.02, "verdict": "missad", "done": True, "why": "övrigt", "market": "US"},
          {"reason": "[rapport] H12 tema", "edge": -0.03, "verdict": "rätt att avstå", "done": False, "why": "rapport", "market": "SE"}]
    rows = {h["name"]: h for h in review.by_hypothesis(pos, sk)}
    assert list(rows) == ["H1", "H5", "H8", "H12"]
    assert rows["H5"]["bought"]["n"] == 1 and rows["H5"]["bought"]["pnl"] == -52.0
    assert rows["H5"]["skipped"]["n"] == 1 and rows["H5"]["skipped"]["missed"] == 1
    assert rows["H8"]["bought"]["alpha"] == -0.099 and rows["H8"]["skipped"] is None
    assert rows["H12"]["bought"] is None and rows["H12"]["skipped"]["right"] == 1 and rows["H12"]["open"] == 1
    assert review.hypotheses("HH5 och H10, inte H") == ["H10"]

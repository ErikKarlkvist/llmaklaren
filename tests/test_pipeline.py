"""Hela kedjan utan nätverk: tick fyller order och sätter stopp, report bygger data.json som panelen läser."""
import json

import pytest

import report
import tick
import trade
from bot import config as C, ledger as L


def test_tick_fyller_order_och_skriver_latest(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    cash, pos = L.state()
    assert pos["BOL.ST"]["qty"] == 5
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert latest["fx"]["USD"] == pytest.approx(10.0)
    assert {s["ticker"] for s in latest["signals"]} >= {"BOL.ST", "NVDA"}
    assert len(L.equity_rows()) == 1


def test_tick_satter_stopp(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    trade.exit_plan(["BOL", "--stopp", "4"])                        # stoppet är botens eget val
    offline["BOL.ST"] = 480.0 * (1 - C.STOP_LOSS_PCT) - 1          # under stoppen
    tick.main(force=True)
    sells = [o for o in L.orders() if o["side"] == "SÄLJ"]
    assert sells and sells[0]["reason"].startswith("Stopp")


def test_report_bygger_allt_panelen_laser(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    trade.exit_plan(["BOL", "--stopp", "4"])
    report.main()
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    for key in ["generated", "markets", "fx", "cash", "equity", "total_return", "day_return", "month", "month_pnl",
                "goal", "tier", "bench_se", "bench_us", "fees_paid", "positions", "trades", "pending", "equity_series",
                "triggers", "macro", "learn", "handover", "sources", "earnings", "shorts", "movers", "rules",
                "strategy_md", "features_md", "reflection_md", "journal_md", "scripts", "bot", "tips", "talk"]:
        assert key in d, key
    [p] = d["positions"]
    assert p["ticker"] == "BOL.ST" and p["stop"] == pytest.approx(p["avg"] * (1 - C.STOP_LOSS_PCT), abs=0.01)
    assert d["equity"] == pytest.approx(d["cash"] + p["value"], abs=0.5)
    # riktiga dashboard/data.json ska aldrig ha rörts
    assert C.DASHBOARD != C.ROOT / "dashboard"

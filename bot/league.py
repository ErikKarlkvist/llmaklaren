"""Botligan: alla botar sida vid sida, var och en mätt från sin egen start mot index under samma tid.
Används av `q.py bots` och av report.py (data.json: `bots`). Läser varje bots bokföring men ändrar ingenting."""
import json
import re
from datetime import datetime

from . import bots as B, config as C, instruments as I, ledger as L


def prices_from(latest: dict) -> tuple[dict, dict]:
    prices = {s["ticker"]: s["last"] for s in latest.get("signals", [])}
    for m, v in latest.get("markets", {}).items():
        if v.get("bench"):
            prices[C.MARKETS[m]["benchmark"]] = v["bench"]
    prices.update(latest.get("extra") or {})       # de andra botarnas innehav utanför bevakningslistan
    return prices, latest.get("fx", {})


def _last_journal(n=1):
    p = C.bot_dir() / "journal.md"
    if not p.exists():
        return []
    parts = [e.strip() for e in re.split(r"\n(?=\*\*\d{4}-\d\d-\d\d \d\d:\d\d\*\*)", p.read_text(encoding="utf-8")) if e.strip()]
    return parts[-n:]


def _json(name):
    try:
        return json.loads((C.bot_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _daily(rows):
    """En punkt per dag (dagens sista), för jämförelsegrafen."""
    out = {}
    for r in rows:
        out[r["ts"][:10]] = r
    return list(out.values())


def one(bot: str, latest: dict, base_prices: dict, fx: dict) -> dict:
    with B.use(bot):
        prices = dict(base_prices)
        cash, pos = L.state()
        reg = I.load()
        for iid in set(pos) & set(reg):
            q = I.quote(iid, reg[iid], prices, fx)
            if q is not None:
                prices[iid] = q
        # en bot som ännu inte är med i en tick står på startkapitalet
        equity = round(cash + L.value(pos, prices, fx), 2)
        rows = L.equity_rows()
        trades = L.trades()
        month = datetime.now(C.TZ).strftime("%Y-%m")
        prev = [r for r in rows if r["ts"] < month]
        m_start = float(prev[-1]["equity"]) if prev else B.start_cash()

        def bench(col, m):
            first = next((float(r[col]) for r in rows if r.get(col)), None)
            last = (latest.get("markets", {}).get(m) or {}).get("bench")
            return round(last / first - 1, 4) if first and last else None

        se, us = bench("bench_se", "SE"), bench("bench_us", "US")
        mix = round((se + us) / 2, 4) if se is not None and us is not None else None
        ret = round(equity / B.start_cash() - 1, 4)
        positions = []
        for tk, p in pos.items():
            px = prices.get(tk, p["avg_local"])
            val = px * p["qty"] * L.fx_rate(p["currency"], fx)
            positions.append({"ticker": tk, "kind": p["kind"], "qty": p["qty"], "value": round(val, 2),
                              "pnl_pct": round(val / p["cost_sek"] - 1, 4) if p["cost_sek"] else None})
        meta = B.BOTS[bot]
        return {
            "id": bot, "name": meta["name"], "kind": meta["kind"], "risk": meta["risk"], "strategy": meta["strategy"],
            "live": B.live(bot), "start_cash": B.start_cash(),
            "start": rows[0]["ts"][:10] if rows else None, "equity": equity, "cash": round(cash, 2), "return": ret,
            "month_pnl": round(equity - m_start, 2), "bench_se": se, "bench_us": us, "bench_mix": mix,
            "alpha": round(ret - mix, 4) if mix is not None and rows else None,
            "trades": len(trades), "fees": round(sum(float(t["courtage_sek"]) + float(t["fx_fee_sek"]) for t in trades), 2),
            "positions": sorted(positions, key=lambda r: -r["value"]),
            "last_note": (_last_journal() or [""])[0][:400],
            "lines": [re.sub(r"\|\s*\w+\s*$", "", l["text"]) for l in (_json("bot.json").get("lines") or [])][:5],
            "lines_at": _json("bot.json").get("written"),
            "series": [{"d": r["ts"][:10], "eq": float(r["equity"])} for r in _daily(rows)],
        }


def standings(latest: dict) -> list[dict]:
    base, fx = prices_from(latest)
    out = []
    for b in B.ORDER:
        try:
            out.append(one(b, latest, base, fx))
        except Exception as ex:                 # en trasig bot får inte fälla panelen
            out.append({"id": b, "name": B.BOTS[b]["name"], "kind": B.BOTS[b]["kind"], "error": str(ex)[:200]})
    return out

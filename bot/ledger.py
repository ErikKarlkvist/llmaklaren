"""CSV-bokföring i SEK: ordrar, affärer och portföljvärde. Allt härleds från trades.csv.
Utländska affärer växlas automatiskt (Avanza-modell): courtage i lokal valuta plus 0,25 % växlingsavgift."""
import csv
import uuid
from datetime import datetime

from . import bots as B, cloud, config as C, hours, instruments as I

# Bokföringen är per bot (data/ för Termy, data/bots/<id>/ för övriga; i molnläge kolumnen portfolio)
ORDERS = C.BotPath("orders.csv")
TRADES = C.BotPath("trades.csv")
EQUITY = C.BotPath("equity.csv")

ORDER_COLS = ["id", "created", "ticker", "side", "qty", "amount", "reason", "status", "filled", "note"]
TRADE_COLS = ["ts", "order_id", "ticker", "kind", "market", "side", "qty", "price", "currency", "fx",
              "gross_sek", "courtage_sek", "fx_fee_sek", "cash_after", "avanza", "reason"]
EQUITY_COLS = ["ts", "cash", "positions_value", "equity", "bench_se", "bench_us", "usdsek"]
COLS = {"orders": ORDER_COLS, "trades": TRADE_COLS, "equity": EQUITY_COLS}      # i molnläge är filnamnet tabellnamnet


def _read(path):
    if cloud.enabled():
        return cloud.table_read(path.stem, COLS[path.stem])
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write(path, cols, rows):
    if cloud.enabled():
        return cloud.orders_write(cols, rows) if path.stem == "orders" else None
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _append(path, cols, row):
    if cloud.enabled():
        return cloud.table_append(path.stem, cols, row)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        if new:
            w.writeheader()
        w.writerow(row)


def fx_rate(currency: str, fx: dict) -> float:
    return 1.0 if currency == "SEK" else float(fx[currency])


def costs(market: str, gross_local: float, fx: float):
    """Courtage och växlingsavgift i SEK för en affär."""
    foreign = C.MARKETS[market]["currency"] != "SEK"
    own = B.fees()
    if own:                                        # en riktig mäklares prislista: golv och tak i SEK
        courtage = max(own["min_sek"], gross_local * fx * own["rate"])
        cap = own.get("max_sek", {}).get(market)
        courtage = min(courtage, cap) if cap else courtage
        return round(courtage, 2), round(gross_local * fx * own["fx"] if foreign else 0.0, 2)
    rate, minimum = C.COURTAGE[market]
    courtage = max(minimum, gross_local * rate) * fx
    fx_fee = gross_local * fx * C.FX_FEE if foreign else 0.0
    return round(courtage, 2), round(fx_fee, 2)


def orders():
    return _read(ORDERS)


def trades():
    return _read(TRADES)


def equity_rows():
    return _read(EQUITY)


def state():
    """Kassa (SEK) och positioner från affärshistoriken.
    cost_sek inkluderar avgifter (för resultat), cost_local exkluderar dem (för stopp)."""
    cash = B.start_cash()
    pos: dict[str, dict] = {}
    for t in trades():
        qty = int(t["qty"])
        gross, fee = float(t["gross_sek"]), float(t["courtage_sek"]) + float(t["fx_fee_sek"])
        p = pos.setdefault(t["ticker"], {"qty": 0, "cost_sek": 0.0, "cost_local": 0.0, "opened": t["ts"],
                                         "market": t["market"], "currency": t["currency"],
                                         "kind": t.get("kind") or "stock"})
        if t["side"] == "KÖP":
            cash -= gross + fee
            if p["qty"] == 0:
                p["opened"] = t["ts"]
            p["qty"] += qty
            p["cost_sek"] += gross + fee
            p["cost_local"] += float(t["price"]) * qty
        else:
            cash += gross - fee
            share = qty / p["qty"] if p["qty"] else 0
            p["cost_sek"] -= p["cost_sek"] * share
            p["cost_local"] -= p["cost_local"] * share
            p["qty"] -= qty
    out = {}
    for k, v in pos.items():
        if v["qty"] > 0:
            out[k] = {**v, "avg_sek": v["cost_sek"] / v["qty"], "avg_local": v["cost_local"] / v["qty"]}
    return round(cash, 2), out


def value(pos: dict, prices: dict, fx: dict) -> float:
    return sum(p["qty"] * prices.get(t, p["avg_local"]) * fx_rate(p["currency"], fx) for t, p in pos.items())


def add_order(ticker, side, qty, reason, amount="", note=""):
    """qty = antal (aktier, certifikat, kontrakt). För köp av certifikat/minis anges amount (SEK) och qty=0."""
    o = {"id": uuid.uuid4().hex[:8], "created": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"),
         "ticker": ticker, "side": side, "qty": qty, "amount": amount, "reason": reason, "status": "väntar",
         "filled": "", "note": note}
    _append(ORDERS, ORDER_COLS, o)
    return o


def cancel_orders(ids, note) -> int:
    """Makulerar väntande order (t.ex. ett villkorat köp vars tid gått ut). Ger antalet."""
    rows, n = orders(), 0
    for o in rows:
        if o["id"] in ids and o["status"] == "väntar":
            o.update(status="makulerad", note=note)
            n += 1
    if n:
        _write(ORDERS, ORDER_COLS, rows)
    return n


def fill_pending(prices: dict[str, float], fx: dict, hold=()) -> list[dict]:
    """Fyller väntande ordrar på denna körnings kurs (nästa cykel efter beslutet), med slippage.
    Ordrar i en stängd marknad väntar kvar till nästa tick då den är öppen.
    prices innehåller både aktier (lokal valuta) och derivat (SEK per enhet).
    `hold`: villkorade köp vars villkor inte är uppfyllda än (bot/conds.py). De väntar kvar."""
    rows = orders()
    filled = []
    now = datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M")
    reg = I.load()
    broker = B.live()
    for o in rows:
        if o["status"] != "väntar":
            continue
        if broker:                                    # riktigt konto: bara ett verkligt avslut bokförs (fill_real)
            o["note"] = approval_note(broker)
            continue
        if o["id"] in hold:
            o["note"] = "väntar på villkor"           # samma text som conds.HELD
            continue
        spec = reg.get(o["ticker"])
        kind = spec["kind"] if spec else "stock"
        if spec:
            mkt, cur, open_ok = "SE", "SEK", I.tradable(spec, hours.is_open)
        else:
            mkt = C.market_of(o["ticker"])
            cur, open_ok = C.MARKETS[mkt]["currency"], hours.is_open(mkt)
        expired = bool(spec and spec["kind"] == "option" and o["side"] == "SÄLJ" and I.years_to_expiry(spec) == 0)
        if not open_ok and not expired:            # en förfallen option avräknas på förfallodagens kurs, inte nästa öppning
            o["note"] = "väntar på öppen marknad"
            continue
        px = prices.get(o["ticker"])
        if px is None:
            o["note"] = "ingen kurs, försöker igen"
            continue
        slip = I.slippage(spec) if spec else C.SLIPPAGE
        if spec and spec["kind"] == "option" and I.years_to_expiry(spec) == 0:
            slip = 0.0                                   # lösen vid förfall
        rate = fx_rate(cur, fx)
        cash, pos = state()
        if o["side"] == "KÖP":
            price = round(px * (1 + slip), 4)
            qty = int(o["qty"] or 0)
            if not qty and o.get("amount"):
                qty = int(float(o["amount"]) // price)
            if qty <= 0:
                o.update(status="avvisad", note="beloppet räcker inte till en enhet")
                continue
            gross = round(price * qty * rate, 2)
            fee, fxfee = costs(mkt, price * qty, rate)
            if gross + fee + fxfee > cash:
                o.update(status="avvisad", note=f"för lite kassa ({cash:.2f})")
                continue
            cash_after = cash - gross - fee - fxfee
        else:
            qty = int(o["qty"])
            held = pos.get(o["ticker"], {}).get("qty", 0)
            if held < qty:
                o.update(status="avvisad", note=f"äger bara {held}")
                continue
            price = round(px * (1 - slip), 4)
            gross = round(price * qty * rate, 2)
            fee, fxfee = costs(mkt, price * qty, rate) if gross > 0 else (0.0, 0.0)
            cash_after = cash + gross - fee - fxfee
        if spec and o["side"] == "KÖP":
            I.on_fill(o["ticker"], prices, fx)
            spec = I.get(o["ticker"])
        avanza = (I.describe(o["ticker"], spec, o["side"], qty, price, gross) if spec
                  else I.describe_stock(o["ticker"], o["side"], qty, price, cur))
        t = {"ts": now, "order_id": o["id"], "ticker": o["ticker"], "kind": kind, "market": mkt, "side": o["side"],
             "qty": qty, "price": price, "currency": cur, "fx": round(rate, 4), "gross_sek": gross,
             "courtage_sek": fee, "fx_fee_sek": fxfee, "cash_after": round(cash_after, 2),
             "avanza": avanza, "reason": o["reason"]}
        _append(TRADES, TRADE_COLS, t)
        o.update(status="fylld", filled=now, note="", qty=qty)
        filled.append(t)
    _write(ORDERS, ORDER_COLS, rows)
    return filled


def approval_note(broker: str) -> str:
    return f"väntar på godkännande hos {broker}"


def fill_real(order_id: str, price: float, fx: dict, qty: int | None = None, courtage: float | None = None) -> dict:
    """Bokför ett verkligt avslut hos mäklaren för en väntande order: kursen som faktiskt gällde, utan slippage.
    `qty` om bara en del gick igenom, `courtage` i SEK om det är känt (annars räknas det ur botens prislista)."""
    rows = orders()
    o = next((r for r in rows if r["id"] == order_id and r["status"] == "väntar"), None)
    if o is None:
        raise ValueError("hittade ingen väntande order med det id:t")
    if I.load().get(o["ticker"]):
        raise ValueError("bara aktier och börshandlade fonder kan bokföras som verkliga avslut")
    qty = int(qty or o["qty"] or 0)
    if qty <= 0 or price <= 0:
        raise ValueError("antal och kurs måste vara större än noll")
    mkt = C.market_of(o["ticker"])
    cur = C.MARKETS[mkt]["currency"]
    rate = fx_rate(cur, fx)
    cash, pos = state()
    price = round(float(price), 4)
    gross = round(price * qty * rate, 2)
    fee, fxfee = costs(mkt, price * qty, rate)
    if courtage is not None:
        fee = round(float(courtage), 2)
    if o["side"] == "KÖP":
        cash_after = cash - gross - fee - fxfee
    else:
        held = pos.get(o["ticker"], {}).get("qty", 0)
        if held < qty:
            raise ValueError(f"bokföringen äger bara {held}")
        cash_after = cash + gross - fee - fxfee
    now = datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M")
    t = {"ts": now, "order_id": o["id"], "ticker": o["ticker"], "kind": "stock", "market": mkt, "side": o["side"],
         "qty": qty, "price": price, "currency": cur, "fx": round(rate, 4), "gross_sek": gross,
         "courtage_sek": fee, "fx_fee_sek": fxfee, "cash_after": round(cash_after, 2),
         "avanza": I.describe_stock(o["ticker"], o["side"], qty, price, cur), "reason": o["reason"]}
    _append(TRADES, TRADE_COLS, t)
    o.update(status="fylld", filled=now, note=f"verkligt avslut hos {B.live() or 'mäklaren'}", qty=qty)
    _write(ORDERS, ORDER_COLS, rows)
    return t


def snapshot(prices, fx, bench_se, bench_us):
    cash, pos = state()
    val = value(pos, prices, fx)
    row = {"ts": datetime.now(C.TZ).strftime("%Y-%m-%d %H:%M"), "cash": cash,
           "positions_value": round(val, 2), "equity": round(cash + val, 2),
           "bench_se": round(bench_se, 2) if bench_se else "", "bench_us": round(bench_us, 2) if bench_us else "",
           "usdsek": round(fx.get("USD", 0), 4) or ""}
    _append(EQUITY, EQUITY_COLS, row)
    return row


def migrate_equity():
    """Engångsmigrering från gamla kolumnen 'benchmark' (OMXS30)."""
    rows = equity_rows()
    if rows and "benchmark" in rows[0]:
        for r in rows:
            r["bench_se"] = r.pop("benchmark")
            r.setdefault("bench_us", "")
            r.setdefault("usdsek", "")
        _write(EQUITY, EQUITY_COLS, rows)

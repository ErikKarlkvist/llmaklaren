"""Hävstång och optioner, simulerade utifrån underliggande kurs (Yahoo).

Typer, så som de finns på Avanza:
- cert: dagligt hävstångscertifikat (BULL/BEAR X2/X3/X5). Hävstången nollställs varje dag, med ett litet
  avdrag per dag. Handlas i SEK under Stockholms börstid.
- mini: mini future (MINI L/MINI S). Fast finansieringsnivå, ingen daglig nollställning, knock-out nära nivån.
- option: köpt köp- eller säljoption på Nasdaq Stockholm (OMXS30 eller svenska storbolag), 100 aktier per
  kontrakt. Prissätts med Black–Scholes på historisk volatilitet plus 15 %, och köps och säljs med 2 % spread.

Simuleringen är en uppskattning, inte emittentens riktiga kurs. Avanzas exakta serie (t.ex. "BULL NVDA X3 AVA 4")
väljs när man lägger ordern.
"""
import json
import math
from datetime import date, datetime, timedelta

import yfinance as yf

from . import config as C

REG = C.BotPath("instruments.json")     # per bot: samma id kan betyda olika instrument i två portföljer
NOMINAL = 100.0              # startkurs per certifikat i simuleringen
DAILY_FEE = 0.0001           # ca 2,5 % per år för certifikat och minis
CERT_SLIP = 0.002            # spread 0,2 % mot oss
OPT_SPREAD = 0.02            # 2 % mot oss
OPT_MULT = 100
RATE = 0.02
VOL_PREMIUM = 1.15
MINI_STOP_BUFFER = 0.03      # knock-out 3 % från finansieringsnivån
MINI_MAX_UNIT = 200.0        # paritet (1, 10, 100 …) väljs så att en mini kostar högst så här mycket per enhet
MONTHS_CALL, MONTHS_PUT = "ABCDEFGHIJKL", "MNOPQRSTUVWX"
NAMES = {"^OMX": "OMXS30"}


def load():
    return json.loads(REG.read_text(encoding="utf-8")) if REG.exists() else {}


def save(reg):
    REG.parent.mkdir(parents=True, exist_ok=True)
    REG.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")


def get(iid):
    return load().get(iid)


def short(tk):
    return NAMES.get(tk, tk.replace(".ST", "").replace("-", " "))


def und_currency(und):
    return C.MARKETS[C.market_of(und)]["currency"]


def _fx(und, fx):
    cur = und_currency(und)
    return 1.0 if cur == "SEK" else float(fx[cur])


def _next_id(prefix):
    reg = load()
    n = 1
    while f"{prefix}-{n}" in reg:
        n += 1
    return f"{prefix}-{n}"


def register(iid, spec):
    reg = load()
    reg.setdefault(iid, spec)
    save(reg)
    return iid


# --- skapa instrument -----------------------------------------------------------------------------

def make_cert(direction, und, lev):
    direction = direction.upper()
    assert direction in ("BULL", "BEAR") and lev in (2, 3, 5), "BULL/BEAR och X2, X3 eller X5"
    iid = _next_id(f"{direction}-{short(und).replace(' ', '')}-X{lev}")
    return register(iid, {"kind": "cert", "direction": direction, "underlying": und, "lev": lev})


def parity_for(unit_sek: float | None) -> int:
    """Riktiga minis har paritet: en MINI L TSLA kan avse en tiondels aktie. Minsta paritet som ger högst MINI_MAX_UNIT kr."""
    p = 1
    while unit_sek and unit_sek / p > MINI_MAX_UNIT and p < 10_000:
        p *= 10
    return p


def make_mini(direction, und, lev, unit_sek=None):
    """unit_sek: värdet av en mini med paritet 1, i kr (underliggande / hävstång). Avgör pariteten."""
    direction = direction.upper()
    assert direction in ("LONG", "SHORT") and 1.5 <= lev <= 10, "LONG/SHORT och hävstång 1,5–10"
    iid = _next_id(f"MINI{'L' if direction == 'LONG' else 'S'}-{short(und).replace(' ', '')}")
    return register(iid, {"kind": "mini", "direction": direction, "underlying": und, "lev": lev, "parity": parity_for(unit_sek)})


def third_friday(y, m):
    d = date(y, m, 15)
    return d + timedelta((4 - d.weekday()) % 7)


def make_option(right, und, strike, ym):
    right = right.upper()
    assert right in ("PUT", "CALL"), "PUT eller CALL"
    assert und == "^OMX" or und in C.WATCHLIST_SE, "Optioner finns bara på OMXS30 och svenska aktier"
    y, m = map(int, ym.split("-"))
    exp = third_friday(y, m)
    letter = (MONTHS_PUT if right == "PUT" else MONTHS_CALL)[m - 1]
    k = int(strike) if float(strike).is_integer() else strike
    iid = f"{short(und).replace(' ', '')}{y % 10}{letter}{k}"
    return register(iid, {"kind": "option", "right": right, "underlying": und, "strike": float(strike),
                          "expiry": exp.isoformat()})


# --- prissättning ----------------------------------------------------------------------------------

_daily_cache: dict = {}


def daily(und, start: date):
    key = (und, start)
    if key not in _daily_cache:
        df = yf.download(und, start=(start - timedelta(days=45)).isoformat(), interval="1d",
                         progress=False, auto_adjust=False)
        closes = df["Close"]
        if hasattr(closes, "columns"):
            closes = closes.iloc[:, 0]
        _daily_cache[key] = [(i.date(), float(v)) for i, v in closes.dropna().items()]
    return _daily_cache[key]


def vol(und):
    rows = daily(und, date.today())[-21:]
    rets = [math.log(b[1] / a[1]) for a, b in zip(rows, rows[1:])]
    if len(rets) < 5:
        return 0.3
    mean = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))
    return sd * math.sqrt(252) * VOL_PREMIUM


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def black_scholes(S, K, T, sigma, right):
    if T <= 0:
        return max(0.0, (K - S) if right == "PUT" else (S - K))
    d1 = (math.log(S / K) + (RATE + sigma ** 2 / 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    if right == "CALL":
        return S * _ncdf(d1) - K * math.exp(-RATE * T) * _ncdf(d2)
    return K * math.exp(-RATE * T) * _ncdf(-d2) - S * _ncdf(-d1)


def years_to_expiry(spec, now=None):
    now = now or datetime.now(C.TZ)
    exp = datetime.combine(date.fromisoformat(spec["expiry"]), datetime.min.time(), C.TZ).replace(hour=17, minute=25)   # Stockholms stängning
    return max(0.0, (exp - now).total_seconds() / (365 * 86400))


def quote(iid, spec, prices, fx):
    """Mittkurs per enhet i SEK (option: per kontrakt). None om underliggande saknar kurs."""
    und = spec["underlying"]
    S = prices.get(und)
    if S is None:
        return None
    k = spec["kind"]
    if k == "option":
        return round(black_scholes(S, spec["strike"], years_to_expiry(spec), vol(und), spec["right"]) * OPT_MULT, 2)
    if k == "cert":
        if "fill" not in spec:
            return NOMINAL
        f = spec["fill"]
        L = spec["lev"] * (1 if spec["direction"] == "BULL" else -1)
        fill_day = date.fromisoformat(f["date"])
        today = datetime.now(C.MARKETS[C.market_of(und)]["tz"]).date()
        v, ref, n = NOMINAL, f["und"], 0
        for d, c in daily(und, fill_day):
            if d < fill_day or d >= today:
                continue
            if d == fill_day:
                v *= max(0.0, 1 + L * (c / ref - 1))
            else:
                v *= max(0.0, 1 + L * (c / ref - 1))
                n += 1
            ref = c
        v *= max(0.0, 1 + L * (S / ref - 1))
        v *= (1 - DAILY_FEE) ** n * (_fx(und, fx) / f["fx"])
        return round(max(v, 0.0), 4)
    if k == "mini":
        if "knocked" in spec:
            return spec["knocked"]
        par = spec.get("parity", 1)
        if "fill" not in spec:
            return round(S / spec["lev"] * _fx(und, fx) / par, 4)
        F = spec["fill"]["financing"]
        days = (date.today() - date.fromisoformat(spec["fill"]["date"])).days
        intrinsic = (S - F) if spec["direction"] == "LONG" else (F - S)
        return round(max(0.0, intrinsic) * _fx(und, fx) * (1 - DAILY_FEE) ** days / par, 4)
    raise ValueError(k)


def knockout_check(iid, spec, prices, fx):
    """Mini future: om kursen nått stoppnivån låses värdet till restvärdet. Returnerar restvärdet eller None."""
    if spec["kind"] != "mini" or "fill" not in spec or "knocked" in spec:
        return None
    S = prices.get(spec["underlying"])
    F = spec["fill"]["financing"]
    stop = spec["fill"]["stop"]
    hit = S is not None and ((spec["direction"] == "LONG" and S <= stop) or (spec["direction"] == "SHORT" and S >= stop))
    if not hit:
        return None
    residual = round(abs(stop - F) * _fx(spec["underlying"], fx) * 0.5 / spec.get("parity", 1), 4)   # emittenten löser in under stoppnivån
    reg = load()
    reg[iid]["knocked"] = residual
    save(reg)
    return residual


def on_fill(iid, prices, fx):
    """Sparar ankarvärden när ett certifikat eller en mini köps."""
    reg = load()
    spec = reg[iid]
    if spec["kind"] in ("cert", "mini") and "fill" not in spec:
        und = spec["underlying"]
        S = prices[und]
        fill = {"date": datetime.now(C.MARKETS[C.market_of(und)]["tz"]).date().isoformat(), "und": S, "fx": _fx(und, fx)}
        if spec["kind"] == "mini":
            long = spec["direction"] == "LONG"
            F = S * (1 - 1 / spec["lev"]) if long else S * (1 + 1 / spec["lev"])
            fill.update(financing=round(F, 4), stop=round(F * (1 + MINI_STOP_BUFFER) if long else F * (1 - MINI_STOP_BUFFER), 4))
        spec["fill"] = fill
        save(reg)


def slippage(spec):
    return OPT_SPREAD if spec["kind"] == "option" else CERT_SLIP


def tradable(spec, is_open):
    """Derivaten handlas i SEK under Stockholms tider. Med amerikansk underliggande måste även USA vara öppet."""
    und_mkt = C.market_of(spec["underlying"])
    return is_open("SE") and (und_mkt == "SE" or is_open(und_mkt))


def _kr(x):
    return f"{x:,.0f}".replace(",", " ")


def describe(iid, spec, side, qty, price, gross):
    """Exakt vad man hade lagt in på Avanza."""
    und = short(spec["underlying"])
    verb = "Köp" if side == "KÖP" else "Sälj"
    if spec["kind"] == "cert":
        return (f"{verb} {spec['direction']} {und.upper().replace(' ', '')} X{spec['lev']} AVA (valfri serie, "
                f"daglig {spec['lev']}x {'lång' if spec['direction'] == 'BULL' else 'kort'} på {und}) för ca {_kr(gross)} kr")
    if spec["kind"] == "mini":
        f = spec.get("fill", {})
        lvl = f" med finansieringsnivå nära {f['financing']:.2f} {und_currency(spec['underlying'])}" if f else ""
        par = f", paritet {spec['parity']}" if spec.get("parity", 1) > 1 else ""
        return (f"{verb} MINI {'L' if spec['direction'] == 'LONG' else 'S'} {und.upper().replace(' ', '')} AVA{lvl} "
                f"(hävstång ca {spec['lev']:g}{par}) för ca {_kr(gross)} kr")
    if spec["kind"] == "option":
        exp = date.fromisoformat(spec["expiry"])
        typ = "säljoption" if spec["right"] == "PUT" else "köpoption"
        return (f"{verb} {qty} kontrakt {iid} ({typ} {und}, lösen {spec['strike']:g}, förfall {exp.isoformat()}) "
                f"à ca {price / OPT_MULT:.2f} kr per aktie = {_kr(gross)} kr")
    return ""


def describe_stock(ticker, side, qty, price, currency):
    verb = "Köp" if side == "KÖP" else "Sälj"
    where = "på Stockholmsbörsen" if currency == "SEK" else "i USA (växlas automatiskt)"
    return f"{verb} {qty} st {short(ticker)} {where}, kurs ca {price:.2f} {currency}"

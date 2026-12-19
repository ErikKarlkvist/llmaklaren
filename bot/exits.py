"""Utgångar som ticken sköter mellan rundorna (data/exits.json), så att en vinst inte hänger på att en runda
råkar gå i rätt ögonblick:

  - Vinstskydd (alla aktier, certifikat och minis): när posten som mest varit uppe TRAIL_START från inköp flyttas
    stoppet upp så att minst TRAIL_KEEP av toppvinsten behålls. Före det gäller det vanliga stoppet.
  - Mål (`trade.py exit TICKER --mål 10`): sälj allt när posten nått +10 % från inköp.
  - Villkor (`--under 640` / `--över 700`): sälj allt när underliggande aktie (för en aktie: aktien själv) bryter
    nivån. Ordern läggs direkt och fylls nästa gång instrumentet går att handla, t.ex. 15:30 för ett certifikat
    på en amerikansk aktie som bröt nivån kvällen före.

  - Stopp (`--stopp 4`): sälj allt när posten är nere 4 % från inköp. Vinstskydd (`--vinstskydd på|av`).
    Boten sätter dem själv per post. Saknas de gäller botens grundregel (bot/bots.py): Tessa har stopp, Termy
    och Nettan inget automatiskt (Termys poster från före 2026-12-21 behåller sina).

Filen håller en rad per innehav: {"opened", "peak", "target", "under", "over", "stop", "trail"}. Toppen mäts vid varje tick."""
import json

from . import bots as B, config as C

FILE = C.BotPath("exits.json")
KEYS = ("target", "under", "over", "stop", "trail")


def load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(plans):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(plans, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def underlying(tk, spec):
    return spec["underlying"] if spec else tk


def touch(plans, tk, p, px=None):
    """Planen för ett innehav. En plan från en tidigare omgång i samma aktie nollställs, och toppen följer kursen."""
    plan = plans.get(tk)
    if plan is None or plan.get("opened") not in (None, p["opened"]):
        plan = plans[tk] = {}
    plan["opened"] = p["opened"]
    if px is not None:
        plan["peak"] = round(max(plan.get("peak") or 0, px, p["avg_local"]), 4)
    return plan


def prune(plans, keep):
    """Tar bort planer för sådant som varken ägs eller väntar på köp."""
    for tk in [t for t in plans if t not in keep]:
        del plans[tk]


def trail_level(plan, p):
    """Kursen där vinstskyddet säljer, eller None om posten inte varit tillräckligt högt upp. Inte optioner."""
    if p["kind"] == "option" or not plan or not plan.get("peak") or not trail_on(plan, p):
        return None
    top = plan["peak"] / p["avg_local"] - 1
    if top < (C.TRAIL_START if p["kind"] == "stock" else C.TRAIL_START_DERIV):
        return None
    return p["avg_local"] * (1 + top * C.TRAIL_KEEP)


def stop_level(plan, p):
    """Gällande stopp: det fasta från inköp, eller vinstskyddet när det ligger högre. Optioner har inget."""
    if p["kind"] == "option":
        return None
    pct = fixed_stop(p, plan)
    trail = trail_level(plan, p)
    if pct is None and trail is None:
        return None                                  # boten har ingen automatisk stopp (bot/bots.py)
    return max(p["avg_local"] * (1 - pct) if pct is not None else 0, trail or 0)


def fixed_stop(p, plan=None):
    """Det fasta stoppet i procent från inköp: det boten själv satt på posten (`trade.py exit --stopp`), annars
    botens grundregel, eller None (inget stopp, och optioner)."""
    if p["kind"] == "option":
        return None
    if plan and plan.get("stop") is not None:
        return plan["stop"]
    return B.rule("stop" if p["kind"] == "stock" else "stop_deriv", opened=p.get("opened"))


def trail_on(plan, p) -> bool:
    """Gäller vinstskyddet för posten? Botens eget val på posten går före grundregeln."""
    if plan and plan.get("trail") is not None:
        return bool(plan["trail"])
    return bool(B.rule("trail", opened=p.get("opened")))


def check(plan, p, px, can_sell, und, und_px, und_live):
    """Skäl att sälja nu, eller None. `can_sell`: instrumentet handlas och kursen är dagens. Villkoret på
    underliggande kräver bara att underliggande handlas: ordern får vänta på instrumentets öppning."""
    if und_live and und_px is not None:
        if plan.get("under") is not None and und_px <= plan["under"]:
            return f"Villkor: {short(und)} {und_px:.2f} under säljnivån {plan['under']:.2f}"
        if plan.get("over") is not None and und_px >= plan["over"]:
            return f"Villkor: {short(und)} {und_px:.2f} över säljnivån {plan['over']:.2f}"
    if not can_sell:
        return None
    gain = px / p["avg_local"] - 1
    if plan.get("target") is not None and gain >= plan["target"]:
        return f"Mål: {gain:+.1%} från inköp, målet var {plan['target']:+.0%}"
    lvl = trail_level(plan, p)
    if lvl is not None and px <= lvl:
        return (f"Vinstskydd: {px:.2f} under {lvl:.2f}, toppen var {plan['peak'] / p['avg_local'] - 1:+.1%} "
                f"och minst {C.TRAIL_KEEP:.0%} av den behålls")
    return None


def own_text(plan) -> str:
    """Det boten själv satt på en post som inte fyllts än: "mål +20 %, stopp −4 %, under 460"."""
    plan, parts = plan or {}, []
    if plan.get("target") is not None:
        parts.append(f"mål {plan['target']:+.0%}")
    if plan.get("stop") is not None:
        parts.append(f"stopp −{plan['stop']:.0%}")
    if plan.get("trail") is not None:
        parts.append(f"vinstskydd {'på' if plan['trail'] else 'av'}")
    for k, name in (("under", "under"), ("over", "över")):
        if plan.get(k) is not None:
            parts.append(f"{name} {plan[k]:g}")
    return ", ".join(parts)


def short(tk):
    return tk.removesuffix(".ST")


def describe(plan, p, und):
    """Kort text till q.py och status: stopp, mål och villkor för ett innehav."""
    parts = []
    stop = stop_level(plan, p)
    if stop is not None:
        parts.append(f"{'vinstskydd' if trail_level(plan, p) else 'stopp'} {stop:.2f}")
    elif p["kind"] != "option":
        parts.append("inget stopp")
    if plan and plan.get("target") is not None:
        parts.append(f"mål {plan['target']:+.0%}")
    if plan and plan.get("under") is not None:
        parts.append(f"säljs om {short(und)} under {plan['under']:g}")
    if plan and plan.get("over") is not None:
        parts.append(f"säljs om {short(und)} över {plan['over']:g}")
    return " · ".join(parts)

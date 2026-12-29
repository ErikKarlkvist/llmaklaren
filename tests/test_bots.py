"""Flera botar: gemensam marknadsdata, egen bokföring och egna filer per bot. Framför allt: Termy (main) ska ligga
kvar exakt där han låg, och ingen annan bot får läsa eller skriva hans portfölj."""
import json
import os
import subprocess
import sys

import pytest

import q
import report
import tick
import trade
from bot import bots as B, config as C, exits as EX, league, ledger as L, rulebots as RB


def test_termy_ligger_kvar_i_data_och_de_andra_i_egna_mappar(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    with B.use("fri"):
        L.add_order("ABB.ST", "KÖP", 3, "[övrigt] fri")
        trade.note("Nettan första rad")
    trade.note("Termys rad")
    tick.main(force=True)
    assert (C.DATA / "orders.csv").exists() and (C.DATA / "trades.csv").exists()
    assert (C.DATA / "bots" / "fri" / "trades.csv").exists()
    _, pos = L.state()
    assert set(pos) == {"BOL.ST"}                                  # Termy äger bara sitt
    with B.use("fri"):
        _, fpos = L.state()
        assert set(fpos) == {"ABB.ST"}
    assert "Nettan" not in (C.DATA / "journal.md").read_text(encoding="utf-8")
    assert "Termys" not in (C.DATA / "bots" / "fri" / "journal.md").read_text(encoding="utf-8")
    assert len(L.equity_rows()) == 1                               # en värdering per tick och bot
    for b in ("fri", "tes", "momentum", "index"):
        with B.use(b):
            assert len(L.equity_rows()) == 1


def test_use_aterstaller_boten_aven_vid_fel():
    assert B.current() == "main"
    with pytest.raises(RuntimeError):
        with B.use("tes"):
            assert C.bot_dir() == C.DATA / "bots" / "tes"
            raise RuntimeError
    assert B.current() == "main" and C.bot_dir() == C.DATA


def test_okand_bot_avvisas():
    with pytest.raises(SystemExit):
        B.take_flag(["--bot", "nisse"])


def test_botarna_far_sin_egen_startstrategi():
    with B.use("tes"):
        assert "Tessa" in C.STRATEGY.read_text(encoding="utf-8")
        assert C.FEATURES.exists()
    main = C.DATA / "STRATEGY.md"
    assert C.STRATEGY.now() == main and (not main.exists() or "Tessa" not in main.read_text(encoding="utf-8"))


def test_varken_fritz_eller_termy_har_automatisk_stopp_men_ett_eget_galler(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    with B.use("fri"):
        L.add_order("BOL.ST", "KÖP", 5, "[övrigt] test")
    tick.main(force=True)
    offline["BOL.ST"] = 480.0 * 0.85                                # −15 %
    tick.main(force=True)
    assert not any(o["side"] == "SÄLJ" for o in L.orders())          # inget automatiskt sedan 2026-12-21
    trade.exit_plan(["BOL", "--stopp", "10"])                       # Termy sätter ett eget: bara hans post säljs
    tick.main(force=True)
    assert any(o["reason"].startswith("Stopp") for o in L.orders())
    with B.use("fri"):
        assert not any(o["side"] == "SÄLJ" for o in L.orders())
        _, pos = L.state()
        assert EX.stop_level({}, pos["BOL.ST"]) is None


def test_tessa_har_inget_stopp_som_vi_satt_at_henne(offline):
    """Stoppet på 10 % var vår regel. Nu sätter hon det själv per post om hon vill (2026-12-21, med Erik)."""
    offline["BOL.ST"] = 480.0
    with B.use("tes"):
        L.add_order("BOL.ST", "KÖP", 5, "[övrigt] test")
    tick.main(force=True)
    offline["BOL.ST"] = 480.0 * 0.85
    tick.main(force=True)
    with B.use("tes"):
        assert not any(o["side"] == "SÄLJ" for o in L.orders())
        trade.exit_plan(["BOL", "--stopp", "10"])                   # hennes eget val gäller
    tick.main(force=True)
    with B.use("tes"):
        assert any(o["reason"].startswith("Stopp") for o in L.orders())


def test_tessas_gamla_poster_behaller_stoppet_de_oppnades_med():
    assert B.rule("stop", "tes", opened="2026-12-18 17:50") == 0.10
    assert B.rule("stop", "tes", opened="2026-12-21 17:50") is None


def test_indexboten_koper_bada_fonderna_en_gang(offline):
    offline["XACT-OMXS30.ST"] = 480.0
    offline["SPYM"] = 80.0
    tick.main(force=True)                                           # lägger orderna
    tick.main(force=True)                                           # fyller dem
    tick.main(force=True)                                           # köper inte igen
    with B.use("index"):
        _, pos = L.state()
        assert set(pos) == set(RB.INDEX_FUNDS)
        assert len([o for o in L.orders() if o["side"] == "KÖP"]) == 2
        cash, _ = L.state()
        assert 0 < cash < 500                                       # nästan allt investerat, inget över
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert latest["extra"]["SPYM"] == pytest.approx(80.0)          # kurs till bokföringen …
    assert "SPYM" not in {s["ticker"] for s in latest["signals"]}   # … men inga signaler eller triggers åt Termy


def closes(end, n=300, start=100.0):
    return [start + (end - start) * i / (n - 1) for i in range(n)]


def test_momo_valjer_de_starkaste_och_respekterar_trendfiltret(offline):
    cl = {t: closes(100) for t in C.WATCHLIST}                      # platt: aldrig med (ingen positiv avkastning)
    cl.update({"^OMX": closes(120), "^GSPC": closes(80)})           # USA under sitt 200-dagarssnitt: inga USA-köp
    for i, t in enumerate(["BOL.ST", "ABB.ST", "SAND.ST", "SKF-B.ST", "TELIA.ST", "SAAB-B.ST", "VOLV-B.ST"]):
        cl[t] = closes(110 + 10 * i)
    cl["HM-B.ST"] = closes(70)                                      # fallande: aldrig med
    cl["NVDA"] = closes(400)                                        # starkast, men USA är avstängt
    offline["_closes"] = cl
    tick.main(force=True)
    with B.use("momentum"):
        st = RB.load()
        picked = [r["ticker"] for r in st["targets"]]
        assert picked == ["VOLV-B.ST", "SAAB-B.ST", "TELIA.ST", "SKF-B.ST", "SAND.ST"]
        assert st["trend"] == {"SE": True, "US": False}
        buys = [o["ticker"] for o in L.orders() if o["side"] == "KÖP"]
        assert sorted(buys) == sorted(picked)
        assert "Ombalansering" in (C.bot_dir() / "journal.md").read_text(encoding="utf-8")
    tick.main(force=True)
    with B.use("momentum"):
        _, pos = L.state()
        assert set(pos) == set(picked)
        # en sålt aktie köps inte tillbaka samma månad
        L.add_order("SAND.ST", "SÄLJ", pos["SAND.ST"]["qty"], "test")
    tick.main(force=True)
    tick.main(force=True)
    with B.use("momentum"):
        _, pos = L.state()
        assert "SAND.ST" not in pos


def test_en_trasig_bot_stoppar_aldrig_termys_tick(offline, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("trasig")
    monkeypatch.setattr(RB, "run", boom)
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    _, pos = L.state()
    assert pos["BOL.ST"]["qty"] == 5
    assert "bokföringen misslyckades" in (C.DATA / "tick.log").read_text(encoding="utf-8")


def test_samma_instrument_id_i_tva_botar_blandas_inte_ihop(offline, latest):
    offline["NVDA"] = 150.0
    latest({"NVDA": 150.0})
    trade.cert("bull", "NVDA", 2, 1000, "[övrigt] termy")
    with B.use("fri"):
        trade.cert("bear", "NVDA", 3, 500, "[övrigt] fri")
    from bot import instruments as I
    main_ids = set(I.load())
    with B.use("fri"):
        fri_ids = set(I.load())
        assert all(I.load()[i]["direction"] == "BEAR" for i in fri_ids)
    assert main_ids and fri_ids and all(I.load()[i]["direction"] == "BULL" for i in main_ids)


def test_varje_llm_bot_far_bevaka_egna_aktier(offline, monkeypatch, capsys):
    """Listan var bara Termys: de andra fick inga signaler, nyheter eller triggers för det de själva ville följa."""
    from bot import watchlist as W
    monkeypatch.setattr(W, "check", lambda t: {"market": C.market_of(t), "turnover": 100e6, "last": 10.0})
    with B.use("mon"):
        trade.watch(["add", "SNDK", "sandisk", "vill följa caset"])
        assert "BEVAKNING + SNDK" in (C.bot_dir() / "journal.md").read_text(encoding="utf-8")
    assert "SNDK" in W.current() and W.load()["added"]["SNDK"]["by"] == "mon"
    with pytest.raises(SystemExit) as e:                            # Termy tar inte bort en annans tillägg
        trade.watch(["drop", "SNDK", "test"])
    assert "annan förvaltare" in str(e.value)
    capsys.readouterr()
    trade.watch([])
    out = capsys.readouterr().out
    assert "+ SNDK sedan" in out and "vill följa caset" not in out   # och ser inte hennes skäl
    with B.use("mon"):
        trade.watch(["drop", "SNDK", "caset föll"])
    assert "SNDK" not in W.current()


def test_ingen_slutar_bevaka_det_en_annan_bot_ager(offline, monkeypatch):
    offline["BOL.ST"] = 480.0
    with B.use("fri"):
        L.add_order("BOL.ST", "KÖP", 2, "[övrigt] test")
    tick.main(force=True)
    with pytest.raises(SystemExit) as e:
        trade.watch(["drop", "BOL", "test"])
    assert "kan inte tas bort nu" in str(e.value)


def test_kvoten_for_andringar_ar_per_bot(monkeypatch):
    from bot import watchlist as W
    monkeypatch.setattr(W, "check", lambda t: {"market": C.market_of(t), "turnover": 100e6, "last": 10.0})
    for i in range(C.WATCH_MAX_CHANGES_PER_DAY):
        W.add(f"AA{i}X", ["test"], "test", by="fri")
    with pytest.raises(ValueError):
        W.add("ZZZX", ["test"], "test", by="fri")
    W.add("ZZZX", ["test"], "test", by="mon")                       # en annan bots kvot är orörd


def test_regelbotar_handlar_inte_via_trade_py():
    env = {**os.environ, "STOCKBOT_PORTFOLIO": ""}
    r = subprocess.run([sys.executable, str(C.ROOT / "trade.py"), "--bot", "momentum", "buy", "BOL.ST", "1", "[övrigt] x"],
                       capture_output=True, text=True, env=env, cwd=C.ROOT)
    assert r.returncode != 0 and "regelbot" in r.stderr


def test_andra_botar_ser_inte_termys_innehav_i_triggers():
    trig = [{"ticker": "BOL.ST", "why": "rapport 2026-12-12 och vi har en position i den", "strong": True, "held": True},
            {"ticker": "ABB.ST", "why": "insynsköp 600 000 SEK", "strong": True}]
    assert q.own_triggers(trig) == trig
    with B.use("tes"):
        t = q.own_triggers(trig)
        assert t[0]["why"] == "rapport 2026-12-12" and not t[0]["strong"]
        assert t[1]["strong"]


def test_nasta_koll_foljer_botens_eget_schema(offline, monkeypatch):
    """Varje bots runda publicerar panelen själv, så nästa koll är botens egen nästa runda och inte Termys."""
    from datetime import datetime as real

    class Clock(real):
        @classmethod
        def now(cls, tz=None):
            return real(2026, 11, 30, 10, 2, tzinfo=C.TZ)
    monkeypatch.setattr(trade, "datetime", Clock)
    nc = lambda: json.loads((C.bot_dir() / "bot.json").read_text(encoding="utf-8"))["next_check"][:16]
    lines = ["Värde 10 000 kr.", "Plan: ingen affär.", "Väntar på läget."]
    trade.bot(lines)
    assert nc() == "2026-11-30T12:45"
    with B.use("fri"):
        trade.bot(lines)
        assert nc() == "2026-11-30T13:00"
    with B.use("tes"):
        trade.bot(lines)
        assert nc() == "2026-11-30T17:45"


def test_botligan_i_data_json(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    with B.use("fri"):
        trade.bot(["Värde 10 000 kr.", "Plan: ingen affär.", "Väntar på läget."])
    report.main()
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert [b["id"] for b in d["bots"]] == [b for b in B.ORDER if not B.private(b)]     # den publika panelen: utan riktigt konto och utan Skuggan
    by = {b["id"]: b for b in d["bots"]}
    assert by["main"]["positions"][0]["ticker"] == "BOL.ST" and by["main"]["trades"] == 1
    assert by["fri"]["equity"] == pytest.approx(C.START_CASH) and by["fri"]["lines"][1] == "Plan: ingen affär."
    assert d["positions"][0]["ticker"] == "BOL.ST"                 # resten av panelen är Termys


def test_report_som_kors_med_en_annan_bot_visar_anda_termy(offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    env = {**os.environ, "STOCKBOT_PORTFOLIO": "fri"}
    r = subprocess.run([sys.executable, str(C.ROOT / "report.py")], capture_output=True, text=True, env=env, cwd=C.ROOT)
    assert r.returncode == 0, r.stderr
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert d["positions"] and d["positions"][0]["ticker"] == "BOL.ST"


def test_standings_tal_med_en_bot_som_inte_borjat():
    rows = league.standings({})
    assert len(rows) == len(B.BOTS) and all(r["equity"] == B.start_cash(r["id"]) for r in rows)
    assert B.start_cash("momo") == B.start_cash("skugga") == 20_000 and B.start_cash("main") == C.START_CASH


def full_closes(**over):
    cl = {t: closes(100) for t in C.WATCHLIST}
    cl.update({"^OMX": closes(120), "^GSPC": closes(120), "BOL.ST": closes(150), "ABB.ST": closes(140)})
    cl.update(over)
    return cl


def test_momo_sparar_inga_mal_nar_ett_index_saknas_i_svaret(offline):
    cl = full_closes()
    del cl["^OMX"]                                                  # Yahoo gav inte OMXS30 den här gången
    offline["_closes"] = cl
    tick.main(force=True)
    with B.use("momentum"):
        assert RB.load() == {} and not L.orders()                   # inga mål, inga säljorder
    assert "väntar med ombalanseringen" in (C.DATA / "tick.log").read_text(encoding="utf-8")
    offline["_closes"] = full_closes()                              # nästa tick är svaret helt
    tick.main(force=True)
    with B.use("momentum"):
        assert [r["ticker"] for r in RB.load()["targets"]] == ["BOL.ST", "ABB.ST"]


def test_momo_sparar_inga_mal_nar_for_manga_aktier_saknar_historik(offline):
    cl = {t: c for t, c in full_closes().items() if t.startswith("^") or t in ("BOL.ST", "ABB.ST")}
    offline["_closes"] = cl
    tick.main(force=True)
    with B.use("momentum"):
        assert RB.load() == {}


def test_momo_koper_inte_tillbaka_en_stoppad_aktie_fran_forra_manaden(offline):
    offline["_closes"] = full_closes()
    offline["BOL.ST"] = offline["ABB.ST"] = 100.0
    tick.main(force=True)
    tick.main(force=True)
    with B.use("momentum"):
        _, pos = L.state()
        assert set(pos) == {"BOL.ST", "ABB.ST"}
        st = RB.load()
        st["month"] = "1999-01"                                     # som om innehaven köptes förra månaden
        RB.save(st)
    tick.main(force=True)                                           # ny månad: samma topp, innehaven räknas som köpta
    with B.use("momentum"):
        assert set(RB.load()["bought"]) == {"BOL.ST", "ABB.ST"}
    offline["BOL.ST"] = 80.0                                        # −20 %: stoppet på 15 % slår till
    tick.main(force=True)
    tick.main(force=True)
    offline["BOL.ST"] = 100.0
    tick.main(force=True)
    tick.main(force=True)
    with B.use("momentum"):
        _, pos = L.state()
        assert "BOL.ST" not in pos
        assert [o["side"] for o in L.orders() if o["ticker"] == "BOL.ST"] == ["KÖP", "SÄLJ"]


def test_ticken_bokfor_termy_aven_med_en_annan_bot_i_miljon(offline, monkeypatch):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    monkeypatch.setenv("STOCKBOT_PORTFOLIO", "fri")
    tick.main(force=True)
    assert os.environ["STOCKBOT_PORTFOLIO"] == "fri"                # återställd efteråt
    with B.use("main"):
        _, pos = L.state()
        assert pos["BOL.ST"]["qty"] == 5
    with B.use("fri"):
        assert len(L.equity_rows()) == 1                            # Nettan bokförd en gång, inte två


def test_rundmarkoren_stoppar_glomt_bot(monkeypatch):
    monkeypatch.setenv("STOCKBOT_PORTFOLIO", "main")               # take_flag ändrar miljön: återställs efter testet
    B.start_round("fri")
    with pytest.raises(SystemExit) as e:
        B.take_flag(["buy", "BOL.ST", "1", "x"])                   # glömt --bot: hade skrivit i Termys portfölj
    assert "--bot fri" in str(e.value)
    with pytest.raises(SystemExit):
        B.take_flag(["--bot", "tes", "note", "x"])
    assert B.take_flag(["--bot", "fri", "note", "x"]) == ["note", "x"]
    monkeypatch.setenv("STOCKBOT_PORTFOLIO", "main")
    old = B.ROUND.stat().st_mtime - (B.ROUND_HOURS * 3600 + 60)
    os.utime(B.ROUND, (old, old))                                   # en gammal markör gäller inte
    assert B.take_flag(["status"]) == ["status"]


def test_rundmarkoren_i_trade_py():
    env = {**os.environ, "STOCKBOT_PORTFOLIO": ""}
    run = lambda *a: subprocess.run([sys.executable, str(C.ROOT / "trade.py"), *a], capture_output=True, text=True, env=env, cwd=C.ROOT)
    assert run("--bot", "tes", "round").returncode == 0
    r = run("note", "glömde flaggan")
    assert r.returncode != 0 and "Tessas runda" in r.stderr
    assert not (C.DATA / "journal.md").exists()                     # Termys dagbok orörd
    assert run("--bot", "tes", "note", "rätt").returncode == 0
    assert "rätt" in (C.DATA / "bots" / "tes" / "journal.md").read_text(encoding="utf-8")


def test_andra_botar_kan_handla_utanfor_bevakningslistan(offline):
    assert "FOO.ST" not in C.WATCHLIST
    offline["FOO.ST"] = 50.0
    tick.main(force=True)
    with B.use("fri"):
        trade._OUTSIDE.clear()
        trade.buy("FOO.ST", 10, "[övrigt] utanför listan")
    tick.main(force=True)                                           # ticken hämtar kursen och fyller
    with B.use("fri"):
        _, pos = L.state()
        assert pos["FOO.ST"]["qty"] == 10
    latest = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert "FOO.ST" not in {s["ticker"] for s in latest["signals"]}   # inga signaler eller triggers utan bevakning
    _, tpos = L.state()
    assert "FOO.ST" not in tpos


def test_termy_far_ocksa_handla_utanfor_listan(offline):
    """Termy fick bara handla det som stod på listan. Den spärren var vår och är borta (2026-12-21, med Erik)."""
    offline["FOO.ST"] = 50.0
    tick.main(force=True)
    trade._OUTSIDE.clear()
    trade.buy("FOO.ST", 10, "[övrigt] utanför listan")
    tick.main(force=True)                                           # ticken hämtar kursen åt honom också, och fyller
    _, pos = L.state()
    assert pos["FOO.ST"]["qty"] == 10
    tick.main(force=True)
    report.main()
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert [p["ticker"] for p in d["positions"]] == ["FOO.ST"] and d["equity"] > 9900    # och värderas i panelen


def test_andra_botar_far_ett_tydligt_nej_pa_en_okand_borsbeteckning(offline):
    tick.main(force=True)
    with B.use("tes"):
        with pytest.raises(SystemExit) as e:
            trade.buy("VOD.L", 1, "[övrigt] London")
        assert ".ST" in str(e.value)


def test_sql_fel_ger_en_rad_och_inte_en_traceback(offline):
    tick.main(force=True)
    with pytest.raises(SystemExit) as e:
        q.sql("SELECT finns_inte FROM signals")
    assert str(e.value).startswith("SQL-fel")


def test_indexfonderna_gar_att_kopa_utanfor_listan(offline):
    """XACT-OMXS30.ST har elva tecken före .ST, och spärrades av ett för snävt mönster (Nettans önskelista, V51)."""
    offline["XACT-OMXS30.ST"] = 490.0
    offline["SPYM"] = 85.0
    tick.main(force=True)
    with B.use("fri"):
        trade._OUTSIDE.clear()
        trade.buy("XACT-OMXS30.ST", 2, "[övrigt] parkerar kassa i index")
        trade.buy("spym", 2, "[övrigt] parkerar kassa i index")
        assert {o["ticker"] for o in L.orders()} == {"XACT-OMXS30.ST", "SPYM"}


def test_varje_llm_bot_har_sin_egen_veckoreflektion(offline):
    """Nettan och Tessa skriver sin reflektion i sin egen mapp, och panelen visar den i deras vy (inte Termys)."""
    from datetime import datetime
    from bot import hours
    tick.main(force=True)
    (C.DATA / "REFLECTION.md").write_text("# Veckoreflektioner\n\n## Vecka 2026-V51\nTermys vecka.", encoding="utf-8")
    d = C.DATA / "bots" / "fri"
    d.mkdir(parents=True, exist_ok=True)
    (d / "REFLECTION.md").write_text("# Veckoreflektioner\n\n## Vecka 2026-V51\nNettans vecka.", encoding="utf-8")
    report.main()
    data = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert "Termys vecka" in data["reflection_md"] and "Nettans vecka" in data["views"]["fri"]["reflection_md"]
    assert "Termys vecka" not in data["views"]["fri"]["reflection_md"] and not data["views"]["tes"]["reflection_md"]


def test_veckans_sista_runda_kanns_igen_for_nettan_och_tessa():
    """Kommandot i prompterna: fredag kväll är nästa runda mer än 36 timmar bort, en tisdag är den inte."""
    from datetime import datetime
    from bot import hours
    fre, tis = datetime(2026, 12, 18, 21, 5, tzinfo=C.TZ), datetime(2026, 12, 15, 17, 50, tzinfo=C.TZ)
    for bot in ("fri", "tes"):
        assert (hours.next_round(fre, rounds=B.rounds(bot)) - fre).total_seconds() / 3600 > 36
        assert (hours.next_round(tis, rounds=B.rounds(bot)) - tis).total_seconds() / 3600 < 36
    for f in ("docs/molnrunda-fri.md", "docs/molnrunda-tes.md"):
        text = (C.ROOT / f).read_text(encoding="utf-8")
        assert "Veckoreflektion" in text and "REFLECTION.md" in text


# --- ingen bot hänger på Termy ----------------------------------------------------------------------

def test_ett_fel_i_termys_bokforing_stoppar_inte_de_andra(offline, monkeypatch):
    """Termys bokföring gick först och utan skydd: ett fel där gav ingen bot kurser eller fyllda order."""
    offline["BOL.ST"] = 480.0
    with B.use("fri"):
        L.add_order("BOL.ST", "KÖP", 2, "[övrigt] test")
    real = tick.book

    def book(*a, **k):
        if B.current() == "main":
            raise RuntimeError("trasig")
        return real(*a, **k)
    monkeypatch.setattr(tick, "book", book)
    tick.main(force=True)
    with B.use("fri"):
        _, pos = L.state()
        assert pos["BOL.ST"]["qty"] == 2
    log = (C.DATA / "tick.log").read_text(encoding="utf-8")
    assert "[Termy] bokföringen misslyckades" in log and " ok, öppna" in log
    assert json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["signals"]


def test_ett_fel_i_termys_vy_stoppar_inte_panelen(offline, monkeypatch, capsys):
    """Termys del byggdes först och utan skydd: ett fel där gav ingen data.json för någon."""
    import report
    tick.main(force=True)
    report.main()
    before = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    with B.use("fri"):
        L.add_order("BOL.ST", "KÖP", 2, "[övrigt] test")
    real = report.own

    def own(latest):
        if B.current() == "main":
            raise RuntimeError("trasig")
        return real(latest)
    monkeypatch.setattr(report, "own", own)
    report.main()
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert d["stale"] and d["view"] == "main" and d["equity"] == before["equity"]
    assert [o["ticker"] for o in d["views"]["fri"]["pending"]] == ["BOL.ST"]      # de andra är färska
    assert "[Termy] vyn misslyckades" in capsys.readouterr().out


def test_innehavstriggers_galler_den_bot_som_ager_aktien(offline, monkeypatch):
    """Rapport, förhandel, SEC och nyheter i innehav räknades bara på Termys innehav."""
    from bot import data as D, extras as X, held as H, hours
    offline["NVDA"] = 100.0
    tick.main(force=True)
    with B.use("fri"):
        L.add_order("NVDA", "KÖP", 1, "[övrigt] test")
    tick.main(force=True)
    monkeypatch.setattr(hours, "premarket", lambda t=None: True)
    monkeypatch.setattr(D, "fetch_premarket", lambda tickers, now=None: {"NVDA": {"price": 92.0, "chg": -0.08, "ts": "2026-12-09 11:45"}})
    monkeypatch.setattr(X, "upcoming_earnings", lambda n=4: [{"ticker": "NVDA", "date": "2026-12-23", "days": 1}])
    tick.main(force=True)
    trig = [t for t in json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))["triggers"] if t["ticker"] == "NVDA"]
    assert all(t["held_by"] == ["fri"] for t in trig if t.get("held"))
    fri = {t["why"].split()[0]: t for t in H.view(trig, "fri")}
    assert fri["förhandel"]["strong"] and fri["förhandel"]["why"].endswith("och vi har en position")
    assert fri["rapport"]["strong"] and "vi har en position" in fri["rapport"]["why"]
    for other in ("main", "tes"):                                   # de som inte äger: neutralt, och aldrig vem som äger
        seen = H.view(trig, other)
        assert not any(t["why"].startswith("förhandel") for t in seen)
        [rep] = [t for t in seen if t["why"].startswith("rapport")]
        assert rep["why"] == "rapport 2026-12-23" and not rep["strong"]
        assert not any(k in t for t in seen for k in ("held", "held_by", "only_held"))


def test_panelen_visar_aldrig_vem_som_ager_vad(offline, monkeypatch):
    """Triggers för en annan bots innehav (också Montys) får inte synas i Termys del eller i någon annans vy."""
    import report
    from bot import data as D, hours
    offline["NVDA"] = 100.0
    tick.main(force=True)
    with B.use("fri"):
        L.add_order("NVDA", "KÖP", 1, "[övrigt] test")
    tick.main(force=True)
    monkeypatch.setattr(hours, "premarket", lambda t=None: True)
    monkeypatch.setattr(D, "fetch_premarket", lambda tickers, now=None: {"NVDA": {"price": 92.0, "chg": -0.08, "ts": "2026-12-09 11:45"}})
    tick.main(force=True)
    report.main()
    raw = (C.DASHBOARD / "data.json").read_text(encoding="utf-8")
    d = json.loads(raw)
    assert "held_by" not in raw and "only_held" not in raw
    assert not any(t["why"].startswith("förhandel") for t in d["triggers"] + d["views"]["tes"]["triggers"])
    assert any(t["why"].startswith("förhandel") and t["strong"] for t in d["views"]["fri"]["triggers"])

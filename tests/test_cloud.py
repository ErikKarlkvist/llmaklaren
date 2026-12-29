"""Molnläget (bot/cloud.py): samma kod mot Postgres i stället för data/.

Översättningen av SQL testas alltid. Resten kräver en Postgres och hoppas annars över:
    docker run -d --rm --name stockbot-testpg -p 54329:5432 -e POSTGRES_PASSWORD=test postgres:16
    STOCKBOT_TEST_DB_URL=postgresql://postgres:test@localhost:54329/postgres .venv/bin/python -m pytest tests/test_cloud.py
GitHub Actions startar en egen Postgres och kör dem vid varje push."""
import json
import os
import sqlite3

import pytest

import q
import report
import tick
import trade
from bot import cloud, config as C, ledger as L, lock, store
from conftest import allow_local_network

TEST_DB = os.environ.get("STOCKBOT_TEST_DB_URL")
needs_db = pytest.mark.skipif(not TEST_DB, reason="sätt STOCKBOT_TEST_DB_URL för att köra mot Postgres")


def test_oversatter_platshallare_men_inte_text_i_citat():
    assert cloud.translate("SELECT a FROM t WHERE x=? AND s != '?' AND y LIKE '%a%'") == \
        "SELECT a FROM t WHERE x=%s AND s != '?' AND y LIKE '%%a%%'"


def test_oversatter_insert_or_ignore_och_replace():
    assert cloud.translate("INSERT OR IGNORE INTO news VALUES (?,?)") == "INSERT INTO news VALUES (%s,%s) ON CONFLICT DO NOTHING"
    assert cloud.translate("INSERT OR REPLACE INTO macro VALUES (?,?,?,?)") == \
        "INSERT INTO macro VALUES (%s,%s,%s,%s) ON CONFLICT (symbol, ts) DO UPDATE SET last=EXCLUDED.last, chg=EXCLUDED.chg"


def test_utan_variabeln_ar_molnet_avstangt():
    assert not cloud.enabled()


def test_anslutningen_kan_ligga_i_en_fil_utanfor_repot(tmp_path, monkeypatch):
    f = tmp_path / "db_url"
    f.write_text("postgresql://exempel\n", encoding="utf-8")
    monkeypatch.setenv("STOCKBOT_DB_FILE", str(f))
    assert cloud.url() == "postgresql://exempel"
    monkeypatch.setenv("STOCKBOT_DB_URL", "postgresql://variabel")
    assert cloud.url() == "postgresql://variabel"


def test_losenord_med_specialtecken_delar_inte_adressen(monkeypatch):
    monkeypatch.setenv("STOCKBOT_DB_URL", "postgresql://postgres.abc:hem@l/ig#t@aws-1.pooler.supabase.com:5432/postgres")
    assert cloud.url() == "postgresql://postgres.abc:hem%40l%2Fig%23t@aws-1.pooler.supabase.com:5432/postgres"
    monkeypatch.setenv("STOCKBOT_DB_URL", cloud.url())                     # redan kodad: ändras inte en gång till
    assert cloud.url().count("%40") == 1 and "%25" not in cloud.url()


def _enable(monkeypatch, mode):
    """Slår på molnläget: "pg" = direkt mot Postgres, "http" = genom funktionen stockbot_sql som över HTTPS."""
    import psycopg
    if mode == "pg":
        monkeypatch.setenv("STOCKBOT_DB_URL", TEST_DB)
        return

    def rpc(sql, readonly=False):          # det Supabases REST-gränssnitt gör: anropar funktionen i en egen transaktion
        with psycopg.connect(TEST_DB) as c:
            return c.execute("SELECT stockbot_sql(%s, %s)", (sql, readonly)).fetchone()[0]
    monkeypatch.setenv("STOCKBOT_API_URL", "https://test.invalid")
    monkeypatch.setattr(cloud, "_rpc", rpc)


def _disable(monkeypatch):
    monkeypatch.delenv("STOCKBOT_DB_URL", raising=False)
    monkeypatch.delenv("STOCKBOT_API_URL", raising=False)


@pytest.fixture(params=["pg", "http"])
def pg(request, monkeypatch):
    import psycopg
    allow_local_network(monkeypatch)
    monkeypatch.setattr(cloud, "_data", C.DATA)
    monkeypatch.setattr(cloud, "_synced", {})
    monkeypatch.setattr(cloud, "_times", {})
    monkeypatch.setenv("STOCKBOT_DB_URL", TEST_DB)
    with psycopg.connect(TEST_DB, autocommit=True) as c:      # ett fallerat test kan lämna en anslutning mitt i en
        c.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "   # transaktion: den får inte låsa nästa test
                  "WHERE datname = current_database() AND pid <> pg_backend_pid()")
    cloud.init()
    with psycopg.connect(TEST_DB) as c:
        c.execute("TRUNCATE signals, events, news, insider, macro, optflow, orders, trades, equity, docs, locks RESTART IDENTITY")
    _disable(monkeypatch)
    _enable(monkeypatch, request.param)
    yield request.param


@needs_db
def test_hela_kedjan_i_molnet(pg, offline):
    """Order, tick och rapport utan en enda bokföringsfil på disk."""
    offline["BOL.ST"] = 480.0
    o = L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    cash, pos = L.state()
    assert pos["BOL.ST"]["qty"] == 5 and cash < C.START_CASH
    assert [x["status"] for x in L.orders() if x["id"] == o["id"]] == ["fylld"]
    assert len(L.equity_rows()) == 1
    assert not list(C.DATA.glob("*.csv")) and not (C.DATA / "yolobot.db").exists()
    with store.connect() as con:
        assert con.execute("SELECT count(*) FROM signals WHERE ticker=?", ("BOL.ST",)).fetchone()[0] == 1
        doc = con.execute("SELECT body FROM docs WHERE name=?", ("latest.json",)).fetchone()
    assert json.loads(doc["body"])["fx"]["USD"] == pytest.approx(10.0)       # ticken skickade filen innan låset släpptes
    report.main()
    d = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert d["positions"][0]["ticker"] == "BOL.ST"
    cloud.push()
    assert store.connect().execute("SELECT count(*) FROM docs WHERE name='panel.json'").fetchone()[0] == 1


@needs_db
def test_stopp_och_makulering_skriver_om_ordrar(pg, offline):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    trade.exit_plan(["BOL", "--stopp", "4"])                     # stoppet är botens eget val sedan 2026-12-21
    offline["BOL.ST"] = 480.0 * (1 - C.STOP_LOSS_PCT) - 1
    tick.main(force=True)
    sells = [o for o in L.orders() if o["side"] == "SÄLJ"]
    assert sells and sells[0]["reason"].startswith("Stopp")
    assert len(L.orders()) == 2                                  # uppdaterade på sitt id, inga dubbletter


@needs_db
def test_handelser_loggas_en_gang(pg):
    ev = {"ts": "2026-12-02 10:00", "date": "2026-12-02", "ticker": "NVDA", "type": "volym", "strong": 1, "price": 150.0, "why": "3x volym"}
    assert store.put_events([ev]) == 1
    assert store.put_events([ev]) == 0
    store.put_signals("2026-12-02 10:00", [{"ticker": "NVDA", "market": "US", "last": 150.0, "chg": 0.01, "rel": 0.0,
                                            "vs_vwap": 0.0, "vol_ratio": 3.0, "trend5": 0.0}] * 2)      # samma nyckel två gånger
    r = store.connect().execute("SELECT ts, ticker, strong FROM events").fetchone()
    assert (r["ticker"], r[0], dict(r)["strong"]) == ("NVDA", "2026-12-02 10:00", 1)


@needs_db
def test_q_laser_ur_molnet_och_sql_ar_skrivskyddad(pg, capsys):
    store.put_news("2026-12-02 10:00", [{"link": "https://example.com/a", "source": "MFN", "ticker": "BOL.ST", "title": "Rapport", "text": "x"}])
    q.sql("SELECT ticker, title FROM news")
    assert "BOL.ST | Rapport" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="SQL-fel"):             # q.sql ger en rad i stället för en traceback
        q.sql("DELETE FROM news")
    assert store.connect().execute("SELECT count(*) FROM news").fetchone()[0] == 1


@needs_db
def test_filerna_foljer_med_fram_och_tillbaka(pg):
    f, j = C.DATA / "bot.json", C.DATA / "journal" / "2026-11.md"
    f.write_text('{"lines": ["hej"]}', encoding="utf-8")
    j.parent.mkdir()
    j.write_text("**2026-11-30 10:00** start", encoding="utf-8")
    os.utime(f, (1_800_000_000, 1_800_000_000))
    assert cloud.push() == 2 and cloud.push() == 0
    f.unlink(), j.unlink()
    cloud._synced.clear()                                           # som en ny körning på en tom maskin
    assert cloud.pull() == 2
    assert json.loads(f.read_text(encoding="utf-8")) == {"lines": ["hej"]} and j.exists()
    assert f.stat().st_mtime == pytest.approx(1_800_000_000)        # cacharna räknar ålder på ändringstiden
    assert cloud.pull() == 0


@needs_db
def test_omhamtad_cache_med_samma_innehall_far_ny_tid_i_molnet(pg):
    """Annars ser cachen gammal ut i nästa tick, och ett omförsök efter ett fel (health.retry_soon) glöms bort."""
    f = C.DATA / "analyst.json"
    f.write_text("[]", encoding="utf-8")
    os.utime(f, (1_700_000_000, 1_700_000_000))
    cloud.push()
    f.write_text("[]", encoding="utf-8")                            # hämtad igen: samma svar, ny tid
    os.utime(f, (1_700_030_000, 1_700_030_000))
    cloud.pull()                                                    # en hämtning under körningen (låset) tar inte tillbaka tiden
    assert f.stat().st_mtime == pytest.approx(1_700_030_000)
    assert cloud.push() == 1 and cloud.push() == 0
    f.unlink()
    cloud._synced.clear()                                           # nästa tick på en tom maskin
    cloud.pull()
    assert f.stat().st_mtime == pytest.approx(1_700_030_000)


@needs_db
def test_ny_tid_skriver_inte_over_nyare_innehall_fran_en_annan_korning(pg):
    f = C.DATA / "analyst.json"
    f.write_text("[]", encoding="utf-8")
    os.utime(f, (1_700_000_000, 1_700_000_000))
    cloud.push()
    with store.connect() as con:                                    # en annan körning hann före
        con.execute("UPDATE docs SET body=?, updated_at=to_timestamp(?) WHERE name=?", ("[1]", 1_700_020_000, "analyst.json"))
    os.utime(f, (1_700_030_000, 1_700_030_000))
    cloud.push()
    cloud.pull()
    assert f.read_text(encoding="utf-8") == "[1]" and f.stat().st_mtime == pytest.approx(1_700_020_000)


@needs_db
def test_lokal_andring_skrivs_inte_over_och_radering_foljer_med(pg):
    f = C.DATA / "tips.json"
    f.write_text('{"tips": [1]}', encoding="utf-8")
    cloud.push()
    f.write_text('{"tips": [1, 2]}', encoding="utf-8")              # ändrad under körningen, inte skickad än
    cloud.pull()
    assert json.loads(f.read_text(encoding="utf-8")) == {"tips": [1, 2]}
    f.unlink()
    cloud.push()
    assert store.connect().execute("SELECT count(*) FROM docs").fetchone()[0] == 0


@needs_db
def test_strategin_synkas_och_en_handandring_vinner(pg):
    f = C.DATA / "STRATEGY.md"
    f.write_text("v1", encoding="utf-8")
    os.utime(f, (1_700_000_000, 1_700_000_000))                     # skickad för länge sedan
    cloud.push()
    cloud._synced.clear()                                           # en ny körning
    f.write_text("v2, ändrad för hand", encoding="utf-8")           # rundan redigerar filen mellan två skript
    cloud.pull()
    assert f.read_text(encoding="utf-8") == "v2, ändrad för hand"   # nästa skript skriver inte över ändringen
    assert cloud.push() >= 1
    f.unlink()
    cloud._synced.clear()                                           # en ny klon i molnet
    cloud.pull()
    assert f.read_text(encoding="utf-8") == "v2, ändrad för hand"


@needs_db
def test_laset_hamtar_och_skickar(pg):
    with lock.held():
        (C.DATA / "talk.json").write_text("{}", encoding="utf-8")
    assert store.connect().execute("SELECT name FROM docs").fetchone()[0] == "talk.json"


@needs_db
def test_migrering_av_lokal_data(pg, monkeypatch, offline):
    _disable(monkeypatch)                                           # först en vanlig lokal körning
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    tick.main(force=True)
    local = L.state(), L.trades(), L.equity_rows()
    n_sig = sqlite3.connect(C.DATA / "yolobot.db").execute("SELECT count(*) FROM signals").fetchone()[0]
    _enable(monkeypatch, pg)
    cloud.migrate(C.DATA)
    cloud.migrate(C.DATA)                                           # går att köra om utan dubbletter
    assert (L.state(), L.trades(), L.equity_rows()) == local
    with store.connect() as con:
        assert con.execute("SELECT count(*) FROM signals").fetchone()[0] == n_sig
        assert con.execute("SELECT count(*) FROM docs WHERE name='latest.json'").fetchone()[0] == 1


def test_varden_skrivs_som_saker_sql():
    assert cloud.lit(None) == "NULL" and cloud.lit(5) == "5" and cloud.lit(1.5) == "1.5" and cloud.lit(True) == "TRUE"
    assert cloud.lit("O'Brien; DROP TABLE trades--") == "'O''Brien; DROP TABLE trades--'"
    assert cloud.lit(float("nan")) == "'NaN'::float8"


@needs_db
def test_text_med_citattecken_och_procent_haller(pg):
    """Rubriker innehåller allt möjligt. De får varken gå sönder eller kunna köras som SQL."""
    title = "Bolaget: 'vinsten' +50% %s; DROP TABLE trades--"
    store.put_news("2026-12-02 10:00", [{"link": "https://example.com/b", "source": "MFN", "ticker": "BOL.ST", "title": title, "text": "x"}])
    con = store.connect()
    assert con.execute("SELECT title FROM news WHERE title LIKE '%vinsten%'").fetchone()[0] == title
    assert con.execute("SELECT count(*) FROM trades").fetchone()[0] == 0


@needs_db
def test_laset_slapper_inte_in_tva(pg, monkeypatch):
    if pg != "http":
        pytest.skip("radlåset används bara över HTTPS")
    monkeypatch.setattr(cloud, "LOCK_WAIT_SEC", 0)
    with lock.held():
        with pytest.raises(RuntimeError, match="upptaget"):
            with cloud._row_lock():
                pass
    with lock.held():                                               # släppt efteråt
        pass


@needs_db
def test_botarna_i_molnet_far_egen_bokforing_och_rubbar_aldrig_termys_filer(pg, offline):
    """Bokföringen går per portfolio, men filerna (docs) och låset ligger alltid under main. En annan bots filer har
    sökvägen bots/<id>/… i namnet, så att en bots körning aldrig kan skriva över Termys dagbok eller strategi."""
    import trade
    from bot import bots as B
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    trade.note("Termys rad")
    with B.use("fri"):
        L.add_order("ABB.ST", "KÖP", 3, "[övrigt] fri")
        trade.note("Nettan rad")
        cloud.push()                                             # som när en av Nettans rundor avslutas
    tick.main(force=True)
    cloud.push()
    con = store.connect()
    ports = {r[0] for r in con.execute("SELECT DISTINCT portfolio FROM docs").fetchall()}
    assert ports == {"main"}
    names = {r[0] for r in con.execute("SELECT name FROM docs").fetchall()}
    assert {"journal.md", "bots/fri/journal.md"} <= names
    body = con.execute("SELECT body FROM docs WHERE name='journal.md'").fetchone()[0]
    assert "Termys rad" in body and "Nettan" not in body
    trades = {(r[0], r[1]) for r in con.execute("SELECT portfolio, ticker FROM trades").fetchall()}
    assert trades == {("main", "BOL.ST"), ("fri", "ABB.ST")}
    eq = {r[0]: r[1] for r in con.execute("SELECT portfolio, count(*) FROM equity GROUP BY portfolio").fetchall()}
    assert eq == {b: 1 for b in B.ORDER if not B.engine(b)}      # Momo och Skuggan får ingen värdekurva förrän kontot är kopplat
    _, pos = L.state()
    assert set(pos) == {"BOL.ST"}

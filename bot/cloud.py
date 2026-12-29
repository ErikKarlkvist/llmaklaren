"""Molnläge: med miljövariabeln STOCKBOT_DB_URL ligger all data i Supabase (Postgres) i stället för i data/.

Utan variabeln är allt som förut: SQLite, CSV och JSON-filer i data/. Testerna och en lokal körning märker ingenting.

Med variabeln:
  - store.py och ledger.py läser och skriver tabellerna direkt (signals, events, news, insider, macro, optflow,
    orders, trades, equity). `connect()` här ger en anslutning som beter sig som sqlite3, så att frågorna i
    q.py, learn.py med flera fungerar oförändrade.
  - De små tillståndsfilerna (latest.json, bot.json, journal.md, cachefilerna) hämtas från tabellen `docs` till
    data/ när ett skript startar och skickas tillbaka när det slutar. data/ är då bara en arbetskopia.
  - Låset mot dubbla fyllningar är ett rådgivande lås i databasen i stället för en fil.

Anslutningen ska vara Supabases "Session pooler" (port 5432): låset kräver en session som lever hela körningen.

  python -m bot.cloud init       skapar tabellerna (supabase/migrations/*.sql)
  python -m bot.cloud migrate    laddar upp lokala data/ en gång: databasen, bokföringen och filerna
  python -m bot.cloud status     antal rader per tabell och senaste filerna
"""
import atexit
import csv
import hashlib
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = ("*.json", "journal.md", "journal/*.md", "STRATEGY.md", "FEATURE_REQUESTS.md", "REFLECTION.md",   # filer i data/ som följer med till `docs`
            "bots/*/*.json", "bots/*/*.md", "bots/*/journal/*.md")                          # och de andra botarnas egna filer
HAND = ("STRATEGY.md", "FEATURE_REQUESTS.md", "REFLECTION.md")   # redigeras för hand mellan körningar: en nyare lokal version gäller
TABLES = ("signals", "events", "news", "insider", "macro", "optflow")
# INSERT OR REPLACE behöver veta nyckeln och kolumnerna i Postgres
UPSERT = {
    "signals": (("ticker", "ts"), ("ts", "ticker", "market", "last", "chg", "rel", "vs_vwap", "vol_ratio", "trend5")),
    "macro": (("symbol", "ts"), ("ts", "symbol", "last", "chg")),
    "optflow": (("ticker", "date"), ("date", "ticker", "call_vol", "put_vol")),
}

_data: Path | None = None
_synced: dict[str, str] = {}        # filnamn -> sha1 vid senaste hämtning eller sändning
_times: dict[str, float] = {}       # filnamn -> ändringstid då: cacharna räknar ålder på den, så en ny tid är också en ändring


def url():
    """Anslutningssträngen: miljövariabeln (GitHub Actions) eller filen ~/.config/stockbot/db_url (Eriks Mac, utanför repot)."""
    if os.environ.get("STOCKBOT_DB_URL"):
        return _safe(os.environ["STOCKBOT_DB_URL"].strip())
    f = Path(os.environ.get("STOCKBOT_DB_FILE") or Path.home() / ".config" / "stockbot" / "db_url")
    try:
        return _safe(f.read_text(encoding="utf-8").strip()) or None
    except OSError:
        return None


def _safe(s: str) -> str:
    """Ett lösenord med @, / eller # klistrat rakt in i adressen delar den på fel ställe. Koda lösenordet så att det håller."""
    m = re.match(r"^(postgres(?:ql)?://)([^:/@]+):(.*)@([^@/]+)(/.*)?$", s)
    if not m:
        return s
    head, user, pw, host, tail = m.groups()
    return f"{head}{user}:{quote(unquote(pw), safe='')}@{host}{tail or ''}"


def api():
    """Supabases HTTPS-adress (https://<projekt>.supabase.co) för miljöer utan port 5432. Går före anslutningssträngen."""
    return (os.environ.get("STOCKBOT_API_URL") or "").rstrip("/") or None


def enabled():
    return bool(api() or url())


def portfolio():
    """Den bot vars bokföring (orders, trades, equity) läses och skrivs. "main" är Termy."""
    return os.environ.get("STOCKBOT_PORTFOLIO") or "main"


# Filerna i `docs` och låset är gemensamma för alla botar och ligger alltid under "main". De andra botarnas filer
# har sökvägen bots/<id>/… i namnet, så att en bots körning aldrig kan skriva över Termys filer med sina egna.
DOCS = "main"


# --- anslutning som beter sig som sqlite3 -----------------------------------------------------------------

class Row(tuple):
    """Som sqlite3.Row: r[0], r["kolumn"] och dict(r) fungerar alla."""
    def __new__(cls, values, names):
        self = super().__new__(cls, values)
        self._names = names
        return self

    def __getitem__(self, k):
        return super().__getitem__(self._names.index(k) if isinstance(k, str) else k)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [c.name for c in cursor.description or []]
    return lambda values: Row(values, names)


def translate(sql: str) -> str:
    """SQLite-dialekt till Postgres: platshållare, INSERT OR IGNORE och INSERT OR REPLACE."""
    parts = re.split(r"('(?:[^']|'')*')", sql)          # rör inte text inom citattecken
    sql = "".join(p.replace("%", "%%") if i % 2 else p.replace("%", "%%").replace("?", "%s") for i, p in enumerate(parts))
    m = re.match(r"\s*INSERT OR (IGNORE|REPLACE) INTO (\w+)", sql, re.I)
    if not m:
        return sql
    sql = re.sub(r"INSERT OR (IGNORE|REPLACE) INTO", "INSERT INTO", sql, count=1, flags=re.I)
    if m.group(1).upper() == "IGNORE":
        return sql + " ON CONFLICT DO NOTHING"
    key, cols = UPSERT[m.group(2).lower()]
    sets = ", ".join(f"{c}=EXCLUDED.{c}" for c in cols if c not in key)
    return f"{sql} ON CONFLICT ({', '.join(key)}) DO UPDATE SET {sets}"


class Con:
    def __init__(self, readonly=False):
        import psycopg
        self.pg = psycopg.connect(url(), row_factory=_row_factory, prepare_threshold=None)
        self.total_changes = 0
        if readonly:
            self.pg.execute("SET TRANSACTION READ ONLY")

    def execute(self, sql, args=()):
        cur = self.pg.execute(translate(sql), tuple(args))
        if cur.description is None and cur.rowcount > 0:
            self.total_changes += cur.rowcount
        return cur

    def executemany(self, sql, rows):
        rows = [tuple(r) for r in rows]
        cur = self.pg.cursor()
        if rows:
            cur.executemany(translate(sql), rows)
            self.total_changes += max(cur.rowcount, 0)
        return cur

    def executescript(self, _sql):
        """Tabellerna skapas av migreringen (`python -m bot.cloud init`), inte av varje anslutning."""

    def commit(self):
        self.pg.commit()

    def close(self):
        self.pg.close()

    def __enter__(self):
        return self

    def __exit__(self, exc, *_):
        self.pg.rollback() if exc else self.pg.commit()


# --- samma sak över HTTPS -----------------------------------------------------------------------------------

def lit(v) -> str:
    """Ett värde som SQL-text. Över HTTPS finns inga bundna parametrar, så allt skrivs in i frågan här."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)) or type(v).__module__ == "numpy":
        f = float(v)
        if f != f:
            return "'NaN'::float8"
        if f in (float("inf"), float("-inf")):
            return f"'{'-' if f < 0 else ''}Infinity'::float8"
        return repr(int(v)) if float(v).is_integer() and not isinstance(v, float) else repr(f)
    return "'" + str(v).replace("\x00", "").replace("'", "''") + "'"


def _rpc(sql: str, readonly=False) -> dict:
    """Ett anrop till funktionen stockbot_sql. Nyckeln kommer ur STOCKBOT_API_KEY, eller sätts på av miljöns proxy."""
    import requests
    key = os.environ.get("STOCKBOT_API_KEY")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"} if key else {}
    r = requests.post(f"{api()}/rest/v1/rpc/stockbot_sql", json={"q": sql, "readonly": readonly}, headers=headers, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"Supabase svarade {r.status_code}: {r.text[:300]}")
    return r.json()


class Cur:
    def __init__(self, out):
        rows = out.get("rows")
        self.rowcount = len(rows) if rows is not None else int(out.get("n") or 0)
        names = list(rows[0]) if rows else []
        self._rows = [Row(list(r.values()), names) for r in rows or []]
        self.description = [(n,) for n in names] if rows is not None else None

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchmany(self, n):
        rows, self._rows = self._rows[:n], self._rows[n:]
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class HttpCon:
    """Samma yta som Con, men varje fråga är ett eget HTTPS-anrop och en egen transaktion."""
    def __init__(self, readonly=False):
        self.readonly = readonly
        self.total_changes = 0

    def execute(self, sql, args=()):
        cur = Cur(_rpc(translate(sql) % tuple(lit(a) for a in args), self.readonly))
        if cur.description is None:
            self.total_changes += cur.rowcount
        return cur

    def executemany(self, sql, rows):
        """Alla rader i en enda INSERT: ett anrop i stället för ett per rad."""
        rows = [tuple(r) for r in rows]
        if not rows:
            return Cur({"n": 0})
        t = re.match(r"\s*INSERT OR REPLACE INTO (\w+)", sql, re.I)
        if t:                                   # samma nyckel två gånger i en INSERT avvisas: den sista raden gäller
            key, cols = UPSERT[t.group(1).lower()]
            rows = list({tuple(r[cols.index(k)] for k in key): r for r in rows}.values())
        sql = translate(sql)
        m = re.search(r"VALUES\s*(\([^()]*\))", sql, re.I)
        values = ", ".join(m.group(1) % tuple(lit(a) for a in r) for r in rows)
        cur = Cur(_rpc(sql[:m.start(1)].replace("%%", "%") + values + sql[m.end(1):].replace("%%", "%"), self.readonly))
        self.total_changes += cur.rowcount
        return cur

    def executescript(self, _sql):
        pass

    def commit(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def connect(readonly=False):
    return HttpCon(readonly) if api() else Con(readonly)


# --- bokföringen (orders, trades, equity) ------------------------------------------------------------------

INT_COLS = {"qty"}
TEXT_COLS = {"id", "created", "ticker", "side", "reason", "status", "filled", "note", "ts", "order_id", "kind",
             "market", "currency", "avanza"}


def _val(col, v):
    if v is None or v == "":
        return None
    if col in TEXT_COLS:
        return str(v)
    return int(float(v)) if col in INT_COLS else float(v)


def _txt(col, v):
    """Som CSV-läsningen gav: allt är text och tomt är ''. Hela belopp skrivs utan decimal, övriga tal som flyttal
    (över HTTPS kommer 1.0 tillbaka som 1, och bokföringen ska se likadan ut oavsett väg)."""
    if v is None:
        return ""
    if col in TEXT_COLS:
        return str(v)
    if col in INT_COLS or (col == "amount" and float(v) == int(float(v))):
        return str(int(float(v)))
    return str(float(v))


def table_read(table, cols):
    with connect() as con:
        rows = con.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE portfolio=? ORDER BY seq", (portfolio(),)).fetchall()
    return [{c: _txt(c, r[i]) for i, c in enumerate(cols)} for r in rows]


def table_append(table, cols, row):
    with connect() as con:
        con.execute(f"INSERT INTO {table} (portfolio, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
                    (portfolio(), *[_val(c, row.get(c)) for c in cols]))


def orders_write(cols, rows):
    """Skriver tillbaka alla ordrar efter en fyllning eller makulering: befintliga uppdateras på sitt id."""
    sets = ", ".join(f"{c}=EXCLUDED.{c}" for c in cols if c != "id")
    with connect() as con:
        con.executemany(f"INSERT INTO orders (portfolio, {', '.join(cols)}) VALUES (?{', ?' * len(cols)}) "
                        f"ON CONFLICT (portfolio, id) DO UPDATE SET {sets}",
                        [(portfolio(), *[_val(c, r.get(c)) for c in cols]) for r in rows])


# --- tillståndsfilerna (docs) -----------------------------------------------------------------------------

def _files():
    out = {}
    for pat in PATTERNS:
        for p in sorted(_data.glob(pat)):
            out[p.relative_to(_data).as_posix()] = p
    return out


def _sha(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def _mark(name, p):
    _synced[name], _times[name] = _sha(p), p.stat().st_mtime


def _touched(name, p) -> bool:
    return name in _times and abs(p.stat().st_mtime - _times[name]) >= 0.01


def pull():
    """Hämtar filerna från `docs` till data/. En fil som ändrats lokalt sedan förra hämtningen lämnas i fred."""
    with connect() as con:
        head = con.execute("SELECT name, extract(epoch FROM updated_at) FROM docs WHERE portfolio=?", (DOCS,)).fetchall()
        want = []
        for name, epoch in head:
            p = _data / name
            if p.exists() and name in _synced and _sha(p) != _synced[name]:
                continue                                    # ändrad här under körningen: vår version gäller
            if Path(name).name in HAND and p.exists() and p.stat().st_mtime > float(epoch) + 0.01:
                continue                                    # ändrad för hand efter senaste sändningen: skickas vid avslut
            if p.exists() and abs(p.stat().st_mtime - float(epoch)) < 0.01:
                _mark(name, p)
                continue                                    # arbetskopian är redan aktuell
            if p.exists() and name in _synced and _touched(name, p) and abs(_times[name] - float(epoch)) < 0.01:
                continue                                    # omhämtad här med samma innehåll: den nya tiden skickas vid avslut
            want.append(name)
        for name in want:
            body, epoch = con.execute("SELECT body, extract(epoch FROM updated_at) FROM docs WHERE portfolio=? AND name=?",
                                      (DOCS, name)).fetchone()
            p = _data / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
            os.utime(p, (float(epoch), float(epoch)))       # cacharna räknar ålder på filens ändringstid
            _mark(name, p)
    return len(want)


def push():
    """Skickar nya och ändrade filer till `docs`, och tar bort dem som raderats här. En fil med samma innehåll men ny
    ändringstid får bara sin tid uppdaterad, och bara om ingen annan har skrivit nytt innehåll sedan dess."""
    files = _files()
    changed = [(n, p) for n, p in files.items() if _synced.get(n) != _sha(p)]
    touched = [(n, p) for n, p in files.items() if _synced.get(n) == _sha(p) and _touched(n, p)]
    gone = [n for n in _synced if n not in files]
    if not changed and not touched and not gone:
        return 0
    with connect() as con:
        for name, p in changed:
            con.execute("INSERT INTO docs (portfolio, name, body, updated_at) VALUES (?, ?, ?, to_timestamp(?)) "
                        "ON CONFLICT (portfolio, name) DO UPDATE SET body=EXCLUDED.body, updated_at=EXCLUDED.updated_at",
                        (DOCS, name, p.read_text(encoding="utf-8"), p.stat().st_mtime))
            _mark(name, p)
        for name, p in touched:
            con.execute("UPDATE docs SET updated_at=to_timestamp(?) WHERE portfolio=? AND name=? AND body=?",
                        (p.stat().st_mtime, DOCS, name, p.read_text(encoding="utf-8")))
            _mark(name, p)
        for name in gone:
            con.execute("DELETE FROM docs WHERE portfolio=? AND name=?", (DOCS, name))
            _synced.pop(name)
            _times.pop(name, None)
    return len(changed) + len(touched) + len(gone)


def attach(data_dir: Path):
    """Anropas av config.py vid import: hämtar filerna och ser till att ändringar skickas när skriptet slutar."""
    global _data
    _data = Path(data_dir)
    if not enabled():
        return
    _data.mkdir(parents=True, exist_ok=True)
    pull()
    atexit.register(_push_at_exit)


def _push_at_exit():
    try:
        push()
    except Exception as ex:                                 # ett avslut får aldrig dölja skriptets eget fel
        print(f"molnet: filerna kunde inte skickas: {ex}", file=sys.stderr)


@contextmanager
def lock():
    """Ett lås för alla botar i databasen (en tick fyller allas order). Filerna hämtas om innanför låset och skickas innan det släpps."""
    if api():
        with _row_lock():
            pull()
            yield
            push()
        return
    import psycopg
    with psycopg.connect(url(), autocommit=True) as pg:
        pg.execute("SELECT pg_advisory_lock(hashtext(%s))", (f"stockbot:{DOCS}",))
        try:
            pull()
            yield
            push()
        finally:
            pg.execute("SELECT pg_advisory_unlock(hashtext(%s))", (f"stockbot:{DOCS}",))


LOCK_MINUTES, LOCK_WAIT_SEC = 10, 300


@contextmanager
def _row_lock():
    """Lås över HTTPS: en rad i tabellen locks som går ut efter LOCK_MINUTES om körningen dör."""
    import time
    import uuid
    name, me = f"stockbot:{DOCS}", uuid.uuid4().hex
    con, waited = connect(), 0
    while con.execute(f"INSERT INTO locks (name, holder, expires) VALUES (?, ?, now() + interval '{LOCK_MINUTES} minutes') "
                      "ON CONFLICT (name) DO UPDATE SET holder=EXCLUDED.holder, expires=EXCLUDED.expires "
                      "WHERE locks.expires < now()", (name, me)).rowcount == 0:
        if waited >= LOCK_WAIT_SEC:
            raise RuntimeError("låset är upptaget: en annan körning håller på")
        time.sleep(2)
        waited += 2
    try:
        yield
    finally:
        con.execute("DELETE FROM locks WHERE name=? AND holder=?", (name, me))


# --- kommandon -------------------------------------------------------------------------------------------

def init():
    import psycopg
    with psycopg.connect(url(), autocommit=True) as pg:
        for f in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
            pg.execute(f.read_text(encoding="utf-8"))
            print(f"körde {f.name}")


def migrate(data_dir: Path):
    """Laddar upp en lokal data/-mapp. Går att köra om: rader som redan finns hoppas över, bokföringen ersätts."""
    global _data
    _data = Path(data_dir)
    db = _data / "yolobot.db"
    with connect() as con:
        if db.exists():
            src = sqlite3.connect(db)
            for t in TABLES:
                if not src.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone():
                    continue
                cur = src.execute(f"SELECT * FROM {t}")
                cols = [c[0] for c in cur.description]
                rows = cur.fetchall()
                con.executemany(f"INSERT INTO {t} ({', '.join(cols)}) VALUES (?{', ?' * (len(cols) - 1)}) ON CONFLICT DO NOTHING", rows)
                print(f"{t}: {len(rows)} rader")
            con.execute("SELECT setval(pg_get_serial_sequence('events', 'id'), (SELECT coalesce(max(id), 1) FROM events))")
        for t in ("orders", "trades", "equity"):
            f = _data / f"{t}.csv"
            if not f.exists():
                continue
            with f.open(newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            con.execute(f"DELETE FROM {t} WHERE portfolio=?", (portfolio(),))
            if rows:
                cols = list(rows[0])
                con.executemany(f"INSERT INTO {t} (portfolio, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
                                [(portfolio(), *[_val(c, r.get(c)) for c in cols]) for r in rows])
            print(f"{t}: {len(rows)} rader")
    _synced.clear()
    print(f"filer: {push()} skickade")


def status():
    with connect() as con:
        for t in (*TABLES, "orders", "trades", "equity", "docs"):
            print(f"{t:8} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]}")
        for r in con.execute("SELECT name, to_char(updated_at AT TIME ZONE 'Europe/Stockholm', 'YYYY-MM-DD HH24:MI') FROM docs "
                             "WHERE portfolio=? ORDER BY updated_at DESC LIMIT 5", (DOCS,)):
            print(f"  {r[1]} {r[0]}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if not enabled():
        sys.exit("Lägg anslutningssträngen från Supabase (Session pooler) i ~/.config/stockbot/db_url eller i STOCKBOT_DB_URL först.")
    if cmd == "init":
        init()
    elif cmd == "migrate":
        migrate(Path(os.environ.get("YOLOBOT_DATA") or ROOT / "data"))
    elif cmd == "status":
        status()
    else:
        sys.exit(__doc__)

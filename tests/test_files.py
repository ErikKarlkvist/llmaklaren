"""Filerna i data/ skrivs i ett steg (bot/files.py), så att skript som körs samtidigt aldrig läser en tom eller halv fil."""
import json
import os
import re
import threading
from pathlib import Path

import pytest

from bot import cloud, config as C, files


def test_lasaren_ser_aldrig_en_halv_fil(tmp_path):
    p = tmp_path / "latest.json"
    versions = [json.dumps({"v": i, "fyll": "x" * 300_000}) for i in range(2)]
    files.write(p, versions[0])
    done, bad = threading.Event(), []

    def read():
        while not done.is_set():
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as ex:
                bad.append(repr(ex)[:80])
    readers = [threading.Thread(target=read) for _ in range(3)]
    [t.start() for t in readers]
    for i in range(150):
        files.write(p, versions[i % 2])
    done.set()
    [t.join() for t in readers]
    assert bad == [] and os.listdir(tmp_path) == ["latest.json"]


def test_tiden_ar_satt_redan_vid_bytet(tmp_path, monkeypatch):
    p, seen, real = tmp_path / "eps.json", [], os.replace
    monkeypatch.setattr(files.os, "replace", lambda a, b: seen.append((Path(a), Path(a).stat().st_mtime)) or real(a, b))
    files.write(p, "{}", 1_700_000_000.5)
    [(tmp, mtime)] = seen
    assert mtime == pytest.approx(1_700_000_000.5, abs=0.01) and p.stat().st_mtime == pytest.approx(mtime)
    assert tmp.parent == p.parent and tmp != p


def test_ett_avbrutet_byte_lamnar_den_gamla_filen(tmp_path, monkeypatch):
    p = tmp_path / "latest.json"
    p.write_text("gammal", encoding="utf-8")
    monkeypatch.setattr(files.os, "replace", lambda a, b: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        files.write(p, "ny")
    assert p.read_text(encoding="utf-8") == "gammal" and os.listdir(tmp_path) == ["latest.json"]


def test_en_tillfallig_fil_skickas_aldrig_till_molnet(monkeypatch):
    """Också om skriptet dör mitt i: namnet får inte matcha något av mönstren för `docs`, i någon mapp."""
    names, real = [], os.replace
    monkeypatch.setattr(files.os, "replace", lambda a, b: names.append(Path(a)) or real(a, b))
    for rel in ("latest.json", "journal.md", "STRATEGY.md", "journal/2026-12.md", "bots/mon/talk.json", "bots/mon/journal/2026-12.md"):
        (C.DATA / rel).parent.mkdir(parents=True, exist_ok=True)
        files.write(C.DATA / rel, "x")
    for tmp in names:
        tmp.write_text("halv", encoding="utf-8")
    monkeypatch.setattr(cloud, "_data", C.DATA)
    assert len(names) == 6 and not [n for n in cloud._files() if n.endswith(files.SUFFIX)]
    assert "latest.json" in cloud._files()


class FakeCon:
    """Det `pull` frågar efter: listan med tider, och en fil i taget."""
    def __init__(self, docs):
        self.docs = docs

    def execute(self, sql, args):
        rows = [(n, t) for n, (_, t) in self.docs.items()] if "name=?" not in sql else [self.docs[args[1]]]
        return type("Cur", (), {"fetchall": lambda s: rows, "fetchone": lambda s: rows[0]})()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def test_pull_byter_filen_i_ett_steg(monkeypatch):
    p, seen, real = C.DATA / "latest.json", [], os.replace
    p.write_text('{"ts": "gammal"}', encoding="utf-8")
    os.utime(p, (1_000, 1_000))
    monkeypatch.setattr(cloud, "_data", C.DATA)
    monkeypatch.setattr(cloud, "_synced", {})
    monkeypatch.setattr(cloud, "_times", {})
    monkeypatch.setattr(cloud, "connect", lambda: FakeCon({"latest.json": ('{"ts": "ny"}', 1_700_000_000.25)}))
    monkeypatch.setattr(files.os, "replace", lambda a, b: seen.append(p.read_text(encoding="utf-8")) or real(a, b))
    assert cloud.pull() == 1
    assert seen == ['{"ts": "gammal"}']                      # den gamla filen är hel ända fram till bytet
    assert json.loads(p.read_text(encoding="utf-8")) == {"ts": "ny"}
    assert p.stat().st_mtime == pytest.approx(1_700_000_000.25, abs=0.01)
    assert cloud.pull() == 0                                 # tiden stämmer, så inget hämtas om


def test_ingen_skriver_datafilerna_direkt():
    """Nya skrivningar ska gå genom files.write, annars är felet tillbaka."""
    found = [f"{f.relative_to(C.ROOT)}:{i}" for f in [*C.ROOT.glob("*.py"), *C.ROOT.glob("bot/*.py")] if f.name != "files.py"
             for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"\.write_text\(", line)]
    assert found == []

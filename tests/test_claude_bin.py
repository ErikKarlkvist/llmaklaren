"""Var Claude letas upp för extra rundor och frågeläget: samma kod på Macen och i Claudes molnmiljö."""
from bot import config as C


def test_miljovariabeln_gar_fore(monkeypatch):
    monkeypatch.setenv("STOCKBOT_CLAUDE_BIN", "/egen/claude")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/claude")
    assert C.find_claude() == "/egen/claude"


def test_claude_i_path_anvands_i_molnet(monkeypatch):
    monkeypatch.delenv("STOCKBOT_CLAUDE_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: "/opt/node22/bin/claude" if name == "claude" else None)
    assert C.find_claude() == "/opt/node22/bin/claude"


def test_macen_ar_reserv_nar_path_saknar_claude(monkeypatch):
    monkeypatch.delenv("STOCKBOT_CLAUDE_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)       # launchd startar utan Homebrew i PATH
    assert C.find_claude() == C.CLAUDE_MAC == "/opt/homebrew/bin/claude"

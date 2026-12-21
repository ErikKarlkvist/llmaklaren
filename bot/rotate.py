"""Håller filer som läses ofta små: dagbok och loggar flyttas till månadsarkiv när månaden byts."""
import re
from datetime import datetime

from . import config as C


def monthly(path, archive_dir, first_ts_pattern):
    """Om filens första tidsstämpel är från en tidigare månad flyttas hela filen till archive_dir/ÅÅÅÅ-MM<suffix>."""
    if not path.exists():
        return
    head = path.read_text(encoding="utf-8")[:2000]
    m = re.search(first_ts_pattern, head)
    if not m or m.group(1) >= datetime.now(C.TZ).strftime("%Y-%m"):
        return
    archive_dir.mkdir(parents=True, exist_ok=True)
    target = archive_dir / f"{m.group(1)}{path.suffix}"
    with target.open("a", encoding="utf-8") as f:
        f.write(path.read_text(encoding="utf-8"))
    path.unlink()


def journal():
    monthly(C.bot_dir() / "journal.md", C.bot_dir() / "journal", r"\*\*(\d{4}-\d\d)-\d\d \d\d:\d\d\*\*")


def logs():
    for name in ("tick.log", "cron.log"):
        monthly(C.DATA / name, C.DATA / "logs" / name.split(".")[0], r"(\d{4}-\d\d)-\d\d \d\d:\d\d")
    prune_wake_logs()


def prune_wake_logs(days=30):
    d = C.DATA / "wake_logs"
    if not d.exists():
        return
    cutoff = datetime.now().timestamp() - days * 86400
    for f in d.glob("*.log"):
        if f.stat().st_mtime < cutoff:
            f.unlink()

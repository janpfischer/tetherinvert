"""The log on disk: what the window's log shows and what the command line prints, one file a day in
~/.tetherinvert/logs/ (2026-12-27.log), kept KEEP_DAYS. To look back at a session that went wrong,
and to attach to an issue.

Writing never fails what is being logged: a full disk or a missing folder loses the line, not the scan.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from .paths import home

KEEP_DAYS = 30
MARKS = {"info": " ", "file": "✓", "warning": "!"}  # as the window's log panel copies them
DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})\.log$")


def folder() -> Path:
    return home() / "logs"


def current(now: Optional[float] = None) -> Path:
    """Today's file."""
    return folder() / f"{time.strftime('%Y-%m-%d', time.localtime(now))}.log"


def write(text: str, level: str = "info", now: Optional[float] = None) -> None:
    """A line, "HH:MM:SS mark text", into today's file; a text of several lines indented under it."""
    stamp = time.strftime("%H:%M:%S", time.localtime(now))
    lines = str(text).rstrip("\n").splitlines() or [""]
    body = f"{stamp} {MARKS.get(level, ' ')} {lines[0]}\n" + "".join(f"           {line}\n" for line in lines[1:])
    try:
        folder().mkdir(parents=True, exist_ok=True)
        with open(current(now), "a", encoding="utf-8") as handle:
            handle.write(body)
    except OSError:
        pass


def prune(now: Optional[float] = None) -> list[Path]:
    """Delete the files older than KEEP_DAYS, by the day in their names. Returns them."""
    cutoff = time.strftime("%Y-%m-%d", time.localtime((now or time.time()) - KEEP_DAYS * 86400))
    gone = []
    try:
        for path in folder().glob("*.log"):
            day = DAY.match(path.name)
            if day and day.group(1) < cutoff:
                path.unlink(missing_ok=True)
                gone.append(path)
    except OSError:
        pass
    return gone


class Tee:
    """The command line's output: printed as always, and every whole line also into the log file."""

    def __init__(self, stream) -> None:
        self._stream, self._partial = stream, ""

    def write(self, text: str) -> int:
        self._partial += text
        *lines, self._partial = self._partial.split("\n")
        for line in lines:
            if line.strip():
                write(line, "warning" if line.startswith(("WARNING", "error")) else "info")
        return self._stream.write(text)

    def flush(self) -> None:
        self._stream.flush()

    def __getattr__(self, name: str):
        return getattr(self._stream, name)

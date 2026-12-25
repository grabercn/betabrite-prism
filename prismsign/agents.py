"""Count the Claude Code agents that are working now, on this computer and others reached over SSH.

Uses `claude agents --json`, which lists one computer's sessions. It doesn't list cloud sessions.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from prismsign import protocol as p

EVERY = 5.0
HOST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(@[A-Za-z0-9_][A-Za-z0-9_.-]*)?")
REMOTE = """"$SHELL" -lc 'PATH="$HOME/.local/bin:$PATH" claude agents --json'"""


def check_host(host: str) -> str:
    if not isinstance(host, str) or not HOST.fullmatch(host):  # never let a name become an ssh option
        raise p.ProtocolError("give the computer as name or user@name")
    return host


def count_busy(host: str | None = None) -> int:
    """Working agents on this computer, or on `host` using an SSH key that already works."""
    if host is None:
        claude = shutil.which("claude")
        if not claude:
            raise OSError("Claude Code isn't installed")
        args = [claude, "agents", "--json"]
    else:
        args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", check_host(host), REMOTE]
    r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise OSError((r.stderr.strip().splitlines() or ["the command failed"])[-1][:200])
    return sum(1 for a in json.loads(r.stdout) if a.get("status") == "busy")


class AgentCounter:
    def __init__(self, hosts=(), count=count_busy):
        self.hosts, self._count = [check_host(h) for h in hosts], count
        self.enabled = False
        self.sources = []
        self._stop = threading.Event()

    @property
    def total(self) -> int:
        return sum(s["count"] or 0 for s in self.sources) if self.enabled else 0

    def _one(self, host):
        name = host or "this computer"
        try:
            return {"name": name, "count": self._count(host), "error": None}
        except Exception as e:  # one missing computer must not hide the others
            return {"name": name, "count": None, "error": str(e)[:200]}

    def step(self):
        if self.enabled:
            names = [None, *self.hosts]
            with ThreadPoolExecutor(len(names)) as pool:
                self.sources = list(pool.map(self._one, names))

    def _run(self):
        while not self._stop.is_set():
            self.step()
            self._stop.wait(EVERY)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop.set()

    def status(self) -> dict:
        return {"enabled": self.enabled, "count": self.total, "sources": self.sources if self.enabled else []}

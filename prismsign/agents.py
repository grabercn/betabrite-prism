"""See which Claude Code agents are working now and on what, here and on computers reached over SSH.

Uses `claude agents --json`, which lists one computer's sessions but not cloud sessions, and the end of
each session's transcript. Only an agent's own words or a step's short description are shown, never raw
commands or file contents.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from prismsign import protocol as p

EVERY = 5.0
TAIL = 300_000
NAME_MAX, DOING_MAX = 26, 54  # keeps an alert short enough for the sign
HOST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(@[A-Za-z0-9_][A-Za-z0-9_.-]*)?")
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}")
REMOTE = r"""j=$("$SHELL" -lc 'PATH="$HOME/.local/bin:$PATH" claude agents --json') || exit 1
printf '%s\n' "$j"
for i in $(printf '%s' "$j" | grep -oE '[0-9a-f]{8}-[0-9a-f-]{27}'); do
  printf '\n@@ %s\n' "$i"
  tail -c 300000 "$HOME"/.claude/projects/*/"$i".jsonl 2>/dev/null | grep '"type":"assistant"' | tail -n 8
done
exit 0
"""
VERBS = {"Read": "Reading", "Edit": "Editing", "Write": "Writing", "NotebookEdit": "Editing",
         "Grep": "Searching", "Glob": "Searching", "WebSearch": "Searching the web",
         "WebFetch": "Reading a web page"}


def check_host(host: str) -> str:
    if not isinstance(host, str) or not HOST.fullmatch(host):  # never let a name become an ssh option
        raise p.ProtocolError("give the computer as name or user@name")
    return host


def clean(text, limit: int) -> str:
    """Plain one-line ASCII, cut to length."""
    text = str(text or "").translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"',
                                      0x2013: "-", 0x2014: "-", 0x2026: "..."})
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = " ".join(re.sub(r"[*`#|\x00-\x1f\x7f]+", " ", text).split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def doing(lines) -> str:
    """The newest message or step in some transcript lines."""
    for line in reversed(list(lines)):
        try:
            entry = json.loads(line)
            if entry.get("type") != "assistant" or entry.get("isSidechain"):
                continue
            blocks = entry["message"]["content"]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        for b in reversed(blocks if isinstance(blocks, list) else []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and clean(b.get("text"), DOING_MAX):
                first = next(x for x in b["text"].splitlines() if clean(x, DOING_MAX))
                return clean(first, DOING_MAX)
            if b.get("type") == "tool_use":
                given = b.get("input") if isinstance(b.get("input"), dict) else {}
                name = str(b.get("name", ""))
                file = re.split(r"[\\/]", str(given.get("file_path") or ""))[-1]
                return clean(given.get("description")
                             or f"{VERBS.get(name, 'Using ' + name.split('__')[-1])} {file}", DOING_MAX)
    return ""


def _run(args, script: str | None = None) -> str:
    stdin = {"input": script.encode()} if script else {"stdin": subprocess.DEVNULL}
    r = subprocess.run(args, capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **stdin)
    if r.returncode:
        error = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise OSError((error or ["the command failed"])[-1][:200])
    return r.stdout.decode("utf-8", "replace")


def _local_lines(session: str) -> list[str]:
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    for path in (base / "projects").glob(f"*/{session}.jsonl"):
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - TAIL))
            return f.read().decode("utf-8", "replace").split("\n")
    return []


def busy_agents(host: str | None = None) -> list[dict]:
    """Working agents on this computer, or on `host` using an SSH key that already works."""
    if host is None:
        claude = shutil.which("claude")
        if not claude:
            raise OSError("Claude Code isn't installed")
        listing, parts = _run([claude, "agents", "--json"]), []
    else:
        out = _run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", check_host(host), "sh -s"], REMOTE)
        listing, *parts = out.split("\n@@ ")
    lines = {x.split("\n", 1)[0].strip(): x.split("\n")[1:] for x in parts}
    found = []
    for a in json.loads(listing):
        if a.get("status") == "busy":
            sid = str(a.get("sessionId") or "")
            if host is None and SESSION.fullmatch(sid):
                lines[sid] = _local_lines(sid)
            found.append({"name": clean(a.get("name"), NAME_MAX) or "Agent", "doing": doing(lines.get(sid, []))})
    return found


def page(number: int, agent: dict) -> str:
    """A sign message for one agent: `1: name step`."""
    name, step = (agent[k].replace("{", "{{").replace("}", "}}") for k in ("name", "doing"))
    return f"{{amber}}{number}: {name}" + (f" {{green}}{step}" if step else "")


class AgentCounter:
    def __init__(self, hosts=(), look=busy_agents):
        self.hosts, self._look = [check_host(h) for h in hosts], look
        self.enabled = False
        self.sources = []
        self._stop = threading.Event()

    @property
    def agents(self) -> list[dict]:
        return [a for s in self.sources for a in s["agents"]] if self.enabled else []

    @property
    def pages(self) -> list[str]:
        return [page(i, a) for i, a in enumerate(self.agents, 1)]

    def _one(self, host):
        name = host or "this computer"
        try:
            found = self._look(host)
            return {"name": name, "count": len(found), "agents": found, "error": None}
        except Exception as e:  # one missing computer must not hide the others
            return {"name": name, "count": None, "agents": [], "error": str(e)[:200]}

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
        return {"enabled": self.enabled, "count": len(self.agents), "sources": self.sources if self.enabled else []}

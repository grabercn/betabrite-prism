"""Show what another program is doing: poll a JSON status URL and put its state on the sign.

The sign changes only when the state does. States appear as an alert, so stored messages are kept.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from pathlib import Path

from prismsign import protocol as p
from prismsign import transport as t
from prismsign.agents import AgentCounter, check_host, page

# state: (label, page colour, sign text, sign mode, seconds shown; 0 = until the state changes)
# Lasting states scroll, because held text can blink as it repeats.
# Preset colours only: a real sign accepted {#RRGGBB} text but stayed blank.
STATES = {
    "idle": ("Idle", "#6b7280", "", "", 0),
    "thinking": ("Thinking", "#eab308", "{yellow}Thinking", "rotate", 0),
    "working": ("Working", "#22c55e", "{green}Working", "rotate", 0),
    "delegating": ("Delegating", "#15803d", "{dimgreen}Delegating", "rotate", 0),
    "needs-you": ("Needs you", "#f97316", "{orange}Needs you", "rotate", 0),
    "done": ("Done", "#22c55e", "{green}Done", "hold", 4),
    "error": ("Error", "#ef4444", "{red}Error", "hold", 6),
}
CONFIG = Path.home() / ".prismsign.json"
TICK = 2.0
TEST_HOLD = 5.0
MAX_MISSES = 3
PAGE_BASE, PAGE_PER_CHAR = 5.0, 0.15  # seconds each agent stays on the sign


def check_url(url: str) -> str:
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")) or len(url) > 500 or any(c.isspace() for c in url):
        raise p.ProtocolError("the status URL must start with http:// or https://")
    return url


def fetch_state(url: str) -> str:
    """Read `activity`, or else `state`, from a JSON object."""
    with urllib.request.urlopen(url, timeout=4) as r:
        data = json.loads(r.read(64 * 1024))
    state = (data.get("activity") or data.get("state")) if isinstance(data, dict) else None
    if not isinstance(state, str) or state not in STATES:
        raise ValueError("the status URL didn't return a known state")
    return state


class Follower:
    def __init__(self, sign, config: Path | None = None, fetch=fetch_state, counter=None):
        self.sign, self.config, self.fetch = sign, config, fetch
        self.url, self.enabled = "", False
        self.state = None        # last state handled; None = unknown
        self.error = None
        self._text = None        # what we last put on the sign; "" = nothing, None = send it again
        self._until = None       # when a timed alert ends
        self._pause = 0.0        # leave a test on the sign until then
        self._misses = 0
        self._page, self._turn, self._next = "", -1, 0.0  # the agent showing now
        self._seen = set()       # (name, step) pairs already scrolled
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        hosts, count = [], False
        if config and config.exists():
            try:
                saved = json.loads(config.read_text("utf-8"))
                self.url = check_url(saved["url"]) if saved.get("url") else ""
                self.enabled = bool(self.url) and saved.get("enabled") is True
                hosts = [check_host(h) for h in saved.get("hosts", [])]
                count = saved.get("agents") is True
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.error = f"could not read {config}: {e}"
        self.counter = counter or AgentCounter(hosts)
        self.counter.enabled = count

    def status(self) -> dict:
        return {"enabled": self.enabled, "url": self.url, "state": self.state, "error": self.error,
                "agents": self.counter.status(),
                "states": [{"state": k, "label": v[0], "color": v[1]} for k, v in STATES.items()]}

    def save(self, url: str, enabled: bool, agents: bool):
        if self.config:
            try:
                self.config.write_text(json.dumps({"url": url, "enabled": enabled, "agents": agents,
                                                   "hosts": self.counter.hosts}), "utf-8")
                os.chmod(self.config, 0o600)
            except OSError as e:
                raise p.ProtocolError(f"could not save settings: {e}") from e

    def configure(self, url: str | None = None, enabled: bool | None = None,
                  agents: bool | None = None) -> dict:
        with self._lock:
            new_url = self.url if url is None else check_url(url)
            new_enabled = self.enabled if enabled is None else enabled
            new_agents = self.counter.enabled if agents is None else agents
            if new_enabled and not new_url:
                raise p.ProtocolError("enter a status URL first")
            self.save(new_url, new_enabled, new_agents)
            self.url, self.enabled, self.counter.enabled = new_url, new_enabled, new_agents
            self.state, self.error, self._misses, self._pause = None, None, 0, 0.0
            self._text, self._until, self._page, self._seen = None, None, "", set()
            if not (new_enabled or new_agents):
                self._put("")
            return self.status()

    def test(self, state: str) -> dict:
        if state not in STATES:
            raise p.ProtocolError("unknown state")
        with self._lock:
            now = time.monotonic()
            self._put(*STATES[state][2:4])
            self._until = self._pause = now + TEST_HOLD
            self.state = None
            return self.status()

    def _put(self, text: str, mode: str = "hold", then: str = ""):
        self._text = None  # unknown until the sign has taken it
        if text:
            self.sign.alert("{/flash}" + text, mode, then)  # never blink
        else:
            self.sign.end_alert()
        self._text = text

    def _wanted(self, now: float) -> tuple[str, str, str]:
        text, mode, seconds = STATES[self.state or "idle"][2:]
        agents = self.counter.agents
        if agents and self.state != "needs-you":
            count = f"{{green}}{len(agents)} agent{'' if len(agents) == 1 else 's'}"
            if self._page and now < self._next:
                return self._page, "rotate", "{speed:1}" + count  # let it scroll through, even if the agent has moved on
            keys = [(a["name"], a["doing"]) for a in agents]
            self._seen &= set(keys)
            for i in range(1, len(keys) + 1):
                turn = (self._turn + i) % len(keys)
                if agents[turn]["doing"] and keys[turn] not in self._seen:
                    self._seen.add(keys[turn])
                    self._turn, self._page = turn, page(turn + 1, agents[turn])
                    self._next = now + PAGE_BASE + PAGE_PER_CHAR * len(self._page)
                    return self._page, "rotate", "{speed:1}" + count
            self._page = ""
            return count, "hold", ""  # nothing new
        self._page = ""
        return ("", "hold", "") if seconds else (text, mode, "")

    def _update(self, state: str | None, now: float):
        if state != self.state:
            worked = state == "idle" and self.state not in (None, "idle", "done", "error")
            brief = "done" if worked else state if state in ("done", "error") else None
            self._until = None
            if brief:
                _, _, text, mode, seconds = STATES[brief]
                self._put(text, mode)
                self._until = now + seconds
            self.state = state
        if self._until is not None:
            if now < self._until:
                return
            self._until = None
        text, mode, then = self._wanted(now)
        if text != self._text:
            self._put(text, mode, then)

    def step(self, now: float | None = None):
        """One look at the status. Never raises for a missing sign or status page."""
        now = time.monotonic() if now is None else now
        url = self.url if self.enabled else None
        state = problem = None
        if url and now >= self._pause:
            try:
                state = self.fetch(url)
            except Exception as e:  # any bad answer or network fault only means "unknown for now"
                problem = f"can't read the status: {e}"[:300]
        with self._lock:
            if now < self._pause or url != (self.url if self.enabled else None):
                return  # testing, or settings changed while we were waiting
            try:
                if not (self.enabled or self.counter.enabled):
                    if self._until is not None:  # a test has ended
                        self._put("")
                        self._until = None
                    return
                self._misses = self._misses + 1 if problem else 0
                if problem and self._misses < MAX_MISSES:
                    state = self.state  # a short gap; after that, don't leave an old state showing
                self._update(state, now)
                self.error = problem
            except (p.ProtocolError, t.TransportError) as e:
                self.state, self._text, self.error = None, None, str(e)  # try again next time

    def _run(self):
        while not self._stop.wait(TICK):
            try:
                self.step()
            except Exception as e:  # keep going, but never fail silently
                self._text, self.error = None, f"internal error: {e!r}"

    def start(self):
        self.counter.start()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self):
        """Stop and take our alert off the sign."""
        self._stop.set()
        self.counter.close()
        if self._thread:
            self._thread.join(10)
        with self._lock:
            if self._text:
                try:
                    self._put("")
                except (p.ProtocolError, t.TransportError):
                    pass

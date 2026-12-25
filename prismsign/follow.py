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

# state: (label, page colour, sign text, sign mode, seconds shown; 0 = until the state changes)
STATES = {
    "idle": ("Idle", "#6b7280", "", "", 0),
    "thinking": ("Thinking", "#8b5cf6", "{#8000FF}Thinking", "hold", 0),
    "working": ("Working", "#3b82f6", "{#0040FF}Working", "hold", 0),
    "delegating": ("Delegating", "#14b8a6", "{#00C0A0}Delegating", "hold", 0),
    "needs-you": ("Needs you", "#f59e0b", "{#FF8000}Needs you", "flash", 0),
    "done": ("Done", "#22c55e", "{#00FF00}Done", "hold", 4),
    "error": ("Error", "#ef4444", "{#FF0000}Error", "hold", 6),
}
CONFIG = Path.home() / ".prismsign.json"
TICK = 2.0
TEST_HOLD = 5.0
MAX_MISSES = 3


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
    def __init__(self, sign, config: Path | None = None, fetch=fetch_state):
        self.sign, self.config, self.fetch = sign, config, fetch
        self.url, self.enabled = "", False
        self.state = None        # last state handled; None = send the real state again
        self.error = None
        self._shown = False      # one of our alerts is on the sign
        self._until = None       # when a timed alert ends
        self._pause = 0.0        # leave a test on the sign until then
        self._misses = 0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        if config and config.exists():
            try:
                saved = json.loads(config.read_text("utf-8"))
                self.url = check_url(saved["url"])
                self.enabled = saved.get("enabled") is True
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.error = f"could not read {config}: {e}"

    def status(self) -> dict:
        return {"enabled": self.enabled, "url": self.url, "state": self.state, "error": self.error,
                "states": [{"state": k, "label": v[0], "color": v[1]} for k, v in STATES.items()]}

    def configure(self, url: str | None = None, enabled: bool | None = None) -> dict:
        with self._lock:
            new_url = self.url if url is None else check_url(url)
            new_enabled = self.enabled if enabled is None else enabled
            if new_enabled and not new_url:
                raise p.ProtocolError("enter a status URL first")
            if self.config:
                try:
                    self.config.write_text(json.dumps({"url": new_url, "enabled": new_enabled}), "utf-8")
                    os.chmod(self.config, 0o600)
                except OSError as e:
                    raise p.ProtocolError(f"could not save settings: {e}") from e
            self.url, self.enabled = new_url, new_enabled
            self.state, self.error, self._misses, self._pause = None, None, 0, 0.0
            if not self.enabled:
                self._end()
            return self.status()

    def test(self, state: str) -> dict:
        if state not in STATES:
            raise p.ProtocolError("unknown state")
        with self._lock:
            now = time.monotonic()
            self._put(state, now)
            self._until = now + TEST_HOLD if self._shown else None
            self.state, self._pause = None, now + TEST_HOLD
            return self.status()

    def _end(self):
        self.sign.end_alert()
        self._shown, self._until = False, None

    def _put(self, state: str, now: float):
        _, _, text, mode, seconds = STATES[state]
        if not text:
            return self._end()
        self.sign.alert(text, mode)
        self._shown, self._until = True, now + seconds if seconds else None

    def step(self, now: float | None = None):
        """One look at the status. Never raises for a missing sign or status page."""
        with self._lock:
            now = time.monotonic() if now is None else now
            try:
                if self._until is not None and now >= self._until:
                    self._end()
                if not self.enabled or now < self._pause:
                    return
                url = self.url
            except (p.ProtocolError, t.TransportError) as e:
                self.error = str(e)
                return
        try:
            state, problem = self.fetch(url), None
        except Exception as e:  # any bad answer or network fault only means "unknown for now"
            state, problem = None, f"can't read the status: {e}"[:300]
        with self._lock:
            if not self.enabled or url != self.url or now < self._pause:
                return  # settings changed while we were waiting
            try:
                if problem:
                    self.error = problem
                    self._misses += 1
                    if self._misses >= MAX_MISSES:  # don't leave an old state showing
                        self.state = None
                        if self._shown:
                            self._end()
                    return
                self._misses = 0
                if state != self.state:
                    worked = state == "idle" and self.state not in (None, "idle", "done", "error")
                    self._put("done" if worked else state, now)
                    self.state = state
                self.error = None
            except (p.ProtocolError, t.TransportError) as e:
                self.state, self.error = None, str(e)  # try again next time

    def _run(self):
        while not self._stop.wait(TICK):
            self.step()

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self):
        """Stop and take our alert off the sign."""
        self._stop.set()
        if self._thread:
            self._thread.join(10)
        with self._lock:
            if self._shown:
                try:
                    self._end()
                except (p.ProtocolError, t.TransportError):
                    pass
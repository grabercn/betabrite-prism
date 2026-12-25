"""High-level operations, shared by the command line and the web interface."""
from __future__ import annotations

import threading
import time
from datetime import datetime

from prismsign import protocol as p
from prismsign import transport as t


class Sign:
    def __init__(self, connection: str = "auto", baud: int = 9600, framing: str = "8N1",
                 address: str = "00"):
        self.connection, self.baud, self.framing, self.address = connection, baud, framing, address
        self._lock = threading.Lock()

    def _send(self, *bodies: bytes, reply: bool = False) -> dict:
        chunks = p.frame(*bodies, address=self.address)
        answer = b""
        with self._lock:
            link = t.make(self.connection, self.baud, self.framing)
            link.open()
            try:
                for i, chunk in enumerate(chunks):
                    if i:
                        time.sleep(0.1)
                    link.write(chunk)
                if reply:
                    answer = link.read()
            finally:
                link.close()
        # "sent" is all we can claim: we don't get a confirmation of ordinary writes.
        return {"sent": sum(map(len, chunks)), "hex": b"".join(chunks).hex(" "),
                "reply": answer.decode("latin-1")}

    def show(self, messages: list[dict]) -> dict:
        """Store messages and run them in order. Replaces everything on the sign."""
        if not 1 <= len(messages) <= len(p.LABELS):
            raise p.ProtocolError(f"give between 1 and {len(p.LABELS)} messages")
        files = [(p.LABELS[i], p.message_data(m.get("text", ""), m.get("mode", "auto")))
                 for i, m in enumerate(messages)]
        return self._send(
            p.set_memory(*(p.mem_text(label, len(data)) for label, data in files)),
            *(p.write_text(label, data) for label, data in files),
            p.run_sequence("".join(label for label, _ in files)))

    def alert(self, text: str, mode: str = "hold", then: str = "") -> dict:
        """Show a temporary message without erasing the stored ones. `then` stands still after it."""
        tail = p.message_data(then, "hold") * 2 if then else b""  # twice, to stay up longer
        return self._send(p.priority(p.message_data(text, mode) + tail))

    def end_alert(self) -> dict:
        return self._send(p.priority())

    def picture(self, rows: list[str]) -> dict:
        """Show one picture. Replaces everything on the sign."""
        pic = p.write_picture("P", rows)
        text = p.message_data("{pic:P}", "hold")
        return self._send(
            p.set_memory(p.mem_text("A", len(text)), p.mem_picture("P", len(rows), len(rows[0]))),
            pic, p.write_text("A", text), p.run_sequence("A"))

    def clock(self, military: bool = False) -> dict:
        return self._send(*p.set_clock(datetime.now(), military))

    def beep(self) -> dict:
        return self._send(p.beep())

    def reset(self) -> dict:
        return self._send(p.soft_reset())

    def clear(self) -> dict:
        """Erase all stored messages; the sign returns to its demo."""
        return self._send(p.set_memory())

    def query(self) -> dict:
        """Ask for general information. Needs a working return wire."""
        return self._send(p.read_special('"'), reply=True)

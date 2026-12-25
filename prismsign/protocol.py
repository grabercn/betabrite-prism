"""Alpha sign protocol encoder. No I/O here: everything returns bytes.

Codes were cross-checked against traffic logged by the vendor's Prism software.
"""
from __future__ import annotations

import re
from datetime import datetime

NUL, SOH, STX, ETX, EOT, ESC = b"\0", b"\x01", b"\x02", b"\x03", b"\x04", b"\x1b"
WIDTH, HEIGHT = 80, 7

MODES = {
    "rotate": "a", "hold": "b", "flash": "c", "rollup": "e", "rolldown": "f",
    "rollleft": "g", "rollright": "h", "wipeup": "i", "wipedown": "j",
    "wipeleft": "k", "wiperight": "l", "scroll": "m", "auto": "o", "rollin": "p",
    "rollout": "q", "wipein": "r", "wipeout": "s", "compressed": "t",
    "twinkle": "n0", "sparkle": "n1", "snow": "n2", "interlock": "n3",
    "switch": "n4", "spray": "n6", "starburst": "n7",
}
# Built-in animations. The sign draws these itself, so they can't carry text.
ANIMATIONS = {
    "welcome": "n8", "slots": "n9", "newsflash": "nA", "trumpet": "nB",
    "thankyou": "nS", "nosmoking": "nU", "dontdrink": "nV", "fish": "nW",
    "fireworks": "nX", "balloons": "nY", "cherrybomb": "nZ",
}
COLORS = {
    "red": "1", "green": "2", "amber": "3", "dimred": "4", "dimgreen": "5",
    "brown": "6", "orange": "7", "yellow": "8", "rainbow": "9", "rainbow2": "A",
    "mix": "B", "autocolor": "C",
}
FONTS = {
    "5": "1", "5bold": "2", "7": "3", "7bold": "4", "7serif": "5",
    "7boldserif": "6", "7shadow": "7", "7wide": "<", "7widebold": "9",
}
SPEEDS = {str(i): bytes([0x14 + i]) for i in range(1, 6)}
SIMPLE = {
    "nl": b"\r", "page": b"\x0c", "nohold": b"\x09", "time": b"\x13", "date": b"\x0b0",
    "flash": b"\x071", "/flash": b"\x070", "wide": b"\x12", "/wide": b"\x11",
}
LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

TAG = re.compile(r"\{\{|\}\}|\{([^{}]*)\}")


class ProtocolError(ValueError):
    """The request cannot be expressed in the sign's protocol."""


def _literal(text: str) -> bytes:
    text = text.replace("\r\n", "\n").replace("\n", "\r")
    bad = sorted({c for c in text if c != "\r" and not " " <= c <= "~"})
    if bad:
        raise ProtocolError(f"unsupported characters: {' '.join(map(repr, bad))} (plain ASCII only)")
    return text.encode("ascii")


def _tag(name: str) -> bytes:
    key = name.strip().lower()
    if key in SIMPLE:
        return SIMPLE[key]
    if key in COLORS:
        return b"\x1c" + COLORS[key].encode()
    if re.fullmatch(r"#[0-9a-f]{6}", key):
        return b"\x1cZ" + key[1:].upper().encode()
    kind, _, value = name.strip().partition(":")
    kind = kind.lower()
    if kind == "font" and value.lower() in FONTS:
        return b"\x1a" + FONTS[value.lower()].encode()
    if kind == "speed" and value in SPEEDS:
        return SPEEDS[value]
    if kind == "pic" and len(value) == 1 and value in LABELS:
        return b"\x14" + value.encode()
    raise ProtocolError(f"unknown tag {{{name}}} (write {{{{ for a literal brace)")


def markup(text: str) -> bytes:
    """Convert ``{red}Hi {time}`` style markup into sign control codes."""
    out, pos = b"", 0
    for m in TAG.finditer(text):
        out += _literal(text[pos:m.start()])
        out += m.group()[:1].encode() if m.group(1) is None else _tag(m.group(1))
        pos = m.end()
    return out + _literal(text[pos:])


def checksum(body: bytes) -> bytes:
    """Four hex digits: 16-bit sum of everything from STX through ETX."""
    return b"%04X" % (sum(STX + body + ETX) & 0xFFFF)


def frame(*bodies: bytes, address: str = "00") -> list[bytes]:
    """Wrap command bodies in one transmission addressed to all sign types.

    Returned as chunks. The sender pauses 100 ms between chunks, because the
    protocol wants a gap after each STX when commands are nested.
    """
    if not bodies:
        raise ProtocolError("nothing to send")
    if not re.fullmatch(r"[0-9A-Fa-f?]{2}", address):
        raise ProtocolError("address must be two hex digits (? is a wildcard)")
    chunks, head = [], NUL * 5 + SOH + b"Z" + address.encode()
    for body in bodies:
        chunks.append(head + STX)
        head = body + ETX + checksum(body)
    chunks.append(head + EOT)
    return chunks


def _label(label: str) -> bytes:
    if len(label) != 1 or label not in LABELS:
        raise ProtocolError("file label must be a single letter A-Z or a-z")
    return label.encode()


def mode_field(mode: str) -> bytes:
    code = MODES.get(mode) or ANIMATIONS.get(mode)
    if code is None:
        raise ProtocolError(f"unknown mode {mode!r}")
    return ESC + b"0" + code.encode()


def message_data(text: str, mode: str = "auto") -> bytes:
    if mode in ANIMATIONS:
        # Any text has to follow the animation in a mode of its own.
        return mode_field(mode) + (mode_field("auto") + markup(text) if text else b"")
    if not text:
        raise ProtocolError("message is empty")
    return mode_field(mode) + markup(text)


def write_text(label: str, data: bytes) -> bytes:
    return b"A" + _label(label) + data


MAX_ALERT = 125  # a real sign ignores longer ones and sets its error flag


def priority(data: bytes = b"") -> bytes:
    """Temporary message shown over everything else. Empty data removes it."""
    if len(data) > MAX_ALERT:
        raise ProtocolError(f"alerts can be at most {MAX_ALERT} bytes, this is {len(data)}")
    return b"A0" + data


def write_picture(label: str, rows: list[str]) -> bytes:
    if not 1 <= len(rows) <= HEIGHT or not 1 <= len(rows[0]) <= WIDTH:
        raise ProtocolError(f"picture must be at most {WIDTH}x{HEIGHT}")
    if any(len(r) != len(rows[0]) or not re.fullmatch("[0-8]+", r) for r in rows):
        raise ProtocolError("picture rows must be equal length, using digits 0-8")
    grid = b"".join(r.encode() + b"\r" for r in rows)
    return b"I" + _label(label) + b"%02X%02X" % (len(rows), len(rows[0])) + grid


def mem_text(label: str, size: int) -> bytes:
    if not 1 <= size <= 0xFFFF:
        raise ProtocolError("invalid text file size")
    return _label(label) + b"AL%04XFF00" % size


def mem_picture(label: str, rows: int, cols: int) -> bytes:
    return _label(label) + b"DL%02X%02X4000" % (rows, cols)


def set_memory(*entries: bytes) -> bytes:
    """Repartition memory. This ERASES every stored message; no entries clears it."""
    return b"E$" + b"".join(entries)


def run_sequence(labels: str) -> bytes:
    if not 1 <= len(labels) <= 128:
        raise ProtocolError("run sequence needs 1 to 128 files")
    return b"E.TU" + b"".join(_label(c) for c in labels)


def set_clock(when: datetime, military: bool = False) -> list[bytes]:
    return [
        b"E " + when.strftime("%H%M").encode(),
        b"E;" + when.strftime("%m%d%y").encode(),
        b"E&%d" % (when.isoweekday() % 7 + 1),  # 1 = Sunday
        b"E'" + (b"M" if military else b"S"),
    ]


def beep() -> bytes:
    return b"E(0"


def soft_reset() -> bytes:
    return b"E,"


def read_special(code: str) -> bytes:
    return b"F" + code.encode("ascii")

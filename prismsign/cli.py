"""Command line entry point."""
from __future__ import annotations

import argparse
import sys
import threading
import webbrowser

from prismsign import __version__
from prismsign import protocol as p
from prismsign import transport as t
from prismsign.sign import Sign


def parser() -> argparse.ArgumentParser:
    a = argparse.ArgumentParser(prog="prismsign", description="Control a BetaBrite Prism LED sign. "
                                "With no command, opens the web interface.")
    a.add_argument("--version", action="version", version=__version__)
    a.add_argument("-c", "--connection", default="auto",
                   help="COM3, /dev/ttyUSB0, tcp://host:port, pl2303, usb, dry-run (default: auto)")
    a.add_argument("--baud", type=int, default=9600)
    a.add_argument("--framing", choices=("8N1", "7E2"), default="8N1")
    a.add_argument("--address", default="00", help="sign address (00 = every sign)")
    sub = a.add_subparsers(dest="cmd")
    sub.add_parser("ports", help="list available connections")
    modes = [*p.MODES, *p.ANIMATIONS]
    s = sub.add_parser("show", help="store and run messages (replaces what's on the sign)")
    s.add_argument("text", nargs="+")
    s.add_argument("-m", "--mode", choices=modes, default="auto")
    s = sub.add_parser("alert", help="temporary message; keeps stored ones")
    s.add_argument("text")
    s.add_argument("-m", "--mode", choices=modes, default="hold")
    sub.add_parser("end-alert", help="remove the temporary message")
    s = sub.add_parser("clock", help="set the sign's clock from this computer")
    s.add_argument("--24h", dest="military", action="store_true")
    for name, text in (("beep", "make the sign beep"), ("reset", "restart; keeps messages"),
                       ("query", "ask the sign for its details")):
        sub.add_parser(name, help=text)
    s = sub.add_parser("clear", help="erase all stored messages")
    s.add_argument("--yes", action="store_true", required=True, help="confirm erasing")
    s = sub.add_parser("web", help="start the web interface")
    s.add_argument("--host", default="127.0.0.1", help="0.0.0.0 allows other devices (uses a token)")
    s.add_argument("--port", type=int, default=8080)
    s.add_argument("--token", help="access token (generated when needed)")
    s.add_argument("--no-browser", action="store_true")
    return a


def serve(sign: Sign, host="127.0.0.1", port=8080, token=None, browser=True) -> int:
    from prismsign.web import make_server
    try:
        server = make_server(sign, host, port, token)
    except OSError as e:
        print(f"error: cannot listen on {host}:{port}: {e}", file=sys.stderr)
        return 1
    shown = "localhost" if host == "0.0.0.0" else host
    url = f"http://{shown}:{server.server_port}/" + (f"#token={server.token}" if server.token else "")
    print(f"Web interface: {url}\nPress Ctrl+C to stop.", flush=True)
    if host == "0.0.0.0":
        print("From another device, replace 'localhost' with this computer's IP address.", flush=True)
    if browser:
        threading.Timer(0.5, webbrowser.open, (url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    sign = Sign(a.connection, a.baud, a.framing, a.address)
    if a.cmd is None:
        return serve(sign)
    if a.cmd == "web":
        return serve(sign, a.host, a.port, a.token, not a.no_browser)
    try:
        if a.cmd == "ports":
            for c in t.list_connections():
                print(f"{c['connection']:<16}{c['usb'] or '':<12}{c['description']}")
            return 0
        if a.cmd == "show":
            result = sign.show([{"text": x, "mode": a.mode} for x in a.text])
        elif a.cmd == "alert":
            result = sign.alert(a.text, a.mode)
        elif a.cmd == "clock":
            result = sign.clock(a.military)
        else:
            result = getattr(sign, a.cmd.replace("-", "_"))()
    except (p.ProtocolError, t.TransportError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.connection == "dry-run":
        print(f"Test mode, nothing sent. {result['sent']} bytes:\n{result['hex']}")
        return 0
    print(f"Sent {result['sent']} bytes. Check the sign: it doesn't confirm messages.")
    if a.cmd == "query":
        print("Reply:", repr(result["reply"]) if result["reply"] else "none")
        return 0 if result["reply"] else 2
    return 0

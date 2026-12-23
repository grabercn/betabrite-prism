import json
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from unittest import mock

from prismsign import protocol as p
from prismsign import transport as t
from prismsign.cli import main
from prismsign.sign import Sign
from prismsign.web import make_server


class Protocol(unittest.TestCase):
    def test_checksums_match_vendor_log(self):
        # Pairs recorded by the vendor's own Prism software.
        for body, expected in ((b"E$AAL03E6FF00", b"0306"), (b"E 0345", b"0136"),
                               (b"E'S", b"00C4"), (b"E;032722", b"01B5"), (b"E.TUA", b"0162")):
            self.assertEqual(p.checksum(body), expected)

    def test_builders_match_vendor_log(self):
        self.assertEqual(p.set_memory(p.mem_text("A", 0x3E6)), b"E$AAL03E6FF00")
        self.assertEqual(p.run_sequence("A"), b"E.TUA")
        clock = p.set_clock(datetime(2022, 3, 27, 3, 45))
        self.assertEqual(clock, [b"E 0345", b"E;032722", b"E&1", b"E'S"])

    def test_frame(self):
        self.assertEqual(b"".join(p.frame(b"E'S", b"E.TUA")),
                         b"\0\0\0\0\0\x01Z00\x02E'S\x0300C4\x02E.TUA\x030162\x04")
        self.assertTrue(all(c.endswith(p.STX) for c in p.frame(b"a", b"b")[:-1]))
        for bad in ("0", "GG", "000"):
            with self.assertRaises(p.ProtocolError):
                p.frame(b"x", address=bad)

    def test_markup(self):
        self.assertEqual(p.markup("{red}Hi{nl}{#ff0000}{speed:3}{font:7}{time}"),
                         b"\x1c1Hi\r\x1cZFF0000\x17\x1a3\x13")
        self.assertEqual(p.markup("{{x}}\n"), b"{x}\r")
        for bad in ("{nope}", "café", "\x04", "{speed:9}", "{pic:0}"):
            with self.assertRaises(p.ProtocolError):
                p.markup(bad)

    def test_modes(self):
        self.assertEqual(p.message_data("A", "hold"), b"\x1b0bA")
        self.assertEqual(p.message_data("", "fish"), b"\x1b0nW")
        self.assertEqual(p.message_data("A", "fish"), b"\x1b0nW\x1b0oA")
        with self.assertRaises(p.ProtocolError):
            p.message_data("", "hold")

    def test_picture(self):
        self.assertEqual(p.write_picture("P", ["01", "20"]), b"IP020201\r20\r")
        for bad in ([], [""], ["9"], ["1", "11"], ["1"] * 8, ["1" * 81]):
            with self.assertRaises((p.ProtocolError, IndexError)):
                p.write_picture("P", bad)


class Transport(unittest.TestCase):
    def test_auto_never_guesses(self):
        one = {"connection": "COM3", "usb": "067B:2303"}
        for ports, ok in (([one], True), ([one, one], False), ([], False),
                          ([{"connection": "COM1", "usb": None}], False)):
            with mock.patch.object(t, "list_serial", return_value=ports):
                if ok:
                    self.assertEqual(t.auto_connection(), "COM3")
                else:
                    self.assertRaises(t.TransportError, t.auto_connection)

    def test_make(self):
        self.assertEqual(t.make("tcp://host").port, 3001)
        self.assertEqual(t.make("tcp://host:99").port, 99)
        with self.assertRaises(t.TransportError):
            t.make("tcp://:99")

    def test_loopback_pty_or_socket(self):
        import socket
        listener = socket.create_server(("127.0.0.1", 0))
        got = []

        def accept():
            conn, _ = listener.accept()
            with conn:
                while chunk := conn.recv(4096):
                    got.append(chunk)
        worker = threading.Thread(target=accept)
        worker.start()
        result = Sign(f"tcp://127.0.0.1:{listener.getsockname()[1]}").alert("Hi")
        worker.join(5)
        listener.close()
        self.assertEqual(b"".join(got).hex(" "), result["hex"])


class Web(unittest.TestCase):
    def start(self, **kw):
        server = make_server(Sign("dry-run"), port=0, **kw)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def call(self, server, path, body=None, **headers):
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", body, headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_actions(self):
        s = self.start()
        self.assertEqual(self.call(s, "/")[0], 200)
        self.assertEqual(self.call(s, "/api/info")[0], 200)
        for path, body in (("show", {"messages": [{"text": "A"}, {"text": "B", "mode": "hold"}]}),
                           ("alert", {"text": "x"}), ("end-alert", {}), ("clock", {}), ("beep", {}),
                           ("reset", {}), ("clear", {}), ("query", {}),
                           ("picture", {"rows": ["0" * 80] * 7})):
            self.assertEqual(self.call(s, "/api/" + path, body)[0], 200, path)

    def test_bad_input(self):
        s = self.start()
        for path, body, code in (("show", {}, 400), ("show", {"messages": [{"text": 5}]}, 400),
                                 ("alert", {"text": ""}, 400), ("picture", {"rows": []}, 400),
                                 ("alert", b"nope", 400), ("alert", [1], 400), ("nope", {}, 404),
                                 ("connection", {"connection": "/etc/passwd"}, 400),
                                 ("alert", b"x" * 70000, 413)):
            self.assertEqual(self.call(s, "/api/" + path, body)[0], code, (path, code))

    def test_blocks_other_websites(self):
        s = self.start()
        self.assertEqual(self.call(s, "/api/info", Host="evil.example")[0], 403)
        self.assertEqual(self.call(s, "/api/beep", {}, **{"Content-Type": "text/plain"})[0], 415)

    def test_token(self):
        s = self.start(token="secret")
        self.assertEqual(self.call(s, "/api/info")[0], 401)
        self.assertEqual(self.call(s, "/api/info", **{"X-Prism-Token": "secret"})[0], 200)
        public = make_server(Sign("dry-run"), "0.0.0.0", 0)
        self.addCleanup(public.server_close)
        self.assertTrue(public.token)


class Cli(unittest.TestCase):
    def test_commands(self):
        with mock.patch("builtins.print"):
            for args in (["show", "a", "b"], ["alert", "x"], ["end-alert"], ["clock", "--24h"],
                         ["beep"], ["reset"], ["clear", "--yes"], ["query"]):
                self.assertEqual(main(["-c", "dry-run", *args]), 0, args)
            self.assertEqual(main(["-c", "dry-run", "alert", "{bad}"]), 1)


if __name__ == "__main__":
    unittest.main()

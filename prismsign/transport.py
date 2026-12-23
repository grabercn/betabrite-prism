"""Ways of getting bytes to a sign. Each has open(), write(), read(), close()."""
from __future__ import annotations

import socket
import time


class TransportError(RuntimeError):
    """The connection could not be opened or used."""


def _check_framing(framing: str) -> str:
    if framing not in ("8N1", "7E2"):
        raise TransportError("framing must be 8N1 or 7E2")
    return framing


class SerialTransport:
    """Any COM port / tty, through the operating system's driver."""

    def __init__(self, port: str, baud: int = 9600, framing: str = "8N1"):
        self.port, self.baud, self.framing, self.dev = port, baud, _check_framing(framing), None

    def open(self):
        import serial
        try:
            self.dev = serial.Serial(
                self.port, self.baud, bytesize=int(self.framing[0]),
                parity=self.framing[1], stopbits=int(self.framing[2]),
                timeout=0.5, write_timeout=10)
        except (serial.SerialException, ValueError, OSError) as e:
            raise TransportError(f"cannot open {self.port}: {e}") from e

    def write(self, data: bytes):
        import serial
        try:
            self.dev.write(data)
            self.dev.flush()
        except (serial.SerialException, OSError) as e:
            raise TransportError(f"write to {self.port} failed: {e}") from e
        time.sleep(min(len(data) * 11 / self.baud, 0.2))  # let the adapter's buffer drain

    def read(self) -> bytes:
        import serial
        try:
            return self.dev.read(4096)
        except (serial.SerialException, OSError) as e:
            raise TransportError(f"read from {self.port} failed: {e}") from e

    def close(self):
        if self.dev:
            self.dev.close()


class TcpTransport:
    """A serial-to-Ethernet adapter in raw TCP mode."""

    def __init__(self, host: str, port: int = 3001):
        self.host, self.port, self.sock = host, port, None

    def open(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=5)
            self.sock.settimeout(0.5)
        except OSError as e:
            raise TransportError(f"cannot connect to {self.host}:{self.port}: {e}") from e

    def write(self, data: bytes):
        try:
            self.sock.sendall(data)
        except OSError as e:
            raise TransportError(f"network write failed: {e}") from e

    def read(self) -> bytes:
        try:
            return self.sock.recv(4096)
        except OSError:
            return b""

    def close(self):
        if self.sock:
            self.sock.close()


class _UsbTransport:
    VID = PID = 0
    dev = None

    def _claim(self):
        self.dev = _find(self.VID, self.PID)
        if self.dev is None:
            raise TransportError(f"USB device {self.VID:04X}:{self.PID:04X} not found")
        try:
            if self.dev.is_kernel_driver_active(0):  # Linux: take it from the kernel driver
                self.dev.detach_kernel_driver(0)
        except NotImplementedError:
            pass
        self.dev.set_configuration()

    def close(self):
        if self.dev is not None:
            _usb().util.dispose_resources(self.dev)
            self.dev = None


class PL2303Transport(_UsbTransport):
    """Drives a PL2303 HX/TA chip over USB, without Prolific's driver.

    On Windows the adapter must be bound to WinUSB first (see docs).
    """
    VID, PID = 0x067B, 0x2303
    _INIT = (0x8484, (0x0404, 0), 0x8484, 0x8383, 0x8484, (0x0404, 1), 0x8484, 0x8383,
             (0, 1), (1, 0), (2, 0x44), (8, 0), (9, 0))

    def __init__(self, baud: int = 9600, framing: str = "8N1"):
        self.baud, self.framing = baud, _check_framing(framing)

    def open(self):
        usb = _usb()
        try:
            self._claim()
            for step in self._INIT:
                if isinstance(step, int):
                    self.dev.ctrl_transfer(0xC0, 1, step, 0, 1, 1000)
                else:
                    self.dev.ctrl_transfer(0x40, 1, step[0], step[1], None, 1000)
            line = bytes([0, 0, 8]) if self.framing == "8N1" else bytes([2, 2, 7])
            self.dev.ctrl_transfer(0x21, 0x20, 0, 0, self.baud.to_bytes(4, "little") + line, 1000)
            self.dev.ctrl_transfer(0x40, 1, 0, 0, None, 1000)     # no flow control
            self.dev.ctrl_transfer(0x21, 0x22, 3, 0, None, 1000)  # DTR + RTS on
        except (usb.core.USBError, NotImplementedError) as e:
            self.close()
            raise TransportError(f"cannot control the PL2303 directly: {e}. On Windows it "
                                 "must use the WinUSB driver.") from e

    def write(self, data: bytes):
        try:
            self.dev.write(0x02, data, 10000)
        except _usb().core.USBError as e:
            raise TransportError(f"USB write failed: {e}") from e
        time.sleep(len(data) * 11 / self.baud)

    def read(self) -> bytes:
        try:
            return bytes(self.dev.read(0x83, 64, 500))
        except _usb().core.USBError:
            return b""


class SignUsbTransport(_UsbTransport):
    """Signs with their own USB port (IDs from the vendor's driver file)."""
    VID, PID = 0x8765, 0x1234

    def __init__(self):
        self.ep_out = self.ep_in = None

    def open(self):
        usb = _usb()
        try:
            self._claim()
            intf = self.dev.get_active_configuration()[(0, 0)]
        except (usb.core.USBError, NotImplementedError) as e:
            self.close()
            raise TransportError(f"cannot open the USB sign: {e}") from e
        for ep in intf:
            if usb.util.endpoint_type(ep.bmAttributes) != usb.util.ENDPOINT_TYPE_BULK:
                continue
            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT:
                self.ep_out = self.ep_out or ep
            else:
                self.ep_in = self.ep_in or ep
        if self.ep_out is None:
            self.close()
            raise TransportError("the USB sign has no bulk output endpoint")

    def write(self, data: bytes):
        try:
            self.ep_out.write(data, 10000)
        except _usb().core.USBError as e:
            raise TransportError(f"USB write failed: {e}") from e

    def read(self) -> bytes:
        try:
            return bytes(self.ep_in.read(64, 500)) if self.ep_in else b""
        except _usb().core.USBError:
            return b""


class DryRunTransport:
    """Sends nothing."""

    def open(self):
        pass

    def write(self, data: bytes):
        pass

    def read(self) -> bytes:
        return b""

    def close(self):
        pass


def _usb():
    try:
        import usb
        import usb.core
        import usb.util
        return usb
    except ImportError as e:
        raise TransportError("direct USB needs: pip install pyusb libusb-package") from e


def _find(vid: int, pid: int):
    usb = _usb()
    backend = None
    try:
        import libusb_package
        backend = libusb_package.get_libusb1_backend()
    except ImportError:
        pass
    try:
        return usb.core.find(idVendor=vid, idProduct=pid, backend=backend)
    except usb.core.NoBackendError as e:
        raise TransportError("libusb is not available: pip install libusb-package") from e


def list_serial() -> list[dict]:
    from serial.tools import list_ports
    return [{"connection": p.device, "description": p.description or p.device,
             "usb": f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None else None}
            for p in sorted(list_ports.comports())]


def list_connections() -> list[dict]:
    found = list_serial()
    for cls, name, text in ((PL2303Transport, "pl2303", "PL2303 adapter, direct USB"),
                            (SignUsbTransport, "usb", "Sign's own USB port")):
        try:
            if _find(cls.VID, cls.PID) is not None:
                found.append({"connection": name, "description": text,
                              "usb": f"{cls.VID:04X}:{cls.PID:04X}"})
        except TransportError:
            break
    found.append({"connection": "dry-run", "description": "Test mode, sends nothing", "usb": None})
    return found


def auto_connection() -> str:
    """Pick the only USB serial adapter. Never guess between several."""
    ports = [p["connection"] for p in list_serial() if p["usb"]]
    if len(ports) == 1:
        return ports[0]
    if ports:
        raise TransportError("several USB serial ports found; choose one: " + ", ".join(ports))
    raise TransportError("no USB serial adapter found; choose a connection")


def make(connection: str, baud: int = 9600, framing: str = "8N1"):
    if connection == "auto":
        connection = auto_connection()
    if connection == "dry-run":
        return DryRunTransport()
    if connection == "pl2303":
        return PL2303Transport(baud, framing)
    if connection == "usb":
        return SignUsbTransport()
    if connection.startswith("tcp://"):
        host, _, port = connection[6:].partition(":")
        if not host or (port and not port.isdigit()):
            raise TransportError("use tcp://host:port")
        return TcpTransport(host, int(port or 3001))
    return SerialTransport(connection, baud, framing)

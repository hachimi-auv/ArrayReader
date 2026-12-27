"ZH: 字节传输。  仅当用户明确选择串行端口时才打开串行端口。\n\nEN: Byte transports.  Serial ports only open when the user explicitly chooses one."
from __future__ import annotations

import time


class TransportError(Exception):
    pass


class Transport:
    kind = "abstract"

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def read(self) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def is_open(self) -> bool:
        raise NotImplementedError


class SimTransport(Transport):
    "ZH: 进程内环回 VirtualBoard 端口。  没有触及操作系统端口。\n\nEN: In-process loopback to a VirtualBoard port.  No OS port is touched."
    kind = "sim"

    def __init__(self, board, port_index: int):
        self.board = board
        self.port_index = port_index
        self._open = True

    def write(self, data: bytes) -> None:
        if not self._open:
            raise TransportError("simulated port is closed")
        self.board.feed(self.port_index, data)

    def read(self) -> bytes:
        if not self._open:
            return b""
        return self.board.take_output(self.port_index)

    def close(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open


class SerialTransport(Transport):
    kind = "serial"

    def __init__(self, device: str, baudrate: int = 115200):
        self.device = device
        self.baudrate = int(baudrate)
        self._ser = None

    def open(self):
        import serial  # pyserial | ZH: pyserial 串口库
        self._ser = serial.Serial(self.device, self.baudrate, timeout=0, write_timeout=1,
                                  bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                                  stopbits=serial.STOPBITS_ONE)
        try:
            self._ser.reset_input_buffer()
        except Exception:
            pass
        return self

    def write(self, data: bytes) -> None:
        if self._ser is None:
            raise TransportError("serial port not open")
        self._ser.write(data)

    def read(self) -> bytes:
        if self._ser is None:
            return b""
        try:
            n = self._ser.in_waiting
            if n:
                return self._ser.read(n)
        except Exception:
            # Do not swallow a removed-device error: close the transport and let | ZH: 不要吞下移除设备错误：关闭传输并让
            # the engine discard the port, session and stale state immediately. | ZH: 引擎立即丢弃端口、会话和陈旧状态。
            self.close()
            raise
        return b""

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    def is_open(self) -> bool:
        return self._ser is not None and getattr(self._ser, "is_open", False)


def list_serial_ports():
    "ZH: 仅返回描述符；从不打开任何端口。  缺少 pyserial -> []。\n\nEN: Return descriptors only; never opens any port.  Missing pyserial -> []."
    try:
        from serial.tools import list_ports
        out = []
        for p in list_ports.comports():
            out.append({"device": p.device, "description": p.description or "",
                        "hwid": p.hwid or "", "vid": p.vid, "pid": p.pid,
                        "serial_number": p.serial_number or ""})
        return out
    except Exception:
        return []

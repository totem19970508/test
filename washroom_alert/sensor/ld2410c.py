# HLK-LD2410C 24 GHz radar driver for MicroPython (ESP32 or RP2040).
# Based on ld2410c_test.py. Copy this file to the sensor board next to main.py.

import time
import struct

CMD_HDR, CMD_TAIL = b"\xFD\xFC\xFB\xFA", b"\x04\x03\x02\x01"
RPT_HDR, RPT_TAIL = b"\xF4\xF3\xF2\xF1", b"\xF8\xF7\xF6\xF5"

EMPTY, MOVING, STILL, MOVING_STILL = 0, 1, 2, 3
STATE_NAMES = {0: "EMPTY", 1: "MOVING", 2: "STILL", 3: "MOVING+STILL"}


def parse_report(p):
    """Decode a report frame payload into a dict, or None if it is not valid."""
    if len(p) < 11 or p[1] != 0xAA:
        return None
    return {
        "state": p[2],
        "mov_cm": p[3] | (p[4] << 8), "mov_e": p[5],
        "still_cm": p[6] | (p[7] << 8), "still_e": p[8],
        "det_cm": p[9] | (p[10] << 8),
    }


class LD2410C:
    def __init__(self, uart):
        self.uart = uart
        self._buf = b""
        self.last = None          # latest decoded report
        self.last_ms = None       # time.ticks_ms() of latest report

    def _read_frames(self):
        """Pull bytes from the UART and return a list of ('ack'|'report', payload)."""
        n = self.uart.any()
        if n:
            data = self.uart.read(n)
            if data:
                self._buf += data
        frames = []
        buf = self._buf
        while True:
            i_c, i_r = buf.find(CMD_HDR), buf.find(RPT_HDR)
            idx = [i for i in (i_c, i_r) if i >= 0]
            if not idx:
                buf = buf[-3:]                # keep partial header bytes
                break
            buf = buf[min(idx):]
            if len(buf) < 6:
                break
            length = buf[4] | (buf[5] << 8)
            if length > 256:                  # garbage, resync
                buf = buf[1:]
                continue
            total = 10 + length
            if len(buf) < total:
                break
            kind = "ack" if buf[:4] == CMD_HDR else "report"
            tail = CMD_TAIL if kind == "ack" else RPT_TAIL
            if buf[6 + length:total] == tail:
                frames.append((kind, buf[6:6 + length]))
                buf = buf[total:]
            else:
                buf = buf[1:]
        self._buf = buf
        return frames

    def _keep_report(self, p):
        r = parse_report(p)
        if r:
            self.last = r
            self.last_ms = time.ticks_ms()
            return True
        return False

    def poll(self):
        """Read waiting data. Returns True if at least one new report arrived."""
        got = False
        for kind, p in self._read_frames():
            if kind == "report" and self._keep_report(p):
                got = True
        return got

    def alive(self, timeout_ms=2000):
        """True if a report arrived within timeout_ms."""
        return (self.last_ms is not None
                and time.ticks_diff(time.ticks_ms(), self.last_ms) < timeout_ms)

    # ---- configuration commands ----

    def send_cmd(self, cmd, value=b"", timeout_ms=1000):
        """Send a command frame and return the ACK payload, or None."""
        data = struct.pack("<H", cmd) + value
        self.uart.write(CMD_HDR + struct.pack("<H", len(data)) + data + CMD_TAIL)
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
            for kind, p in self._read_frames():
                if kind == "report":
                    self._keep_report(p)
                elif len(p) >= 4 and (p[0] | (p[1] << 8)) == (cmd | 0x0100):
                    return p
            time.sleep_ms(5)
        return None

    @staticmethod
    def _ok(p):
        return p is not None and p[2] == 0 and p[3] == 0

    def enter_config(self):
        return self._ok(self.send_cmd(0x00FF, b"\x01\x00"))

    def exit_config(self):
        return self._ok(self.send_cmd(0x00FE))

    def read_firmware(self):
        p = self.send_cmd(0x00A0)
        if not self._ok(p) or len(p) < 12:
            return None
        minor = struct.unpack("<I", p[8:12])[0]
        return "V%d.%02d.%08X" % (p[7], p[6], minor)

    def read_params(self):
        p = self.send_cmd(0x0061)
        if not self._ok(p) or len(p) < 28 or p[4] != 0xAA:
            return None
        return {
            "max_gate": p[5],
            "max_moving_gate": p[6],
            "max_still_gate": p[7],
            "moving_sens": list(p[8:17]),
            "still_sens": list(p[17:26]),
            "no_one_s": p[26] | (p[27] << 8),
        }

    def set_engineering(self, on):
        return self._ok(self.send_cmd(0x0062 if on else 0x0063))

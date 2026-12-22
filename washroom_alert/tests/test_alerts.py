# PC tests for console/alerts.py and the LD2410C frame parser.
# Run from the washroom_alert folder:  python3 -m unittest discover tests

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "console"))

from alerts import (Monitor, EMPTY, OCCUPIED, LONG_STAY, NO_MOTION,  # noqa: E402
                    OFFLINE, FAULT)

S = 1000          # one second in ms
MIN = 60 * S


def msg(room, st, ok=1, sys_id="WASH"):
    return {"sys": sys_id, "room": room, "seq": 0, "ok": ok, "st": st,
            "me": 0, "se": 0, "md": 0, "sd": 0}


class Sim:
    """Drives a Monitor with heartbeats every second, like the real sensors."""

    def __init__(self, **kw):
        cfg = dict(room_ids=[1, 2], system_id="WASH", long_stay_s=20 * 60,
                   no_motion_s=5 * 60, empty_confirm_s=10, offline_s=10,
                   renotify_s=5 * 60)
        cfg.update(kw)
        self.m = Monitor(**cfg)
        self.now = 0
        self.state = {1: 0, 2: 0}

    def run(self, ms):
        end = self.now + ms
        while self.now < end:
            self.now += S
            for r, st in self.state.items():
                if st is not None:
                    self.m.on_message(msg(r, st), self.now)
        return self.m.evaluate(self.now)


class TestMonitor(unittest.TestCase):
    def test_empty_rooms(self):
        s = Sim()
        st, buzz = s.run(30 * S)
        self.assertEqual(st, {1: EMPTY, 2: EMPTY})
        self.assertFalse(buzz)

    def test_occupied_with_motion_no_alert(self):
        s = Sim()
        s.state[1] = 1
        st, buzz = s.run(10 * MIN)
        self.assertEqual(st[1], OCCUPIED)
        self.assertFalse(buzz)

    def test_no_motion_alert(self):
        s = Sim()
        s.state[1] = 1
        s.run(30 * S)
        s.state[1] = 2                     # still only
        st, buzz = s.run(5 * MIN - 2 * S)
        self.assertEqual(st[1], OCCUPIED)
        st, buzz = s.run(3 * S)
        self.assertEqual(st[1], NO_MOTION)
        self.assertTrue(buzz)
        s.state[1] = 3                     # moves again -> clears
        st, buzz = s.run(S)
        self.assertEqual(st[1], OCCUPIED)
        self.assertFalse(buzz)

    def test_long_stay_alert(self):
        s = Sim()
        s.state[2] = 1
        st, _ = s.run(20 * MIN - 2 * S)
        self.assertEqual(st[2], OCCUPIED)
        st, buzz = s.run(3 * S)
        self.assertEqual(st[2], LONG_STAY)
        self.assertTrue(buzz)
        self.assertEqual(st[1], EMPTY)

    def test_short_dropout_does_not_reset_visit(self):
        s = Sim()
        s.state[1] = 1
        s.run(19 * MIN)
        s.state[1] = 0
        s.run(5 * S)                       # brief false "empty"
        s.state[1] = 1
        st, buzz = s.run(MIN)
        self.assertEqual(st[1], LONG_STAY)

    def test_leaving_clears_alert(self):
        s = Sim()
        s.state[1] = 1
        s.run(21 * MIN)
        s.state[1] = 0
        st, buzz = s.run(9 * S)
        self.assertEqual(st[1], LONG_STAY)   # not yet confirmed empty
        st, buzz = s.run(3 * S)
        self.assertEqual(st[1], EMPTY)
        self.assertFalse(buzz)
        s.state[1] = 1                        # next visit starts a fresh timer
        st, buzz = s.run(MIN)
        self.assertEqual(st[1], OCCUPIED)

    def test_acknowledge_and_renotify(self):
        s = Sim()
        s.state[1] = 1
        s.run(21 * MIN)
        s.m.acknowledge(s.now)
        st, buzz = s.run(4 * MIN)
        self.assertEqual(st[1], LONG_STAY)
        self.assertFalse(buzz)               # silenced
        st, buzz = s.run(2 * MIN)
        self.assertTrue(buzz)                # sounds again after 5 min

    def test_new_alert_after_ack_still_buzzes(self):
        s = Sim()
        s.state[1] = 1
        s.run(21 * MIN)
        s.m.acknowledge(s.now)
        s.state[1] = 2                       # now stops moving
        st, buzz = s.run(5 * MIN + S)
        self.assertEqual(st[1], NO_MOTION)
        self.assertTrue(buzz)

    def test_offline(self):
        s = Sim()
        s.state[2] = None                    # sensor 2 never sends
        st, buzz = s.run(11 * S)
        self.assertEqual(st[2], OFFLINE)
        self.assertFalse(buzz)               # offline buzzer is off by default
        s2 = Sim(offline_buzzer=True)
        s2.state[2] = None
        st, buzz = s2.run(11 * S)
        self.assertTrue(buzz)

    def test_radar_fault(self):
        s = Sim()
        s.run(5 * S)
        s.m.on_message(msg(1, 0, ok=0), s.now)
        st, _ = s.m.evaluate(s.now)
        self.assertEqual(st[1], FAULT)

    def test_ignores_other_systems_and_rooms(self):
        m = Monitor([1, 2], "WASH", 1200, 300)
        self.assertFalse(m.on_message(msg(1, 1, sys_id="OTHER"), 1000))
        self.assertFalse(m.on_message(msg(3, 1), 1000))
        self.assertFalse(m.on_message("junk", 1000))
        st, _ = m.evaluate(1000)
        self.assertEqual(st[1], EMPTY)


class TestParser(unittest.TestCase):
    def test_parse_report(self):
        # parse_report uses no MicroPython-only functions, so it runs on a PC.
        sys.path.insert(0, os.path.join(HERE, "..", "sensor"))
        from ld2410c import parse_report
        p = bytes([0x02, 0xAA, 0x03, 0x78, 0x00, 0x32, 0x96, 0x00, 0x50, 0x96, 0x00, 0x55, 0x00])
        r = parse_report(p)
        self.assertEqual(r["state"], 3)
        self.assertEqual(r["mov_cm"], 120)
        self.assertEqual(r["mov_e"], 50)
        self.assertEqual(r["still_cm"], 150)
        self.assertEqual(r["still_e"], 80)
        self.assertIsNone(parse_report(b"\x02\x00\x01"))


if __name__ == "__main__":
    unittest.main()

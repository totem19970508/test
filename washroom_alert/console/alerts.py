# Alert logic for the washroom console. Plain Python: runs on MicroPython and
# on a PC (see tests/test_alerts.py). All times are milliseconds from one
# ever-increasing clock that the caller passes in as `now`.

EMPTY = "EMPTY"
OCCUPIED = "OCCUPIED"
LONG_STAY = "LONG_STAY"      # in the washroom too long
NO_MOTION = "NO_MOTION"      # present but not moving
OFFLINE = "OFFLINE"          # no message from the sensor
FAULT = "FAULT"              # sensor is talking but its radar is not

ALERTS = (NO_MOTION, LONG_STAY)
MOVING_STATES = (1, 3)       # LD2410C: 1 moving, 3 moving + still


class Room:
    def __init__(self, room_id):
        self.id = room_id
        self.last_seen = None
        self.radar_ok = True
        self.present = False
        self.since = None         # when the current visit started
        self.last_motion = None
        self.empty_since = None   # first "empty" report of a possible exit


class Monitor:
    def __init__(self, room_ids, system_id, long_stay_s, no_motion_s,
                 empty_confirm_s=10, offline_s=10, renotify_s=300,
                 offline_buzzer=False, start=0):
        self.rooms = {r: Room(r) for r in room_ids}
        self.system_id = system_id
        self.long_stay = long_stay_s * 1000
        self.no_motion = no_motion_s * 1000
        self.empty_confirm = empty_confirm_s * 1000
        self.offline = offline_s * 1000
        self.renotify = renotify_s * 1000
        self.offline_buzzer = offline_buzzer
        self.start = start
        self.acked = {}           # (room, alert) -> time it was acknowledged

    def on_message(self, msg, now):
        """Feed one decoded sensor message. Returns True if it was accepted."""
        if not isinstance(msg, dict) or msg.get("sys") != self.system_id:
            return False
        room = self.rooms.get(msg.get("room"))
        if room is None:
            return False
        room.last_seen = now
        room.radar_ok = bool(msg.get("ok", 0))
        if not room.radar_ok:
            return True
        st = msg.get("st", 0)
        if st:
            room.empty_since = None
            if not room.present:
                room.present = True
                room.since = now
                room.last_motion = now
            if st in MOVING_STATES:
                room.last_motion = now
        elif room.present:
            # Ignore short drop-outs: only end the visit after a steady "empty".
            if room.empty_since is None:
                room.empty_since = now
            elif now - room.empty_since >= self.empty_confirm:
                room.present = False
                room.since = room.last_motion = room.empty_since = None
        return True

    def room_status(self, room, now):
        """Return (status, [active alerts]) for one room."""
        seen = room.last_seen if room.last_seen is not None else self.start
        if now - seen >= self.offline:
            return OFFLINE, []
        if not room.radar_ok:
            return FAULT, []
        if not room.present:
            return EMPTY, []
        active = []
        if now - room.last_motion >= self.no_motion:
            active.append(NO_MOTION)
        if now - room.since >= self.long_stay:
            active.append(LONG_STAY)
        return (active[0] if active else OCCUPIED), active

    def evaluate(self, now):
        """Return ({room_id: status}, buzz) where buzz says the buzzer should sound."""
        statuses, buzz, live = {}, False, set()
        for rid, room in self.rooms.items():
            status, active = self.room_status(room, now)
            statuses[rid] = status
            keys = [(rid, a) for a in active]
            if status in (OFFLINE, FAULT) and self.offline_buzzer:
                keys.append((rid, status))
            for k in keys:
                live.add(k)
                t = self.acked.get(k)
                if t is None or now - t >= self.renotify:
                    buzz = True
        # Forget acknowledgements for alerts that have cleared.
        for k in [k for k in self.acked if k not in live]:
            del self.acked[k]
        return statuses, buzz

    def acknowledge(self, now):
        """Silence every alert that is active now, until renotify_s passes."""
        for rid, room in self.rooms.items():
            status, active = self.room_status(room, now)
            for a in active:
                self.acked[(rid, a)] = now
            if status in (OFFLINE, FAULT):
                self.acked[(rid, status)] = now

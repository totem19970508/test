# Washroom alert system - CONSOLE (ESP32, MicroPython)
#
# Listens for both sensors over ESP-NOW, shows each washroom on an LED,
# and sounds the buzzer when someone stays too long or stops moving.
#
# Wiring (ESP32 DevKit):
#   GPIO26 -> 330 ohm -> LED (washroom 1) -> GND
#   GPIO27 -> 330 ohm -> LED (washroom 2) -> GND
#   GPIO25 -> active buzzer module IN (module VCC to 3V3 or 5V, GND to GND)
#   GPIO33 -> push button -> GND          (acknowledge / silence)
# Copy alerts.py and this file (as main.py) to the board.
#
# LED meaning:   off = empty   on = occupied   fast blink = ALERT
#                slow blink = sensor offline or radar fault

import time
import json
import network
import espnow
from machine import Pin
from alerts import Monitor, EMPTY, OCCUPIED, OFFLINE, FAULT

# ---------------- settings ----------------
SYSTEM_ID = "WASH"       # Must match the sensors
CHANNEL = 1              # Must match the sensors
ROOMS = {1: "Washroom 1", 2: "Washroom 2"}
LED_PINS = {1: 26, 2: 27}
BUZZER_PIN = 25
BUZZER_ACTIVE_HIGH = True    # False if your buzzer module sounds when IN is LOW
BUTTON_PIN = 33
HEARTBEAT_LED = 2            # On-board LED blinks to show the console is running

LONG_STAY_MIN = 20       # Alert when someone has been inside this long
NO_MOTION_MIN = 5        # Alert when someone is present but hasn't moved this long
EMPTY_CONFIRM_S = 10     # Room must read empty this long before a visit ends
OFFLINE_S = 10           # No message from a sensor this long = offline
RENOTIFY_MIN = 5         # After the button is pressed, sound again if still not cleared
OFFLINE_BUZZER = False   # True = also sound the buzzer when a sensor is offline/faulty
STATUS_PRINT_S = 10      # How often to print a status line
USE_WATCHDOG = False     # Set True once installed
# ------------------------------------------

leds = {r: Pin(p, Pin.OUT, value=0) for r, p in LED_PINS.items()}
buzzer = Pin(BUZZER_PIN, Pin.OUT, value=0 if BUZZER_ACTIVE_HIGH else 1)
button = Pin(BUTTON_PIN, Pin.IN, Pin.PULL_UP)
heartbeat = Pin(HEARTBEAT_LED, Pin.OUT, value=0)

# Wrap-safe millisecond clock (ticks_ms wraps after ~12 days).
_last_tick = time.ticks_ms()
_uptime = 0


def uptime_ms():
    global _last_tick, _uptime
    t = time.ticks_ms()
    _uptime += time.ticks_diff(t, _last_tick)
    _last_tick = t
    return _uptime


def start_espnow():
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    try:
        sta.disconnect()
    except OSError:
        pass
    sta.config(channel=CHANNEL)
    try:
        sta.config(pm=sta.PM_NONE)   # keep the radio awake so no packets are missed
    except (AttributeError, ValueError, OSError):
        pass
    e = espnow.ESPNow()
    e.active(True)
    return sta, e


def set_buzzer(on):
    buzzer.value(1 if on == BUZZER_ACTIVE_HIGH else 0)


def led_level(status, now):
    if status == EMPTY:
        return 0
    if status == OCCUPIED:
        return 1
    if status in (OFFLINE, FAULT):
        return 1 if (now // 1000) % 2 == 0 else 0     # slow blink, 1 Hz
    return 1 if (now // 150) % 2 == 0 else 0          # alert: fast blink


def fmt_status(statuses):
    return " | ".join("%s: %s" % (ROOMS[r], statuses[r]) for r in sorted(statuses))


def main():
    sta, e = start_espnow()
    print("\nWashroom console - system %s, channel %d" % (SYSTEM_ID, CHANNEL))
    print("MAC:", ":".join("%02x" % b for b in sta.config("mac")))
    print("Alerts: stay > %d min, no movement > %d min" % (LONG_STAY_MIN, NO_MOTION_MIN))

    mon = Monitor(ROOMS.keys(), SYSTEM_ID,
                  long_stay_s=LONG_STAY_MIN * 60, no_motion_s=NO_MOTION_MIN * 60,
                  empty_confirm_s=EMPTY_CONFIRM_S, offline_s=OFFLINE_S,
                  renotify_s=RENOTIFY_MIN * 60, offline_buzzer=OFFLINE_BUZZER,
                  start=uptime_ms())

    wdt = None
    if USE_WATCHDOG:
        from machine import WDT
        wdt = WDT(timeout=10000)

    prev_statuses = None
    last_print = 0
    btn_prev = 1
    btn_time = 0
    while True:
        host, raw = e.recv(50)
        now = uptime_ms()
        if raw:
            try:
                mon.on_message(json.loads(bytes(raw).decode()), now)
            except (ValueError, UnicodeError):
                pass

        # Button: acknowledge on press (active low), 200 ms debounce.
        b = button.value()
        if b == 0 and btn_prev == 1 and now - btn_time > 200:
            btn_time = now
            mon.acknowledge(now)
            print("Button: alerts acknowledged")
        btn_prev = b

        statuses, buzz = mon.evaluate(now)
        for r, led in leds.items():
            led.value(led_level(statuses[r], now))
        set_buzzer(buzz and (now // 500) % 2 == 0)     # beep-beep pattern
        heartbeat.value(1 if (now // 2000) % 2 == 0 else 0)

        if statuses != prev_statuses or now - last_print >= STATUS_PRINT_S * 1000:
            print(fmt_status(statuses), "  BUZZER" if buzz else "")
            prev_statuses = statuses
            last_print = now

        if wdt:
            wdt.feed()


main()

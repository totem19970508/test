# Washroom alert system - SENSOR node (ESP32 + HLK-LD2410C, MicroPython)
#
# Reads the radar and broadcasts the room's state to the console over ESP-NOW
# once a second, and immediately whenever the state changes.
#
# Wiring (radar -> ESP32 DevKit):
#   VCC -> 5V (VIN)    GND -> GND
#   TX  -> GPIO16 (UART2 RX)
#   RX  -> GPIO17 (UART2 TX)
#   OUT -> GPIO4
# Copy ld2410c.py and this file (as main.py) to the board.

import time
import json
import network
import espnow
from machine import UART, Pin
from ld2410c import LD2410C, STATE_NAMES

# ---------------- settings ----------------
ROOM_ID = 1              # 1 or 2. Give each sensor its own number.
SYSTEM_ID = "WASH"       # Must match the console. Change it if a neighbour runs the same system.
CHANNEL = 1              # Wi-Fi channel for ESP-NOW. Must match the console.

UART_ID, TX_PIN, RX_PIN, OUT_PIN = 2, 17, 16, 4
BAUD = 256000
LED_PIN = 2              # On-board LED on most ESP32 DevKits. Lit while someone is present.

SEND_EVERY_MS = 1000     # Heartbeat period
RADAR_TIMEOUT_MS = 2000  # No radar frame for this long = radar fault
USE_WATCHDOG = False     # Set True once installed: reboots the board if the program hangs.
# ------------------------------------------

BROADCAST = b"\xff" * 6

led = Pin(LED_PIN, Pin.OUT, value=0)
out_pin = Pin(OUT_PIN, Pin.IN, Pin.PULL_DOWN)
uart = UART(UART_ID, baudrate=BAUD, tx=TX_PIN, rx=RX_PIN, rxbuf=2048)
radar = LD2410C(uart)


def start_espnow():
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    try:
        sta.disconnect()
    except OSError:
        pass
    sta.config(channel=CHANNEL)
    e = espnow.ESPNow()
    e.active(True)
    e.add_peer(BROADCAST)
    return sta, e


def setup_radar():
    time.sleep_ms(500)
    if not radar.enter_config():
        print("!! Radar did not answer. Check TX/RX are crossed, 5V power and GND.")
        return
    print("Radar firmware:", radar.read_firmware() or "(unknown)")
    prm = radar.read_params()
    if prm:
        print("Max gate %d | no-one delay %d s" % (prm["max_gate"], prm["no_one_s"]))
    radar.set_engineering(False)     # basic reports are all we need
    radar.exit_config()


def build_message(seq):
    if radar.alive(RADAR_TIMEOUT_MS):
        r = radar.last
        return {"sys": SYSTEM_ID, "room": ROOM_ID, "seq": seq, "ok": 1,
                "st": r["state"], "me": r["mov_e"], "se": r["still_e"],
                "md": r["mov_cm"], "sd": r["still_cm"]}
    # Radar UART silent: report a fault, with presence from the OUT pin for information.
    return {"sys": SYSTEM_ID, "room": ROOM_ID, "seq": seq, "ok": 0,
            "st": 2 if out_pin.value() else 0, "me": 0, "se": 0, "md": 0, "sd": 0}


def main():
    sta, e = start_espnow()
    print("\nWashroom sensor - room %d, system %s, channel %d" % (ROOM_ID, SYSTEM_ID, CHANNEL))
    print("MAC:", ":".join("%02x" % b for b in sta.config("mac")))
    setup_radar()

    wdt = None
    if USE_WATCHDOG:
        from machine import WDT
        wdt = WDT(timeout=10000)

    seq = 0
    last_send = time.ticks_add(time.ticks_ms(), -SEND_EVERY_MS)
    last_key = None
    while True:
        radar.poll()
        msg = build_message(seq)
        key = (msg["ok"], msg["st"])
        now = time.ticks_ms()
        if key != last_key or time.ticks_diff(now, last_send) >= SEND_EVERY_MS:
            try:
                e.send(BROADCAST, json.dumps(msg))
            except OSError as err:
                print("!! send failed:", err)
            if key != last_key:
                print("state:", STATE_NAMES.get(msg["st"], "?"), "" if msg["ok"] else "(RADAR FAULT)")
            last_key = key
            last_send = now
            seq = (seq + 1) & 0xFFFF
        led.value(1 if msg["st"] else 0)
        if wdt:
            wdt.feed()
        time.sleep_ms(20)


main()

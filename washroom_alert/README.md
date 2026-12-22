# Senior Washroom Alert System (ESP32 + LD2410C, MicroPython)

Two radar sensors, one in each washroom, report to one console over **ESP-NOW**,
the ESP32's built-in radio link. ESP-NOW needs no Wi-Fi router.
The console sounds a buzzer when someone:

- **stays too long**: inside for more than 20 minutes, or
- **stops moving**: present but has not moved for 5 minutes, which may mean a fall or fainting.

Both times can be changed in the console's settings.

```
 Washroom 1                 Washroom 2
 ┌──────────────┐           ┌──────────────┐
 │ LD2410C      │           │ LD2410C      │
 │   + ESP32    │           │   + ESP32    │
 │ ROOM_ID = 1  │           │ ROOM_ID = 2  │
 └──────┬───────┘           └──────┬───────┘
        │   ESP-NOW broadcast, 1 per second
        └────────────┬─────────────┘
              ┌──────▼───────┐
              │ ESP32 console│  2 LEDs, buzzer, button
              └──────────────┘
```

> **This is a helper, not a certified medical alarm.** Test it in the real washrooms
> and keep other checks in place. See "Before relying on it" below.

---

## 1. Files

| File | Goes on | Save on the board as |
|---|---|---|
| `sensor/ld2410c.py` | both sensors | `ld2410c.py` |
| `sensor/main.py` | both sensors (set `ROOM_ID` to 1 or 2) | `main.py` |
| `console/alerts.py` | console | `alerts.py` |
| `console/main.py` | console | `main.py` |
| `tests/test_alerts.py` | your computer only | – |

## 2. Parts

| Qty | Part |
|---|---|
| 3 | ESP32 DevKit (ESP32-WROOM-32, 30 or 38 pins) |
| 2 | HLK-LD2410C radar |
| 1 | Active buzzer module, 3.3 V or 5 V |
| 2 | LED + 330 Ω resistor, one per washroom |
| 1 | Push button (acknowledge) |
| 3 | 5 V USB power supplies |
| 2 | 10–47 µF + 100 nF capacitors across the radar's VCC/GND |

## 3. Wiring

### Sensor (×2)

| LD2410C | ESP32 |
|---|---|
| VCC | 5V / VIN |
| GND | GND |
| TX | GPIO16 (UART2 RX) |
| RX | GPIO17 (UART2 TX) |
| OUT | GPIO4 |

TX and RX are **crossed**, as in your RP2040 test. The on-board LED on GPIO2 lights while someone is present.

### Console

| Part | ESP32 |
|---|---|
| LED washroom 1 (through 330 Ω) | GPIO26 |
| LED washroom 2 (through 330 Ω) | GPIO27 |
| Buzzer module IN | GPIO25 (module VCC to 3V3 or 5V, GND to GND) |
| Button (other leg to GND) | GPIO33 |

> Using an ESP32-C3 or ESP32-S3? Their pin numbers differ: change the pin settings at the top of each `main.py`.

## 4. Setup

1. Flash **MicroPython for ESP32** (version 1.21 or newer, which includes `espnow`) onto all three boards.
   In Thonny: *Tools → Options → Interpreter → MicroPython (ESP32) → Install or update MicroPython*.
2. **Sensor 1:** copy `ld2410c.py` and `main.py` to the board. Leave `ROOM_ID = 1`.
3. **Sensor 2:** do the same, but change `ROOM_ID = 2` before saving.
4. **Console:** copy `alerts.py` and `main.py` to the board.
5. Power everything on. The console's Shell window in Thonny shows lines such as:
   ```
   Washroom 1: OCCUPIED | Washroom 2: EMPTY
   ```

## 5. Console lights and buzzer

| LED | Meaning |
|---|---|
| Off | Washroom empty |
| On | Someone inside, all normal |
| Fast blink | **Alert:** stayed too long or not moving |
| Slow blink (1 s) | Sensor offline (no message for 10 s) or its radar isn't answering |

- The buzzer beeps while any alert is active.
- **Press the button** to silence it. If the alert is still there 5 minutes later, it beeps again.
- A *new* alert, such as "not moving" after "stayed too long", beeps even after the button was pressed.
- Alerts clear by themselves when the person leaves. The room must read empty for 10 s,
  so a brief radar drop-out doesn't reset the timer.

## 6. Settings

**Console `main.py`**

| Setting | Default | Meaning |
|---|---|---|
| `LONG_STAY_MIN` | 20 | Minutes inside before a "stayed too long" alert |
| `NO_MOTION_MIN` | 5 | Minutes present without moving before a "not moving" alert |
| `EMPTY_CONFIRM_S` | 10 | Seconds of steady "empty" before a visit ends |
| `OFFLINE_S` | 10 | Seconds without a message before a sensor shows offline |
| `RENOTIFY_MIN` | 5 | Minutes before a silenced alert sounds again |
| `OFFLINE_BUZZER` | False | Also sound the buzzer when a sensor goes offline. **Recommended: True** once installed |
| `USE_WATCHDOG` | False | Reboot automatically if the program hangs. Turn on once installed |

**Both sides:** `SYSTEM_ID` and `CHANNEL` must be the same on all three boards.
If a neighbour runs the same system, change `SYSTEM_ID` on all three.

## 7. How "not moving" is decided

The LD2410C reports each moment as *moving*, *still* (present, only breathing-level motion) or *empty*.
The console restarts the "not moving" timer every time the radar reports **moving**.
If it reports only **still** for `NO_MOTION_MIN`, the alert sounds.

Someone sitting very quietly can read as "still" for a few minutes, so tune this in the real washroom:

- Too many false alerts: raise `NO_MOTION_MIN`, or raise the radar's moving sensitivity on the near gates (HLKRadarTool app).
- Missed when lying still: check the radar is aimed to cover the floor, not just the toilet.

## 8. Radar tuning (HLKRadarTool app, over Bluetooth)

- **Max gate:** cover only the washroom. A 2 m room needs gate 2–3 (0.75 m per gate). This stops the radar seeing through the wall into the next room.
- **No-one delay:** 5–10 s. The console adds its own 10 s confirmation.
- Use your `ld2410c_test.py` (engineering mode) to see each gate's energy while you tune.
- Mount it high on the wall or the ceiling, pointing at the toilet and floor. Keep metal away from the antenna side.

## 9. Testing on your computer

The alert timing logic can be tested without any hardware:

```
cd washroom_alert
python3 -m unittest discover tests -v
```

## 10. Before relying on it

- Walk-test each washroom: enter, sit still, leave, lie on the floor. Check that the console shows what you expect.
- Turn on `OFFLINE_BUZZER` and `USE_WATCHDOG` once everything works, so a dead sensor can't go unnoticed.
- Check that ESP-NOW reaches the console through the walls. Unplug a sensor and the console should show offline in 10 s.
- Put the console where staff will actually hear it.

## 11. Ideas for later

- OLED display on the console showing minutes in use for each room
- Pull-cord help button in each washroom
- Phone or SMS alerts (the console joins Wi-Fi and sends to a service)
- Event log with times

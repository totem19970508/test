# Senior Washroom Alert System (ESP32 + LD2410C, MicroPython)

## *Objective*

In a senior residence, a fall or fainting in the washroom is a serious risk.
The person may be unable to call for help, and because washrooms are private,
nobody may notice for a long time.

This system **watches each washroom without cameras or wearables** and alerts staff when something looks wrong:

- **Stayed too long:** someone has been inside for more than 20 minutes.
- **Stopped moving:** someone is present but has not moved for 5 minutes, which may mean a fall or fainting.

Goals:

| Goal | How it is met |
|---|---|
| Privacy | A 24 GHz radar senses presence and motion only. It records no images or sound. |
| Nothing to wear or remember | The radar detects the person automatically, even when they are sitting or lying still (it senses breathing). |
| Works without the building's Wi-Fi | The sensors talk to the console directly over **ESP-NOW**, the ESP32's built-in radio link. |
| Low cost, simple parts | Three ESP32 boards, two LD2410C radars, LEDs, a buzzer and a button. |
| Few false alarms | Short radar drop-outs are ignored, and staff can silence an alert they have already seen. |
| A dead sensor can't go unnoticed | The console shows a sensor as offline if it stops sending messages. |

Both alert times can be changed in the console's settings.

## System overview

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

## How the program works

The work is split in two. **Sensors only measure and report.
The console makes every decision**, so all alert times are set in one place.

### Step 1: the radar senses the room (LD2410C)

About 10 times a second, the radar sends the ESP32 a report over its serial line (UART, 256000 baud).
Each report gives the room's state:

| State | Value | Meaning |
|---|---|---|
| EMPTY | 0 | Nobody detected |
| MOVING | 1 | Someone is moving (walking, standing up, washing hands) |
| STILL | 2 | Someone is there but only breathing-level motion (sitting, or lying on the floor) |
| MOVING+STILL | 3 | Both at once |

It also gives the distance and signal strength ("energy", 0–100) of the moving and still targets.

### Step 2: the sensor reads and decodes the reports (`sensor/ld2410c.py`)

- `poll()` collects bytes from the UART and finds complete frames between the
  start marker `F4 F3 F2 F1` and the end marker `F8 F7 F6 F5`. If data is garbled it skips ahead and resyncs.
- `parse_report()` turns each frame into values: state, distances and energies.
- At start-up, `setup_radar()` reads the radar's firmware version and settings, and switches it to basic reports.
- `alive()` says whether a report arrived in the last 2 seconds. If not, the radar is treated as **faulty**.

### Step 3: the sensor sends a message to the console (`sensor/main.py`)

The sensor sends a short JSON message by **ESP-NOW broadcast**:

- **once every second**, as a heartbeat, and
- **immediately when the state changes**, for example from EMPTY to MOVING.

```json
{"sys": "WASH", "room": 1, "seq": 42, "ok": 1, "st": 2, "me": 0, "se": 80, "md": 0, "sd": 150}
```

| Field | Meaning |
|---|---|
| `sys` | System name. The console ignores messages from any other system nearby. |
| `room` | Which washroom (1 or 2), from `ROOM_ID` |
| `seq` | Message counter |
| `ok` | 1 = radar working, 0 = radar not answering |
| `st` | State (0–3, see the table above) |
| `me` / `se` | Moving / still energy |
| `md` / `sd` | Moving / still distance in cm |

Broadcast means the sensors don't need to know the console's address. Because a message goes out every second,
one lost message doesn't matter. The sensor's on-board LED lights while someone is present.

### Step 4: the console tracks each washroom (`console/alerts.py`)

For each room, the console remembers:

| It remembers | Used for |
|---|---|
| When the last message arrived | Spotting an **offline** sensor (nothing for 10 s) |
| When the current visit started | The **stayed too long** alert |
| When the person last moved | The **stopped moving** alert |
| When the room first read empty | Ending a visit only after 10 s of steady "empty" |

Each new message is handled like this:

```
message arrives
  ├─ wrong "sys" or unknown room ───────────► ignore
  ├─ ok = 0 ────────────────────────────────► room shows FAULT
  ├─ someone present (state 1, 2 or 3)
  │     ├─ room was empty → new visit: start both timers
  │     └─ state is MOVING (1 or 3) → reset the "last moved" timer
  └─ empty (state 0)
        └─ empty for 10 s in a row → visit over: clear timers and alerts
```

Then the console decides each room's status, from most to least serious:

```
no message for 10 s                        → OFFLINE
radar not answering                        → FAULT
nobody there                               → EMPTY
present and not moved for NO_MOTION_MIN    → NO_MOTION  (alert)
present for longer than LONG_STAY_MIN      → LONG_STAY  (alert)
otherwise                                  → OCCUPIED
```

### Step 5: the console alerts staff (`console/main.py`)

The main loop runs about 20 times a second:

1. Wait up to 50 ms for an ESP-NOW message, then pass it to the alert logic.
2. Check the **button**. A press acknowledges every alert that is active right now.
3. Work out each room's status and set its **LED**: off, on, fast blink or slow blink.
4. Sound the **buzzer** (beep-beep) if any alert has not been acknowledged.
5. Print the status to the serial console whenever it changes, and every 10 s.

**Acknowledge rules**

- A press silences only the alerts that are active at that moment.
- If an alert is still active `RENOTIFY_MIN` (5 min) later, it sounds again, so it can't be forgotten.
- A **new** alert, such as "not moving" after "stayed too long", sounds straight away.
- When the person leaves, the alert and its acknowledgement are both cleared.

### Example: a visit that ends in an alert

| Time | Radar reports | Console shows | Buzzer |
|---|---|---|---|
| 0:00 | MOVING (person walks in) | Washroom 1: OCCUPIED, LED on | – |
| 0:30 | STILL (sits down) | OCCUPIED | – |
| 2:00 | MOVING (stands up) | OCCUPIED. The "last moved" timer resets | – |
| 2:10 | STILL (falls and lies still) | OCCUPIED | – |
| 7:00 | still STILL (5 min since the last movement at 2:00) | **NO_MOTION**, LED fast blink | **beeps** |
| 7:30 | – (staff press the button) | NO_MOTION | silent |
| 7:40 | MOVING (staff arrive and help) | OCCUPIED | – |
| 9:00 | EMPTY for 10 s (everyone leaves) | EMPTY, LED off | – |

### Why the clock can't run out

MicroPython's millisecond counter wraps around after about 12 days. The console keeps its own
`uptime_ms()` counter that never wraps, so its timers stay correct no matter how long it runs.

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

## 8. Sensor orientation, mounting and radome

Source: `01_datasheet/HLK-LD2410C_datasheet.pdf` (sections 5.4, 5.5 and 8, figures 4 and 7–10).

### Front and back of the module

| Side | What's on it | Faces |
|---|---|---|
| **Front (antenna side)** | Two **gold square pads** (the transmit and receive antennas), the radar chip, and the labels `TX RX OUT GND VCC` | **The room** |
| **Back** | Black pin header, power regulator, `HLK-LD2410C-V1.0` | The wall or ceiling |

```
        FRONT — faces the person
  ┌─────────────────────────────┐
  │   ○    ○    ○    ○    ○     │  ← pin holes (the header pins exit out the BACK)
  │  TX   RX  OUT  GND  VCC     │
  │  ┌──────┐         ┌──────┐  │
  │  │ gold │  chip   │ gold │  │  ← the two antennas, side by side along X
  │  └──────┘         └──────┘  │
  └─────────────────────────────┘
```

Keep the header and wires on the **back**, so nothing crosses in front of the antennas.

### Detection direction

If the PCB face is the **X–Y plane**, the radar detects along **Z**, straight out of the antenna face.
It covers a **cone around Z, ±60° from the Z axis** (about 120° wide). It does **not** detect across the X–Y plane.

```
                 Z  (out of the antenna face)
                 ▲
         -60°    │    +60°
           ╲     │     ╱
            ╲    │    ╱        ← detection cone, about 120° wide
             ╲   │   ╱            range about 5 m (moving), 4 m (sitting still)
              ╲  │  ╱
               ╲ │ ╱
   ────────────[PCB]──────────►  X   (PCB face = X–Y plane)
                 │
                 ▼  -Z  (back: only a weak back lobe)
```

| Direction | Detected? |
|---|---|
| **+Z** (straight out of the antenna face) | ✅ Strongest, with the longest range |
| **Up to 60° from Z**, toward ±X or ±Y | ✅ Yes, inside the cone |
| **The X–Y plane** (edge-on to the board, 90° from Z) | ❌ Essentially nothing |
| **−Z** (behind the board) | ⚠️ Weak back lobe. A metal plate behind the board blocks it |

The distance the radar reports is the straight-line range from the board to the person.

### Mounting

| | Ceiling (recommended) | Wall |
|---|---|---|
| Height | 2.6–3 m | 1.5–2 m |
| Z points | Straight **down** at the floor | **Into the room**, tilted down slightly toward the floor |
| Rotation around Z | Doesn't matter: about a 4 m circle in every direction at 3 m high (Figure 8) | Pins at the top, gold pads side by side, so the ±60° spread runs left-right along X (Figure 10) |
| Sees someone lying on the floor | Yes, well | Can be blocked by the toilet or a partition |

- People sitting still are detected at a shorter range than moving ones (about 4 m versus 5 m), so put the radar above the toilet area rather than across the room.
- The datasheet's wall chart only gives the left-right spread (along X), not the up-down spread (along Y). Check floor coverage with a walk test.
- Mount it **firmly**. A radar that wobbles detects its own movement.
- Keep **large metal** (grab bars, mirrors, metal partitions) and **moving things** (fans, curtains, air from vents) out of the cone where you can.

**Two washrooms side by side:** because of the back lobe, a sensor on the shared wall can detect the person **next door**. To prevent this:

1. Put a **metal plate behind the radar**, on the −Z side. Don't let it cover the front.
2. Mount on the ceiling, or on a wall the washrooms don't share.
3. Set **max gate** to the room size (see "Radar tuning" below).

### Radome (cover or case)

A **radome** is the cover in front of the radar's antenna. Radar waves pass through it, so a bad one reflects,
weakens or bends the signal and shrinks the area covered.

| Rule (datasheet section 8.2) | Value at 24 GHz |
|---|---|
| Material | Plastic with **no metal**, no metallic paint and no shielding (ABS, PC or acrylic are typical) |
| Gap from the antenna to the inside of the cover (H) | **12.4 mm or 18.6 mm** (1 or 1.5 wavelengths), ±1.2 mm |
| Cover thickness (D) | **Half a wavelength inside the material**, ±20%. Otherwise use **very thin** plastic: 1/8 wavelength or less |

For ABS or PC, half a wavelength is roughly **3.5–4 mm**, and the thin option is about **1 mm or less**.
These are estimates: check Table 3 in the datasheet or ask your plastic supplier for the exact value.
In front of the antenna, avoid screws, metal labels and metallic paint.

### Check the alignment

Run `ld2410c_test.py` and look at the gate table while someone:

1. walks around the washroom,
2. sits still on the toilet,
3. lies on the floor,
4. stands in the washroom next door (this should show **no** detection).

## 9. Radar tuning (HLKRadarTool app, over Bluetooth)

- **Max gate:** cover only the washroom. A 2 m room needs gate 2–3 (0.75 m per gate). This stops the radar seeing through the wall into the next room.
- **No-one delay:** 5–10 s. The console adds its own 10 s confirmation.
- Use your `ld2410c_test.py` (engineering mode) to see each gate's energy while you tune.
- For mounting position, orientation and the cover, see section 8.

## 10. Testing on your computer

The alert timing logic can be tested without any hardware:

```
cd washroom_alert
python3 -m unittest discover tests -v
```

## 11. Before relying on it

- Walk-test each washroom: enter, sit still, leave, lie on the floor. Check that the console shows what you expect.
- Turn on `OFFLINE_BUZZER` and `USE_WATCHDOG` once everything works, so a dead sensor can't go unnoticed.
- Check that ESP-NOW reaches the console through the walls. Unplug a sensor and the console should show offline in 10 s.
- Put the console where staff will actually hear it.

## 12. Ideas for later

- OLED display on the console showing minutes in use for each room
- Pull-cord help button in each washroom
- Phone or SMS alerts (the console joins Wi-Fi and sends to a service)
- Event log with times

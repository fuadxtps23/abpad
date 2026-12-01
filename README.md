# AbPad

Play osu! with your laptop touchpad in **absolute positioning** mode. Each spot on
the pad always maps to the same spot on the screen, like a drawing tablet. Extra
fingers press your osu! keys.

The local web UI lets you drag out the touchpad area and the screen area and see
your fingers live.

> [!WARNING]
> **This project is vibecoded.** Most of the code was written with an AI assistant
> and only tested on one setup (HP ProBook, ELAN touchpad, KDE Plasma Wayland,
> osu-winello). It may have bugs and may not work on your hardware. It grabs input
> devices and creates virtual ones, so read the code before running it and use it
> at your own risk. Issues and PRs are welcome.

![AbPad web UI](assets/screenshot-ui.png)

---

## Features

- **Absolute mapping:** any rectangle on the touchpad maps to any rectangle on the screen.
- **Works in osu! under Wine on Wayland.** AbPad shows up as a virtual pen tablet,
  so Wine's absolute tablet path is used (the same path OpenTabletDriver uses).
- **Multi-finger keys**
  - *Aim + tap mode:* the first finger aims; the 2nd finger holds `Z` and the 3rd holds `X`.
  - *Touch mode:* every new finger jumps the cursor to where it lands and presses a key.
  - Pressing the pad down (clickpad) can send a key too.
- **4-finger toggle gesture** turns capture on or off without touching the browser.
- **Web UI** at `http://127.0.0.1:7270`
  - drag, resize or redraw the touchpad area and the screen area
  - live finger dots and output cursor
  - presets: full pad, full screen, osu! playfield, center, match aspect ratio
  - size in mm / px and aspect ratio shown live
  - keys, mode, smoothing, invert X/Y, toggle gesture
- Settings save to `~/.config/osu-touchpad/config.json`.
- When capture is OFF, the touchpad works normally on your desktop.

![Playing osu! with AbPad](assets/screenshot-osu.png)

---

## How it works

```
 touchpad (/dev/input/eventX)      AbPad (osutp.py)             compositor / Wine
 ───────────────────────────  ─►  grab device (EVIOCGRAB)  ─►  "osu-touchpad Virtual Tablet"
   multitouch slots, X/Y           map pad area → screen       (absolute pen, uinput)
                                    finger roles: aim / keys ─► "osu-touchpad keys"
                                                                 (virtual keyboard, uinput)
                     web UI  ◄──── http://127.0.0.1:7270 (config + live state over SSE)
```

While enabled, AbPad grabs the real touchpad so the desktop stops seeing it, then
sends events through two virtual devices made with `uinput`: an absolute pen
tablet for the cursor and a keyboard for the keys.

---

## Requirements

- Linux with `evdev` / `uinput` (tested on Arch, kernel 7.x, KDE Plasma Wayland)
- A multitouch touchpad that reports `ABS_MT_POSITION_X/Y` (most I2C/HID touchpads do)
- Python 3.10+
- [`python-evdev`](https://python-evdev.readthedocs.io/)
- Read access to `/dev/input/event*` and write access to `/dev/uinput`
- osu! stable through [osu-winello](https://github.com/NelloKudo/osu-winello), if you want to play osu!

Nothing else is needed. The web server uses only the Python standard library.

---

## Installation

### 1. Get the code

```bash
git clone https://github.com/fuadxtps23/abpad.git AbPad
cd AbPad
```

### 2. Install python-evdev

```bash
# Arch
sudo pacman -S python-evdev
# Debian / Ubuntu
sudo apt install python3-evdev
# Fedora
sudo dnf install python3-evdev
# or with pip
pip install --user evdev
```

### 3. Input permissions

Add your user to the `input` group, then log out and back in:

```bash
sudo usermod -aG input "$USER"
```

Check you can open `/dev/uinput`:

```bash
ls -l /dev/uinput
```

If it is not group `input` with `rw` access, add a udev rule:

```bash
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
  | sudo tee /etc/udev/rules.d/99-uinput.rules
sudo modprobe uinput
sudo udevadm control --reload && sudo udevadm trigger
```

> Note: anyone in the `input` group can read every keyboard and mouse. Only add
> users you trust.

### 4. Find your touchpad (optional)

AbPad picks the first device with "Touchpad" in its name. To check:

```bash
grep -A4 -i touchpad /proc/bus/input/devices
```

To use a different device (another touchpad or a touchscreen), pick it from the
**device dropdown** in the web UI header. Press ⟳ to rescan after plugging one in.

### 5. Set up osu-winello (osu! under Wine)

Wine on Wayland ignores absolute **mouse** movement, so osu! needs the tablet
path turned on. osu-winello only turns it on by itself when OpenTabletDriver is
detected, so add this config file:

```bash
cat > ~/.local/share/osuconfig/configs/osu-touchpad.cfg <<'EOF'
# AbPad: use wine absolute tablet path
export WINE_ENABLE_ABS_TABLET_HACK=2
EOF
```

Restart osu! fully after adding it.

---

## Usage

### Start

```bash
python3 osutp.py
```

```
device: /dev/input/event11 ELAN0737:00 04F3:316C Touchpad  slots=5
web UI: http://127.0.0.1:7270
```

Open **http://127.0.0.1:7270** in a browser.

To use another port:

```bash
OSUTP_PORT=8080 python3 osutp.py
```

Stop it with `Ctrl+C`. The touchpad is released and works normally again.

### Turn capture on or off

- Click the **OFF / ON** button at the top right of the web UI, or
- touch the pad with **4 fingers** at once (the number of fingers can be changed).

When ON, the touchpad no longer moves your normal cursor. Use the gesture to get
it back.

### Set the areas

![Area editor](assets/screenshot-areas.png)

**Touchpad area (blue)**
- Drag inside the box to move it.
- Drag the edges or corners to resize it.
- Drag on empty space to draw a new box.
- *Lock aspect while dragging* keeps the ratio fixed.
- *Match screen-area aspect* reshapes the box to the same physical aspect ratio
  as the screen area, so movement isn't stretched (recommended).

**Screen area (pink)**
- Same mouse controls as the touchpad box.
- *osu! playfield* fits the 4:3 playfield (80% of screen height, centered).
- *Playfield + margin* is a bit larger, so you can reach the edges easily.

Area changes apply right away. The number boxes under each canvas take exact
percentages.

### Play modes

| Mode | Cursor | Keys |
|------|--------|------|
| **Aim + tap** (default) | First finger down controls the cursor | 2nd finger = Key 1, 3rd finger = Key 2 |
| **Touch** | Every new finger jumps the cursor to where it lands | Each new finger presses Key 1 / Key 2 in turn |

Pressing the pad down (clickpad) sends the *Clickpad press key* (default `Z`).

### osu! settings

- Set your osu! keys to the ones AbPad sends (default `Z` / `X`).
- Turn **Raw Input** off if the cursor acts strangely; the tablet path works either way.
- Turn **Disable mouse buttons during play** off if you play with clickpad presses.

---

## Configuration

`~/.config/osu-touchpad/config.json` (written by the web UI; you can also edit it by hand):

| Key | Default | Description |
|-----|---------|-------------|
| `device` | `"auto"` | `auto`, a device name (stable across reboots), or a path like `/dev/input/event11`. Pick it from the dropdown in the web UI header. |
| `output` | `"tablet"` | `tablet` (virtual pen, needed for Wine) or `mouse` (absolute mouse). Restart after changing. |
| `screen_w`, `screen_h` | `1536`, `864` | Logical screen size, used for the preview and presets |
| `tp_area` | `[0,0,1,1]` | Touchpad area as `x0,y0,x1,y1` (0–1) |
| `screen_area` | `[0,0,1,1]` | Screen area as `x0,y0,x1,y1` (0–1) |
| `mode` | `"aim_tap"` | `aim_tap` or `touch` |
| `key1`, `key2` | `KEY_Z`, `KEY_X` | evdev key names (`KEY_A`, `BTN_LEFT`, `BTN_RIGHT`, …) |
| `clickpad_key` | `KEY_Z` | Key sent on a physical pad press; `""` turns it off |
| `smoothing` | `0` | Smoothing from `0` to `0.95` (higher = smoother, more lag) |
| `toggle_fingers` | `4` | Number of fingers for the on/off gesture; `0` turns it off |
| `invert_x`, `invert_y` | `false` | Flip the axes |
| `enabled` | `false` | Saved capture state; it is restored on start |

### HTTP API

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/api/config` | – | Current config plus touchpad info |
| `GET` | `/api/devices` | – | Multitouch devices that can be picked |
| `POST` | `/api/config` | partial config JSON | Update and save |
| `POST` | `/api/enable` | `{"enabled": true}` | Capture on/off |
| `GET` | `/api/stream` | – | Server-Sent Events, live fingers and cursor at 60 Hz |

Example: bind a hotkey that turns capture on:

```bash
curl -s -X POST -d '{"enabled":true}' http://127.0.0.1:7270/api/enable
```

---

## Autostart (optional)

systemd user service:

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/abpad.service <<EOF
[Unit]
Description=AbPad osu! touchpad mapper
After=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 $PWD/osutp.py
Restart=on-failure

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now abpad.service
```

---

## Troubleshooting

**Cursor moves on the desktop but not in osu!**
`WINE_ENABLE_ABS_TABLET_HACK=2` is not active. Check the `.cfg` file from step 5,
fully close osu!, then launch it again. Check with:
```bash
grep -i tablet ~/.local/share/osuconfig/winello.log | tail
```

**`no touchpad found`**
Set `device` to the correct `/dev/input/eventN`, and check you are in the `input` group.

**`PermissionError: /dev/uinput`**
See step 3 (udev rule, `modprobe uinput`).

**`grab failed: Device or resource busy`**
Another program already grabs the touchpad (another AbPad instance, a remapper).
Stop it first.

**Touchpad stuck / no cursor**
Touch with 4 fingers, click OFF in the web UI, or stop `osutp.py`. The grab is
released when the process exits.

**Cursor is stretched**
Click *Match screen-area aspect* on the touchpad card.

**`OSError: [Errno 98] Address already in use`**
AbPad is already running, or the port is taken. Use `OSUTP_PORT=xxxx`.

---

## Project structure

```
AbPad/
├── osutp.py      # daemon: evdev input, mapping, uinput output, HTTP server
├── index.html    # web UI (single file, no build step)
├── assets/       # README images
└── README.md
```

---

## Credits

- [python-evdev](https://github.com/gvalkov/python-evdev)
- [osu-winello](https://github.com/NelloKudo/osu-winello) and wine-osu for the
  absolute tablet hack
- Inspired by [OpenTabletDriver](https://opentabletdriver.net/)

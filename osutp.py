#!/usr/bin/env python3
"""osu! touchpad absolute mapper + localhost web config.

Grabs the touchpad, maps a chosen touchpad area to a chosen screen area via a
virtual absolute pointer (uinput), extra fingers press osu keys.
Web UI: http://127.0.0.1:7270
"""
import json, os, sys, threading, time, select, copy
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import evdev
from evdev import ecodes as E, UInput, AbsInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_DIR = os.path.expanduser("~/.config/osu-touchpad")
CFG_PATH = os.path.join(CFG_DIR, "config.json")
PORT = int(os.environ.get("OSUTP_PORT", "7270"))
ABS_MAX = 65535

DEFAULT = {
    "device": "auto",              # auto = first device with "Touchpad" in name
    "screen_w": 1536, "screen_h": 864,
    "tp_area": [0.0, 0.0, 1.0, 1.0],        # x0,y0,x1,y1 normalized touchpad
    "screen_area": [0.0, 0.0, 1.0, 1.0],    # x0,y0,x1,y1 normalized screen
    "mode": "aim_tap",             # aim_tap | touch
    "key1": "KEY_Z", "key2": "KEY_X",
    "clickpad_key": "KEY_Z",       # physical pad press; "" = none
    "smoothing": 0.0,              # 0 = off, 0..0.95 EMA
    "toggle_fingers": 4,           # N-finger touch toggles on/off; 0 = off
    "invert_x": False, "invert_y": False,
    "output": "tablet",            # tablet (pen, works in osu!/wine) | mouse (absolute mouse)
    "enabled": False,
}


def load_cfg():
    c = copy.deepcopy(DEFAULT)
    try:
        with open(CFG_PATH) as f:
            c.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        print("config load error:", e, file=sys.stderr)
    return c


def save_cfg(c):
    os.makedirs(CFG_DIR, exist_ok=True)
    tmp = CFG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, indent=2)
    os.replace(tmp, CFG_PATH)


def is_touch(d):
    abs_codes = [a[0] if isinstance(a, tuple) else a for a in d.capabilities().get(E.EV_ABS, [])]
    return E.ABS_MT_POSITION_X in abs_codes and E.ABS_MT_POSITION_Y in abs_codes


def list_touch_devices():
    """Multitouch devices (touchpads, touchscreens) except our own virtual ones."""
    out = []
    for p in evdev.list_devices():
        try:
            d = evdev.InputDevice(p)
        except OSError:
            continue
        try:
            if is_touch(d) and not d.name.startswith("osu-touchpad"):
                out.append({"path": d.path, "name": d.name,
                            "touchpad": "touchpad" in d.name.lower()})
        finally:
            d.close()
    out.sort(key=lambda x: (not x["touchpad"], x["name"]))
    return out


def find_device(sel):
    """sel: "auto", a device name, or a /dev/input path."""
    devs = list_touch_devices()
    pick = None
    if sel and sel != "auto":
        pick = next((x for x in devs if x["path"] == sel), None) or \
               next((x for x in devs if x["name"] == sel), None)
        if pick is None:
            print(f"device {sel!r} not found, falling back to auto", file=sys.stderr)
    if pick is None:
        pick = next((x for x in devs if x["touchpad"]), None) or (devs[0] if devs else None)
    if pick is None:
        raise SystemExit("no multitouch device found")
    return evdev.InputDevice(pick["path"])


class Mapper:
    def __init__(self):
        self.lock = threading.RLock()
        self.cfg = load_cfg()
        self.dev = None
        self.open_device(self.cfg["device"])
        self.cur_slot = 0
        self.order = []            # tracking ids in contact order
        self.primary = None        # tracking id controlling cursor (aim_tap)
        self.finger_key = {}       # tracking id -> key code held
        self.held = {}             # key code -> refcount
        self.clickpad_down = False
        self.grabbed = False
        self.fingers_tool = 0
        self.toggle_armed = True
        self.sx = self.sy = None   # smoothed output
        self.last_out = (0.5, 0.5)
        self.out_mode = self.cfg.get("output", "tablet")
        if self.out_mode == "tablet":
            # looks like a pen tablet (like OpenTabletDriver virtual tablet) so wine's
            # absolute tablet path is used instead of pointer-locked relative motion
            self.ptr = UInput({E.EV_ABS: [(E.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 200)),
                                          (E.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 200)),
                                          (E.ABS_PRESSURE, AbsInfo(0, 0, 1023, 0, 0, 0))],
                               E.EV_KEY: [E.BTN_TOOL_PEN, E.BTN_TOUCH, E.BTN_STYLUS, E.BTN_STYLUS2]},
                              name="osu-touchpad Virtual Tablet", vendor=0x1, product=0x7270)
        else:
            self.ptr = UInput({E.EV_ABS: [(E.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 0)),
                                          (E.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 0))],
                               E.EV_KEY: [E.BTN_LEFT, E.BTN_RIGHT, E.BTN_MIDDLE]},
                              name="osu-touchpad absolute pointer")
        self.in_prox = False
        kb_keys = [c for n, c in E.ecodes.items() if n.startswith("KEY_") and 0 < c < 249]
        self.kb = UInput({E.EV_KEY: sorted(set(kb_keys))}, name="osu-touchpad keys")
        self.set_enabled(self.cfg["enabled"], save=False)

    def open_device(self, sel):
        dev = find_device(sel)
        ax = dict(dev.capabilities()[E.EV_ABS])
        if self.dev is not None:
            try:
                self.dev.close()
            except OSError:
                pass
        self.dev = dev
        self.xi, self.yi = ax[E.ABS_MT_POSITION_X], ax[E.ABS_MT_POSITION_Y]
        self.nslots = (ax[E.ABS_MT_SLOT].max + 1) if E.ABS_MT_SLOT in ax else 1
        self.slots = [{"id": -1, "x": 0, "y": 0} for _ in range(self.nslots)]
        self.cur_slot = 0
        self.order, self.primary = [], None
        print(f"device: {dev.path} {dev.name}  slots={self.nslots}", flush=True)

    def switch_device(self, sel):
        with self.lock:
            was = self.grabbed
            self.set_enabled(False, save=False)
            self.open_device(sel)
            self.cfg["device"] = sel
            if was:
                self.set_enabled(True, save=False)
            save_cfg(self.cfg)

    # ---------- output ----------
    def code(self, name):
        if not name:
            return None
        return E.ecodes.get(name)

    def press(self, code, down):
        if code is None:
            return
        n = self.held.get(code, 0)
        if down:
            self.held[code] = n + 1
            if n:
                return
        else:
            if not n:
                return
            self.held[code] = n - 1
            if n > 1:
                return
        if code in (E.BTN_LEFT, E.BTN_RIGHT, E.BTN_MIDDLE):
            if self.out_mode == "tablet":
                self.prox(True)
                code = {E.BTN_LEFT: E.BTN_TOUCH, E.BTN_RIGHT: E.BTN_STYLUS, E.BTN_MIDDLE: E.BTN_STYLUS2}[code]
                if code == E.BTN_TOUCH:
                    self.ptr.write(E.EV_ABS, E.ABS_PRESSURE, 1023 if down else 0)
            dev = self.ptr
        else:
            dev = self.kb
        dev.write(E.EV_KEY, code, 1 if down else 0)
        dev.syn()

    def prox(self, on):
        if self.out_mode != "tablet" or self.in_prox == on:
            return
        self.in_prox = on
        if on:
            x, y = self.last_out
            self.ptr.write(E.EV_ABS, E.ABS_X, int(x * ABS_MAX))
            self.ptr.write(E.EV_ABS, E.ABS_Y, int(y * ABS_MAX))
        self.ptr.write(E.EV_KEY, E.BTN_TOOL_PEN, 1 if on else 0)
        self.ptr.syn()

    def release_all(self):
        for code, n in list(self.held.items()):
            if n:
                self.held[code] = 1
                self.press(code, False)
        self.held.clear()
        self.finger_key.clear()

    def move_to(self, rx, ry):
        c = self.cfg
        if c["invert_x"]: rx = 1 - rx
        if c["invert_y"]: ry = 1 - ry
        x0, y0, x1, y1 = c["tp_area"]
        u = (rx - x0) / max(1e-6, x1 - x0)
        v = (ry - y0) / max(1e-6, y1 - y0)
        u = min(1, max(0, u)); v = min(1, max(0, v))
        X0, Y0, X1, Y1 = c["screen_area"]
        ox, oy = X0 + u * (X1 - X0), Y0 + v * (Y1 - Y0)
        a = float(c.get("smoothing") or 0)
        if a > 0 and self.sx is not None:
            ox = self.sx * a + ox * (1 - a)
            oy = self.sy * a + oy * (1 - a)
        self.sx, self.sy = ox, oy
        self.last_out = (ox, oy)
        if not self.grabbed:
            return
        self.prox(True)
        self.ptr.write(E.EV_ABS, E.ABS_X, int(ox * ABS_MAX))
        self.ptr.write(E.EV_ABS, E.ABS_Y, int(oy * ABS_MAX))
        self.ptr.syn()

    # ---------- control ----------
    def set_enabled(self, on, save=True):
        with self.lock:
            if on and not self.grabbed:
                try:
                    self.dev.grab(); self.grabbed = True
                except OSError as e:
                    print("grab failed:", e, file=sys.stderr)
            elif not on and self.grabbed:
                self.release_all()
                self.prox(False)
                try:
                    self.dev.ungrab()
                except OSError:
                    pass
                self.grabbed = False
            self.cfg["enabled"] = self.grabbed
            if save:
                save_cfg(self.cfg)

    def update_cfg(self, new):
        with self.lock:
            if "device" in new and new["device"] != self.cfg["device"]:
                self.switch_device(new.pop("device"))
            for k, v in new.items():
                if k in DEFAULT and k not in ("enabled", "device"):
                    self.cfg[k] = v
            self.release_all()
            save_cfg(self.cfg)
            if "enabled" in new:
                self.set_enabled(bool(new["enabled"]))

    # ---------- input ----------
    def norm(self, s):
        return ((s["x"] - self.xi.min) / (self.xi.max - self.xi.min),
                (s["y"] - self.yi.min) / (self.yi.max - self.yi.min))

    def active(self):
        return {s["id"]: s for s in self.slots if s["id"] >= 0}

    def frame(self, downs, ups):
        c = self.cfg
        act = self.active()
        for tid in ups:
            if tid in self.order: self.order.remove(tid)
            k = self.finger_key.pop(tid, None)
            if k is not None and self.grabbed: self.press(k, False)
            if tid == self.primary: self.primary = None
        for tid in downs:
            self.order.append(tid)
        if not act:
            self.order.clear(); self.primary = None; self.sx = self.sy = None

        # N-finger toggle gesture
        tf = int(c.get("toggle_fingers") or 0)
        n = len(act)
        if tf and n >= tf and self.toggle_armed:
            self.toggle_armed = False
            self.set_enabled(not self.grabbed)
            return
        if n == 0:
            self.toggle_armed = True
        if not self.toggle_armed:
            return   # ignore rest of gesture

        k1, k2 = self.code(c["key1"]), self.code(c["key2"])
        if c["mode"] == "touch":
            # every new finger jumps cursor and presses a key; cursor follows newest
            for tid in downs:
                if tid in act:
                    self.sx = self.sy = None
                    self.move_to(*self.norm(act[tid]))
                    used = set(self.finger_key.values())
                    k = k1 if k1 not in used else k2
                    self.finger_key[tid] = k
                    if self.grabbed: self.press(k, True)
            if self.order:
                newest = self.order[-1]
                if newest in act and newest not in downs:
                    self.move_to(*self.norm(act[newest]))
        else:  # aim_tap
            if self.primary is None and self.order and not self.finger_key:
                self.primary = self.order[0]
                self.sx = self.sy = None
            for tid in downs:
                if tid != self.primary and tid in act:
                    used = set(self.finger_key.values())
                    k = k1 if k1 not in used else k2
                    self.finger_key[tid] = k
                    if self.grabbed: self.press(k, True)
            if self.primary in act:
                self.move_to(*self.norm(act[self.primary]))

    def run(self):
        downs, ups = [], []
        while True:
            dev = self.dev
            try:
                r, _, _ = select.select([dev.fd], [], [], 0.2)
            except (OSError, ValueError):
                time.sleep(0.2)   # device being swapped / closed
                continue
            if not r or dev is not self.dev:
                continue
            try:
                events = list(dev.read())
            except BlockingIOError:
                continue
            except OSError:
                time.sleep(0.2)
                continue
            with self.lock:
                for ev in events:
                    if ev.type == E.EV_ABS:
                        if ev.code == E.ABS_MT_SLOT:
                            self.cur_slot = ev.value
                        elif self.cur_slot < self.nslots:
                            s = self.slots[self.cur_slot]
                            if ev.code == E.ABS_MT_TRACKING_ID:
                                if ev.value < 0:
                                    if s["id"] >= 0: ups.append(s["id"])
                                else:
                                    downs.append(ev.value)
                                s["id"] = ev.value
                            elif ev.code == E.ABS_MT_POSITION_X:
                                s["x"] = ev.value
                            elif ev.code == E.ABS_MT_POSITION_Y:
                                s["y"] = ev.value
                    elif ev.type == E.EV_KEY and ev.code == E.BTN_LEFT:
                        self.clickpad_down = bool(ev.value)
                        if self.grabbed:
                            self.press(self.code(self.cfg.get("clickpad_key")), bool(ev.value))
                    elif ev.type == E.EV_SYN and ev.code == E.SYN_REPORT:
                        self.frame(downs, ups)
                        downs, ups = [], []
                    elif ev.type == E.EV_SYN and ev.code == E.SYN_DROPPED:
                        downs, ups = [], []

    def state(self):
        with self.lock:
            f = []
            for s in self.slots:
                if s["id"] >= 0:
                    x, y = self.norm(s)
                    role = "aim" if s["id"] == self.primary else ""
                    k = self.finger_key.get(s["id"])
                    if k is not None: role = E.KEY.get(k, E.BTN.get(k, str(k)))
                    if isinstance(role, list): role = role[0]
                    f.append({"x": x, "y": y, "role": role})
            return {"enabled": self.grabbed, "fingers": f,
                    "cursor": self.last_out, "clickpad": self.clickpad_down}


M = None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/":
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/config":
            info = {"tp_w": M.xi.max - M.xi.min, "tp_h": M.yi.max - M.yi.min,
                    "tp_res_x": M.xi.resolution or 1, "tp_res_y": M.yi.resolution or 1,
                    "device": M.dev.name}
            info["path"] = M.dev.path
            return self.send(200, json.dumps({"cfg": M.cfg, "info": info}))
        if self.path == "/api/devices":
            return self.send(200, json.dumps({"devices": list_touch_devices(),
                                              "current": M.dev.path}))
        if self.path == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"data: " + json.dumps(M.state()).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(1 / 60)
            except (BrokenPipeError, ConnectionResetError):
                return
        self.send(404, "{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.send(400, '{"error":"bad json"}')
        if self.path == "/api/config":
            M.update_cfg(data)
            return self.send(200, json.dumps({"cfg": M.cfg}))
        if self.path == "/api/enable":
            M.set_enabled(bool(data.get("enabled")))
            return self.send(200, json.dumps({"enabled": M.grabbed}))
        self.send(404, "{}")


def main():
    global M
    M = Mapper()
    print(f"web UI: http://127.0.0.1:{PORT}")
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        M.run()
    except KeyboardInterrupt:
        pass
    finally:
        M.set_enabled(False, save=False)


if __name__ == "__main__":
    main()

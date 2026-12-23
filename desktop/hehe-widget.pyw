"""Hehe.. Cells widget for Windows: a small always-on-top tab showing how many tasks are due today.

Hover = today's list, click = open the app, drag = move it, right-click = menu.
It only reads the list the app writes to users/{uid}/widget/today; what is due is worked out in index.html.
Plain Python 3 + tkinter, nothing to install. Settings: ~/.hehe-widget/settings.json (the sign-in in it is
encrypted by Windows for this user account).
"""
import base64, ctypes, datetime as dt, glob, hmac, json, os, queue, re, secrets, subprocess, sys, threading, time
import tkinter as tk
import urllib.error, urllib.parse, urllib.request, webbrowser, winreg
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer

APP = "https://0nestop.github.io/hehe-cells/"
API_KEY = "AIzaSyBi-vXIdpNdFlbssGM5c9HWbGqzhbYSSMs"  # names the Firebase project; not a secret (see cloud.js)
TOKEN_URL = "https://securetoken.googleapis.com/v1/token?key=" + API_KEY
DOC_URL = "https://firestore.googleapis.com/v1/projects/hehecells/databases/(default)/documents/users/%s/widget/today"
HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.environ.get("HEHE_WIDGET_DIR") or os.path.join(os.path.expanduser("~"), ".hehe-widget")
SETTINGS = os.path.join(STORE, "settings.json")
REFRESH_SEC = 60        # how often it looks for changes
HOVER_SHUT_MS = 350     # the list closes this long after the pointer leaves
MAX_ROWS = 14           # rows in the open list; the rest are counted
LATE_KINDS = {"media", "treat", "harv", "rem", "seed"}  # these stay on the list as overdue

LIGHT = dict(bg="#fbf9fe", fg="#1d1430", muted="#6a5f80", line="#ddd3ee", tint="#ece4fa", hi="#4a2a87", warn="#b42339",
             ok="#1f7a4a", media="#d6336c", treat="#6b3fc0", harv="#2b8a3e", seed="#a86a00", conf="#2f6db5", rem="#6a5f80")
LIGHT["pass"] = "#4a2a87"
DARK = dict(bg="#141019", fg="#ece6f7", muted="#a69cbc", line="#352b47", tint="#2a2140", hi="#b89cf2", warn="#ff8a9a",
            ok="#6fd194", media="#ff8fb8", treat="#c4a8ff", harv="#69db7c", seed="#f2c14e", conf="#8ab8ff", rem="#a69cbc")
DARK["pass"] = "#b89cf2"

user32, kernel32, crypt32 = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.crypt32


# ---------- small Windows helpers ----------
class Blob(ctypes.Structure):
    _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(fn, data):
    src, out = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))), Blob()
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError("Windows couldn't protect the sign-in")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        kernel32.LocalFree(ctypes.cast(out.p, ctypes.c_void_p))


def lock(text):
    return base64.b64encode(_dpapi(crypt32.CryptProtectData, text.encode())).decode()


def unlock(text):
    try:
        return _dpapi(crypt32.CryptUnprotectData, base64.b64decode(text)).decode()
    except (OSError, ValueError):
        return ""


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def monitor(handle):
    info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(handle, ctypes.byref(info))
    return info


def work_area(x, y):
    """the usable part (without the taskbar) of the screen nearest to a point"""
    w = monitor(user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)).work
    return w.left, w.top, w.right, w.bottom


def full_screen_in_front():
    """a video, game or slideshow covers its whole screen"""
    h = user32.GetForegroundWindow()
    if not h:
        return False
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(h, name, 64)
    if name.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    r, m = wintypes.RECT(), monitor(user32.MonitorFromWindow(h, 2)).full
    user32.GetWindowRect(h, ctypes.byref(r))
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def dark_mode():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def app_shortcut():
    """the installed app's own Start menu shortcut, if there is one"""
    for base in (os.environ.get("APPDATA", ""), os.environ.get("PROGRAMDATA", "")):
        found = glob.glob(os.path.join(base, r"Microsoft\Windows\Start Menu\Programs", "**", "Hehe.. Cells.lnk"), recursive=True)
        if found:
            return found[0]
    return None


def open_app():
    link = app_shortcut()
    if link:
        try:
            os.startfile(link)
            return
        except OSError:
            pass
    webbrowser.open(APP + "#today")


def open_in_app_browser(url):
    """open a page in the browser (and profile) the app was installed from, since that one is signed in"""
    link = app_shortcut()
    if link:
        try:
            with open(link, "rb") as f:
                raw = f.read()
            text = raw.decode("utf-16-le", "ignore") + raw[1:].decode("utf-16-le", "ignore") + raw.decode("latin-1")
            exe = "msedge.exe" if "msedge" in text else "chrome.exe"
            path = ""
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    path = path or winreg.QueryValue(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe)
                except OSError:
                    pass
            prof = re.search(r'--profile-directory="?([\w ]+?)"?(?= --|\0|")', text)
            if path:
                subprocess.Popen([path] + (["--profile-directory=" + prof.group(1)] if prof else []) + [url])
                return
        except OSError:
            pass
    webbrowser.open(url)


STARTUP = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "Hehe Cells widget.lnk")


def set_startup(on):
    if not on:
        if os.path.exists(STARTUP):
            os.remove(STARTUP)
        return
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    env = dict(os.environ, HW_LNK=STARTUP, HW_EXE=exe if os.path.exists(exe) else sys.executable, HW_PY=os.path.abspath(__file__))
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:HW_LNK);$s.TargetPath=$env:HW_EXE;"
                    "$s.Arguments='\"'+$env:HW_PY+'\"';$s.Save()"], env=env, creationflags=0x08000000, timeout=30)


# ---------- the schedule ----------
class Stop(Exception):
    """something only the owner can fix; the text is shown on the widget"""


def http(url, data=None, headers=None):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None, headers=headers or {})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


class Source:
    """signs in with the kept key and reads the list"""
    def __init__(self, key):
        self.key, self.token, self.uid, self.until = key, "", "", 0

    def fetch(self):
        if time.time() > self.until:
            try:
                r = http(TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": self.key})
            except urllib.error.HTTPError as e:
                if e.code == 400:
                    raise Stop("Signed out. Right-click → Connect")
                raise
            self.token, self.uid, self.until = r["id_token"], r["user_id"], time.time() + int(r["expires_in"]) - 300
        try:
            doc = http(DOC_URL % self.uid, headers={"Authorization": "Bearer " + self.token})
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise Stop("Open the app once to fill this in")
            if e.code == 403:
                raise Stop("No access. Check the account")
            if e.code == 401:
                self.until = 0
            raise
        return json.loads(doc["fields"]["j"]["stringValue"])


def midnight(day):
    return dt.datetime.combine(day, dt.time()).timestamp() * 1000


def sort_out(data, now=None):
    """(overdue, today, {day: items}) for the current date"""
    today = (now or dt.datetime.now()).date()
    late, due, later = [], [], {}
    for i in (data or {}).get("items", []):
        day = dt.datetime.fromtimestamp(i["d"] / 1000).date()
        if day < today:
            if i["k"] in LATE_KINDS:
                late.append(i)
        elif day == today:
            due.append(i)
        elif (day - today).days <= 7:
            later.setdefault(day, []).append(i)
    return late, due, later


def clock(ms):
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%I:%M %p").lstrip("0").lower()


# ---------- connecting ----------
class Pairing:
    """waits, on this computer only, for the app's page to send its sign-in after the owner presses Connect there"""
    def __init__(self, done):
        nonce, outer = secrets.token_urlsafe(24), self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, text):
                body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Hehe.. Cells widget"
                        "</title><body style='font:18px system-ui;background:#fbf9fe;color:#1d1430;padding:48px'>" + text).encode()
                self.send_response(code)
                for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(404, "Nothing here.")

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                if self.path != "/connect" or self.headers.get("Host") != "127.0.0.1:%d" % outer.port or not 0 < n < 9000:
                    return self.reply(404, "Nothing here.")
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace")).items()}
                if not hmac.compare_digest(form.get("nonce", "").encode(), nonce.encode()) or not form.get("key"):
                    return self.reply(403, "That didn't match. Right-click the widget and choose Connect again.")
                self.reply(200, "<b>Connected ✦</b><p>The widget now shows your schedule. You can close this tab.")
                done(form["key"], form.get("email", ""))
                outer.close()

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = "%s#widget=%d.%s" % (APP, self.port, nonce)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.timer = threading.Timer(600, self.close)
        self.timer.daemon = True
        self.timer.start()

    def close(self):
        self.timer.cancel()
        threading.Thread(target=lambda: (self.server.shutdown(), self.server.server_close()), daemon=True).start()


# ---------- the window ----------
class Widget:
    def __init__(self):
        self.set = {"x": None, "y": None, "key": "", "email": "", "data": None, "at": 0}
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                self.set.update(json.load(f))
        except (OSError, ValueError):
            pass
        key = unlock(self.set["key"]) if self.set["key"] else ""
        self.source = Source(key) if key else None
        self.problem, self.busy, self.last_try, self.pairing = "", False, 0, None
        self.inbox = queue.Queue()
        self.open, self.left_at, self.drag, self.hidden, self.menu_open = False, None, None, False, False
        self.shown = None

        self.root = r = tk.Tk()
        r.title("Hehe.. Cells widget")
        r.withdraw()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        self.px = max(1.0, r.winfo_fpixels("1i") / 96)
        self.icon = self.load_icon()
        self.frame = tk.Frame(r)
        self.frame.pack(fill="both", expand=True)
        if self.set["x"] is None:
            x0, y0, x1, y1 = work_area(0, 0)
            self.set["x"], self.set["y"] = x1 - self.s(24), y0 + self.s(90)
        r.bind("<ButtonPress-1>", self.press)
        r.bind("<B1-Motion>", self.move)
        r.bind("<ButtonRelease-1>", self.release)
        r.bind("<Button-3>", self.menu)
        self.draw()
        r.deiconify()
        r.update_idletasks()
        try:  # rounded corners on Windows 11
            hwnd = user32.GetAncestor(r.winfo_id(), 2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4)
        except (OSError, AttributeError):
            pass
        self.tick()
        self.slow_tick()

    def s(self, n):
        return round(n * self.px)

    def load_icon(self):
        try:
            img = tk.PhotoImage(file=os.path.join(HERE, "..", "icon-192.png"))
            return img.subsample(max(1, round(192 / self.s(24))))
        except tk.TclError:
            return None

    def save(self):
        try:
            os.makedirs(STORE, exist_ok=True)
            with open(SETTINGS + ".new", "w", encoding="utf-8") as f:
                json.dump(self.set, f)
            os.replace(SETTINGS + ".new", SETTINGS)
        except OSError:
            pass

    # ----- drawing -----
    def draw(self):
        if self.drag:  # redrawing now would drop the drag; slow_tick draws afterwards
            return
        c = DARK if dark_mode() else LIGHT
        late, due, later = sort_out(self.set["data"])
        now = dt.datetime.now()
        shown = json.dumps([self.open, c["bg"], self.problem, now.date().isoformat(), bool(self.source), late, due,
                            [(str(k), v) for k, v in later.items()], self.age() if self.open else "", (self.set["data"] or {}).get("done")])
        if shown == self.shown:
            return
        self.shown = shown
        for w in self.frame.winfo_children():
            w.destroy()
        self.root.configure(bg=c["hi"])
        self.frame.configure(bg=c["bg"], highlightthickness=1, highlightbackground=c["hi"])
        f = ("Segoe UI", 10)
        bold, small = ("Segoe UI Semibold", 10), ("Segoe UI", 9)

        head = tk.Frame(self.frame, bg=c["bg"], cursor="hand2")
        head.pack(fill="x", padx=self.s(8), pady=self.s(5))
        if self.icon:
            tk.Label(head, image=self.icon, bg=c["bg"], bd=0).pack(side="left", padx=(0, self.s(6)))

        def bit(text, colour, font=bold):
            tk.Label(head, text=text, bg=c["bg"], fg=colour, font=font, bd=0).pack(side="left", padx=(0, self.s(6)))
        if not self.source:
            bit("Right-click to connect", c["hi"])
        elif not self.set["data"]:
            bit(self.problem or "Loading…", c["warn"] if self.problem else c["muted"])
        else:
            bit("%d today" % len(due) if due else "Nothing due today", c["hi"] if due else c["muted"])
            if late:
                bit("%d overdue" % len(late), c["warn"])

        if self.open:
            self.draw_list(c, late, due, later, f, bold, small)
        self.place()

    def draw_list(self, c, late, due, later, f, bold, small):
        body = tk.Frame(self.frame, bg=c["bg"], cursor="hand2")
        body.pack(fill="both", expand=True, padx=self.s(10), pady=(0, self.s(8)))
        wide = self.s(300)
        tk.Frame(body, bg=c["line"], height=1, width=wide).pack(fill="x", pady=(0, self.s(4)))
        room = [MAX_ROWS]

        def heading(text, colour):
            tk.Label(body, text=text, bg=c["bg"], fg=colour, font=bold, bd=0).pack(anchor="w", pady=(self.s(4), 0))

        def rows(items, when):
            for i in items:
                if room[0] <= 0:
                    return
                room[0] -= 1
                row = tk.Frame(body, bg=c["bg"])
                row.pack(fill="x", pady=self.s(2))
                tk.Frame(row, bg=c.get(i["k"], c["muted"]), width=self.s(4)).pack(side="left", fill="y", padx=(0, self.s(8)))
                tk.Label(row, text=when(i), bg=c["bg"], fg=c["muted"], font=small, bd=0).pack(side="right", anchor="n", padx=(self.s(8), 0))
                words = tk.Frame(row, bg=c["bg"])
                words.pack(side="left", fill="x", expand=True)
                for text, colour, font in ((i["t"], c["fg"], f), (i["o"], c["muted"], small)):
                    if text:
                        tk.Label(words, text=text, bg=c["bg"], fg=colour, font=font, bd=0, justify="left", anchor="w",
                                 wraplength=self.s(215)).pack(anchor="w")

        total = len(late) + len(due)
        if not self.source:
            tk.Label(body, text="Right-click here and choose Connect to show your schedule.", bg=c["bg"], fg=c["fg"], font=f,
                     wraplength=wide, justify="left").pack(anchor="w")
            return
        if late:
            heading("Overdue", c["warn"])
            rows(late, lambda i: dt.datetime.fromtimestamp(i["d"] / 1000).strftime("%a %d %b").replace(" 0", " "))
        if self.set["data"]:
            heading(dt.date.today().strftime("Today, %A %d %B").replace(" 0", " "), c["hi"])
            done = self.set["data"].get("done", 0) if self.set["data"].get("day") == midnight(dt.date.today()) else 0
            if due:
                rows(due, lambda i: clock(i["d"]) if i.get("time") else "")
            else:
                tk.Label(body, text="All done for today ✦" if done else "Nothing due. Enjoy it ✦", bg=c["bg"], fg=c["muted"], font=f, bd=0).pack(anchor="w")
            if done:
                tk.Label(body, text="✓ %d done today" % done, bg=c["bg"], fg=c["ok"], font=small, bd=0).pack(anchor="w")
            if total > MAX_ROWS:
                tk.Label(body, text="+%d more in the app" % (total - MAX_ROWS), bg=c["bg"], fg=c["muted"], font=small, bd=0).pack(anchor="w")
            if later and room[0] > 0:  # the next day that has something
                day = min(later)
                gap = (day - dt.date.today()).days
                heading("Tomorrow" if gap == 1 else day.strftime("%A %d %B").replace(" 0", " "), c["muted"])
                rows(later[day][:4], lambda i: clock(i["d"]) if i.get("time") else "")
                if len(later[day]) > 4:
                    tk.Label(body, text="+%d more" % (len(later[day]) - 4), bg=c["bg"], fg=c["muted"], font=small, bd=0).pack(anchor="w")
        tk.Frame(body, bg=c["line"], height=1).pack(fill="x", pady=self.s(5))
        tk.Label(body, text=self.age() + "  ·  click to open the app", bg=c["bg"], fg=c["warn"] if self.problem else c["muted"],
                 font=small, bd=0, wraplength=wide, justify="left").pack(anchor="w")

    def age(self):
        data = self.set["data"]
        if data and time.time() * 1000 > data.get("end", 0):
            return "Open the app to refresh this"
        if self.problem:
            return self.problem
        return "Updated " + clock(self.set["at"] * 1000) if self.set["at"] else "Loading…"

    def place(self):
        """x, y = the corner nearest the screen's edge, so opening grows into the screen"""
        self.root.update_idletasks()
        w, h = self.frame.winfo_reqwidth(), self.frame.winfo_reqheight()
        x, y = self.set["x"], self.set["y"]
        x0, y0, x1, y1 = work_area(x, y)
        left = x - w if x > (x0 + x1) / 2 else x
        top = y - h if y > (y0 + y1) / 2 else y
        left, top = max(x0, min(left, x1 - w)), max(y0, min(top, y1 - h))
        self.root.geometry("%dx%d+%d+%d" % (w, h, left, top))

    # ----- mouse -----
    def press(self, e):
        self.drag = [e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y(), False]

    def move(self, e):
        d = self.drag
        if not d:
            return
        dx, dy = e.x_root - d[0], e.y_root - d[1]
        if not d[4] and abs(dx) + abs(dy) < self.s(6):
            return
        d[4] = True
        self.root.geometry("+%d+%d" % (d[2] + dx, d[3] + dy))

    def release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if not d[4]:
            if self.source:
                open_app()
                self.hurry = time.time() + 300  # you may be ticking things off: look more often for a while
            else:
                self.menu(e)
            return
        x, y, w, h = self.root.winfo_x(), self.root.winfo_y(), self.root.winfo_width(), self.root.winfo_height()
        x0, y0, x1, y1 = work_area(x + w // 2, y + h // 2)
        self.set["x"] = min(x + w, x1 - 1) if x + w / 2 > (x0 + x1) / 2 else x  # x1 itself is the next screen
        self.set["y"] = min(y + h, y1 - 1) if y + h / 2 > (y0 + y1) / 2 else y
        self.save()
        self.place()

    def menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Open Hehe.. Cells", command=open_app)
        if self.source:
            m.add_command(label="Refresh now", command=self.refresh)
        m.add_command(label="Connect again…" if self.source else "Connect…", command=self.connect)
        if self.source:
            m.add_command(label="Disconnect", command=self.disconnect)
        m.add_separator()
        on = tk.BooleanVar(value=os.path.exists(STARTUP))
        m.add_checkbutton(label="Start with Windows", variable=on, command=lambda: set_startup(on.get()))
        m.add_separator()
        m.add_command(label="Close widget", command=self.root.destroy)
        self.menu_open = True
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
            self.menu_open = False

    # ----- connecting and refreshing -----
    def connect(self):
        if self.pairing:
            self.pairing.close()
        self.pairing = Pairing(lambda key, email: self.inbox.put(("key", key, email)))
        open_in_app_browser(self.pairing.url)

    def disconnect(self):
        self.source, self.problem = None, ""
        self.set.update(key="", email="", data=None, at=0)
        self.save()
        self.draw()

    def refresh(self):
        if self.busy or not self.source:
            return
        self.busy, self.last_try, src = True, time.time(), self.source

        def work():
            try:
                self.inbox.put(("data", src, src.fetch()))
            except Stop as e:
                self.inbox.put(("problem", src, str(e)))
            except (OSError, ValueError, KeyError):  # no internet, or an odd answer: keep what we have
                self.inbox.put(("problem", src, "Can't connect right now"))
        threading.Thread(target=work, daemon=True).start()

    hurry = 0

    def tick(self):
        """7 times a second: hovering, and answers from the internet"""
        while True:
            try:
                kind, a, b = self.inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "key":
                self.source, self.problem, self.busy = Source(a), "", False
                self.set.update(key=lock(a), email=b, data=None, at=0)
                self.save()
                self.refresh()
            elif a is self.source:
                self.busy = False
                if kind == "data":
                    changed = b != self.set["data"]
                    self.set.update(data=b, at=time.time())
                    self.problem = ""
                    if changed:
                        self.save()
                else:
                    self.problem = b
            self.draw()
        if not self.drag and not self.menu_open and not self.hidden:
            x, y, r = self.root.winfo_pointerx(), self.root.winfo_pointery(), self.root
            over = r.winfo_x() <= x < r.winfo_x() + r.winfo_width() and r.winfo_y() <= y < r.winfo_y() + r.winfo_height()
            if over:
                self.left_at = None
                if not self.open:
                    self.open = True
                    if time.time() - self.last_try > 15:
                        self.refresh()
                    self.draw()
            elif self.open:
                self.left_at = self.left_at or time.time()
                if (time.time() - self.left_at) * 1000 > HOVER_SHUT_MS:
                    self.open, self.left_at = False, None
                    self.draw()
        self.root.after(140, self.tick)

    def slow_tick(self):
        """every second: refresh when due, new day, full-screen programs"""
        gap = 15 if time.time() < self.hurry else REFRESH_SEC
        if time.time() - self.last_try > gap:
            self.refresh()
        full = full_screen_in_front()
        if full != self.hidden:
            self.hidden = full
            if full:
                self.root.withdraw()
            else:
                self.root.deiconify()
                self.root.lift()
        if not self.drag:
            self.draw()
        self.root.after(1000, self.slow_tick)


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        pass
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW(None, False, "HeheCellsWidget" + os.environ.get("HEHE_WIDGET_DIR", "").replace("\\", "/"))
    if ctypes.get_last_error() != 183:  # 183 = one is already running
        Widget().root.mainloop()

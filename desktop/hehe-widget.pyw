"""Hehe.. Cells widget for Windows: the mascot, always on top.

He blinks, looks around and watches the pointer. Hover = today as a timeline (each shape is a task, the shape says what
kind, "now" moves down as the day passes), click = the full list and what's growing, a click anywhere else = just him
again. Drag = move, right-click = menu.
It only reads what the app writes to users/{uid}/widget/today; what is due is worked out in index.html.
Python 3 + tkinter + Pillow (draws the picture). Settings: ~/.hehe-widget/settings.json (the sign-in in it is
encrypted by Windows for this user account).
"""
import base64, ctypes, datetime as dt, glob, hmac, json, math, os, queue, random, re, secrets, subprocess, sys, threading, time
import tkinter as tk
import urllib.error, urllib.parse, urllib.request, webbrowser, winreg
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer

from PIL import Image, ImageDraw, ImageFont, ImageTk

APP = "https://0nestop.github.io/hehe-cells/"
API_KEY = "AIzaSyBi-vXIdpNdFlbssGM5c9HWbGqzhbYSSMs"  # names the Firebase project; not a secret (see cloud.js)
TOKEN_URL = "https://securetoken.googleapis.com/v1/token?key=" + API_KEY
DOC_URL = "https://firestore.googleapis.com/v1/projects/hehecells/databases/(default)/documents/users/%s/widget/today"
STORE = os.environ.get("HEHE_WIDGET_DIR") or os.path.join(os.path.expanduser("~"), ".hehe-widget")
SETTINGS = os.path.join(STORE, "settings.json")
REFRESH_SEC = 60        # how often it looks for changes
FRAME_MS = 33           # how often the face can move
HOVER_SHUT_MS = 350     # the timeline goes away this long after the pointer leaves
MAX_MARKS = 7           # shapes on the timeline; the rest are counted
SIZES = {"Small": .7, "Medium": .85, "Large": 1.0}  # the timeline, from the right-click menu
KEY = "#ff00fe"         # this colour is see-through in the timeline window
MAX_ROWS = 8            # tasks in the open list; the rest are counted
MAX_CELLS = 10          # flasks and experiments in it
LATE_KINDS = {"media", "treat", "harv", "rem", "seed"}  # these stay on the list as overdue

LIGHT = dict(bg="#fbf9fe", fg="#1d1430", muted="#6a5f80", line="#ddd3ee", tint="#ece4fa", hi="#4a2a87", flask="#c92a6a", exp="#178f93", warn="#b42339",
             ok="#1f7a4a", media="#d6336c", treat="#6b3fc0", harv="#2b8a3e", seed="#a86a00", conf="#2f6db5", rem="#6a5f80")
LIGHT["pass"] = "#4a2a87"
DARK = dict(bg="#141019", fg="#ece6f7", muted="#a69cbc", line="#352b47", tint="#2a2140", hi="#b89cf2", flask="#f4a6c3", exp="#8fe0e2", warn="#ff8a9a",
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


user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAsyncKeyState.restype = ctypes.c_short


def mouse_clicked():
    """a mouse button is down, or was since the last time this was asked"""
    return any([user32.GetAsyncKeyState(b) & 0x8001 for b in (1, 2, 4)])


def animations_on():
    """Windows Settings > Accessibility > Visual effects > Animation effects"""
    on = wintypes.BOOL(True)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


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


def fullness(cell, now=None):
    """lowest and highest % confluent right now, or None when the line's growth isn't known yet"""
    now = now or time.time() * 1000
    p = [min(100, g["p"] * 2 ** min(60, (now - g["at"]) / 3.6e6 / g["td"])) for g in cell.get("g", [])]
    return (round(min(p)), round(max(p))) if p else None


def clock(ms):
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%I:%M %p").lstrip("0").lower()


def short_clock(ms):
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%I:%M").lstrip("0")


# ---------- the timeline picture ----------
BIG = 3       # pictures are drawn this much too big and shrunk, so curves are smooth
CX, CY = 28, 24  # middle of the mascot, from the nearest edges of the picture
U = 44 / 54   # the mascot's own units (its 64 x 64 drawing in index.html) to ours


def shrink(img):
    """smooth inside; hard against the see-through part, or it would get a pink edge"""
    small = img.resize((img.width // BIG, img.height // BIG), Image.BOX)
    out = Image.new("RGB", small.size, KEY)
    out.paste(small.convert("RGB"), (0, 0), small.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
    return out


def draw_body(d, x, y, k):
    u = k * U

    def oval(a, b, rx, ry, **kw):
        d.ellipse((x + (a - rx) * u, y + (b - ry) * u, x + (a + rx) * u, y + (b + ry) * u), **kw)
    oval(0, 0, 26.3, 26.3, fill="#4a2a87")
    oval(0, 0, 23.7, 23.7, fill="#efe6ff")
    oval(14, -13, 3.6, 3.6, outline="#a48fcb", width=round(1.3 * u))
    oval(-14, 13, 2, 2, fill="#cbbde4")
    for side in (-15.5, 15.5):
        oval(side, 6, 3.4, 1.9, fill="#ffb0c4")
    for a in (18.1, 21.7):  # heart
        oval(a, -25.4, 2.1, 2.1, fill="#e5484d")
    d.polygon([(x + a * u, y + b * u) for a, b in ((16.2, -24.6), (23.6, -24.6), (19.9, -20))], fill="#e5484d")


def draw_face(d, x, y, k, dx, dy, lid):
    """dx, dy = where he looks; lid = how open the eyes are, 1 to .1"""
    u = k * U
    x, y = x + dx * u, y + dy * u
    for a in (-8.5, 8.5):
        for rx, ry, colour in ((5.6, 7.8 * lid, "#4a2a87"), (3.2, max(0, 7.8 * lid - 2.4), "#a98ce8")):
            if ry > 0:
                d.ellipse((x + (a - rx) * u, y + (-3 - ry) * u, x + (a + rx) * u, y + (-3 + ry) * u), fill=colour)
    for grow, colour in ((1, "#4a2a87"), (0, "#f5c518")):
        d.polygon([(x + a * u, y + b * u) for a, b in ((-2.6 - 1.5 * grow, -6.5 - .8 * grow), (2.6 + 1.5 * grow, -6.5 - .8 * grow), (0, 2 + 2.2 * grow))],
                  fill=colour)


def draw_picture(c, marks, now, late, note, line, names, flip, up, px):
    """The mascot, with the timeline if line is set, or only a note beside him. Returns (picture, piece of the big picture
    around him without a face, where that piece goes, x and y of his middle), all but the piece in screen pixels.
    marks = [(time in ms or None, kind, label, name)]; without a time they go at the end of the line.
    flip = labels to the left; up = the line goes up from him instead of down."""
    k = px * BIG

    def font(size, bold=True):
        for name in (("seguisb.ttf", "segoeuib.ttf") if bold else ("segoeui.ttf",)):
            try:
                return ImageFont.truetype(name, round(size * k))
            except OSError:
                pass
        return ImageFont.load_default(round(size * k))
    f_time, f_name, f_now = font(12), font(11, False), font(10.5)

    # rows down the line: "now" among the tasks, spaced by time but never squeezed or far apart
    y, placed, before = 48.0, [], None
    if line:
        rows = [("now", now, None)] + [("task", m[0], m) for m in marks if m[0] is not None]
        rows.sort(key=lambda r: (r[1], r[0] == "task"))
        rows += [("task", None, m) for m in marks if m[0] is None]
        for kind, at, m in rows:
            if before is None:
                y += 20 if kind == "now" else 24
            else:
                least = 38 if kind == before[0] == "task" else 30
                hours = (at - before[1]) / 3.6e6 if at is not None and before[1] is not None else 0
                y += min(80, max(least, hours * 16))
            placed.append((kind, y, m))
            before = (kind, at)
    end = y + 28 + (26 if note else 0)
    body, high = CY, end + 4 if line else CY + 26
    if line and up:  # the same rows, with him below them
        placed = [(kind, yy - 54, m) for kind, yy, m in placed]
        end -= 54
        body = end + 22
        high = body + 26

    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    def long(text, f):
        return measure.textlength(text, font=f) / k if text else 0

    def cut(text, limit):
        while long(text, f_name) > limit:
            text = text[:-2].rstrip() + "…"
        return text
    LABEL = 28  # the label boxes' text starts this far from the line
    texts, wide = [], 2 * CX
    for kind, yy, m in placed:
        name = cut(m[3], 190) if m and names else ""
        texts.append(name)
        if kind == "now":
            wide = max(wide, CX + 24 + long("now", f_now) + 14)
        else:
            wide = max(wide, CX + LABEL + long(m[2], f_time) + (long(name, f_name) + 7 if name else 0) + 12)
    aside = 12 if line else 30  # where a note starts: beside the line, or beside him
    if note:
        wide = max(wide, CX + aside + long(note, f_now) + 20)
    W, HT = math.ceil((wide + 2) * px) * BIG, math.ceil(high * px) * BIG
    cx = W / k - CX if flip else CX

    img = Image.new("RGBA", (W, HT), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    X = lambda v: (cx - v if flip else cx + v) * k  # v = distance from the line, towards the labels

    def box(x0, y0, x1, y1, **kw):
        a, b = sorted((X(x0), X(x1)))
        d.rounded_rectangle((a, y0 * k, b, y1 * k), **kw)

    def words(at, yy, text, f, colour):
        d.text((X(at + (long(text, f) if flip else 0)), yy * k), text, font=f, fill=colour, anchor="lm")
    edge = round(2 * k)

    if line:  # with a thin edge so it shows on any background; the part of the day that's gone is paler
        now_y = next(yy for kind, yy, m in placed if kind == "now")
        y0, y1 = (2, body) if up else (body, end)
        half = 4.2
        d.rounded_rectangle((cx * k - 5.6 * k, y0 * k, cx * k + 5.6 * k, y1 * k), radius=5.6 * k, fill=c["bg"])
        d.rounded_rectangle((cx * k - half * k, (y0 + 1.4) * k, cx * k + half * k, (y1 - 1.4) * k), radius=half * k, fill=c["hi"])
        if now_y - y0 > 7:
            d.rounded_rectangle((cx * k - half * k, (y0 + 1.4) * k, cx * k + half * k, now_y * k), radius=half * k, fill=c["muted"],
                                corners=(True, True, False, False))
    for (kind, yy, m), name in zip(placed, texts):
        if kind == "now":
            d.rounded_rectangle((*(min(X(-15), X(15)), (yy - 3) * k), max(X(-15), X(15)), (yy + 3) * k), radius=3 * k, fill=c["warn"])
            box(18, yy - 8.5, 18 + long("now", f_now) + 12, yy + 8.5, radius=8 * k, fill=c["warn"])
            words(24, yy - .5, "now", f_now, c["bg"])
            continue
        colour = c.get(m[1], c["muted"])
        gone = m[0] is not None and m[0] < now
        right = LABEL - 8 + long(m[2], f_time) + (long(name, f_name) + 7 if name else 0) + 16
        box(0, yy - 13, right, yy + 13, radius=5 * k, fill=c["bg"], outline=c["warn"] if gone else colour, width=edge)
        words(LABEL - 6, yy - .5, m[2], f_time, c["warn"] if gone else c["fg"])
        if name:
            words(LABEL + 1 + long(m[2], f_time), yy - .5, name, f_name, c["muted"])
        draw_mark(d, m[1], cx * k, yy * k, k, colour, c["bg"])
    if note:
        yy = placed[-1][1] + 30 if line else body
        box(aside, yy - 11, aside + long(note, f_now) + 18, yy + 11, radius=10 * k, fill=c["bg"], outline=c["hi"], width=edge)
        words(aside + 9, yy - .5, note, f_now, c["hi"])

    draw_body(d, cx * k, body * k, k)
    if late:  # tasks left over from earlier days
        bx, by, rad = cx * k - 18 * k, (body - 15) * k, 9 * k
        d.ellipse((bx - rad, by - rad, bx + rad, by + rad), fill=c["warn"], outline=c["bg"], width=round(1.5 * k))
        d.text((bx, by - .5 * k), str(min(late, 99)), font=f_now, fill=c["bg"], anchor="mm")

    at = [max(0, math.floor((v - 20) * px)) for v in (cx, body)]  # the face never leaves this square
    size = math.ceil(40 * px) + 1
    piece = img.crop((at[0] * BIG, at[1] * BIG, (at[0] + size) * BIG, (at[1] + size) * BIG))
    return shrink(img), piece, at, round(cx * px), round(body * px)


def draw_mark(d, kind, x, y, k, colour, edge):
    """one shape per kind of task"""
    w = round(2 * k)

    def poly(points):
        pts = [(x + a * k, y + b * k) for a, b in points]
        d.polygon([(x + a * 1.22 * k, y + b * 1.22 * k) for a, b in points], fill=edge)
        d.polygon(pts, fill=colour)
    if kind == "treat":                                   # diamond
        poly([(0, -14), (14, 0), (0, 14), (-14, 0)])
    elif kind == "harv":                                  # triangle
        poly([(0, -13), (13.5, 11), (-13.5, 11)])
    elif kind == "pass":                                  # hexagon
        poly([(-7, -12), (7, -12), (14, 0), (7, 12), (-7, 12), (-14, 0)])
    elif kind == "media":                                 # drop
        for grow, fill in ((2.2, edge), (0, colour)):
            r = 9.5 + grow
            d.ellipse((x - r * k, y + (3 - r) * k, x + r * k, y + (3 + r) * k), fill=fill)
            d.polygon([(x, y - (15 + grow * 1.5) * k), (x + (8.6 + grow) * k, y - 1 * k), (x - (8.6 + grow) * k, y - 1 * k)], fill=fill)
    elif kind == "conf":                                  # circle
        d.ellipse((x - 12 * k, y - 12 * k, x + 12 * k, y + 12 * k), fill=colour, outline=edge, width=w)
    else:                                                 # square: seeding, reminders
        d.rounded_rectangle((x - 13 * k, y - 13 * k, x + 13 * k, y + 13 * k), radius=2 * k, fill=colour, outline=edge, width=w)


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
        self.set = {"mx": None, "my": None, "key": "", "email": "", "data": None, "at": 0, "size": "Small"}  # mx, my = middle of the mascot
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                self.set.update(json.load(f))
        except (OSError, ValueError):
            pass
        key = unlock(self.set["key"]) if self.set["key"] else ""
        self.source = Source(key) if key else None
        self.problem, self.busy, self.last_try, self.pairing = "", False, 0, None
        self.inbox = queue.Queue()
        self.open, self.over, self.left_at, self.drag, self.hidden, self.menu_open = False, False, None, None, False, False
        self.shown = self.card_shown = self.face_shown = None
        self.look, self.pointer, self.moved, self.blink, self.born = [0.0, 0.0], None, 0, time.time() + 3, time.time()

        self.root = r = tk.Tk()
        r.title("Hehe.. Cells widget")
        r.withdraw()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-transparentcolor", KEY)
        r.configure(bg=KEY)
        self.px = max(1.0, r.winfo_fpixels("1i") / 96)
        self.pic = tk.Canvas(r, bd=0, highlightthickness=0, bg=KEY, cursor="hand2")
        self.pic.pack(fill="both", expand=True)
        self.back, self.front = self.pic.create_image(0, 0, anchor="nw"), self.pic.create_image(0, 0, anchor="nw")
        if self.set.get("mx") is None:
            x0, y0, x1, y1 = work_area(0, 0)
            self.set["mx"], self.set["my"] = x1 - self.s(60), y0 + self.s(110)
        r.bind("<ButtonPress-1>", self.press)
        r.bind("<B1-Motion>", self.move)
        r.bind("<ButtonRelease-1>", self.release)
        r.bind("<Button-3>", self.menu)

        self.card = tk.Toplevel(r)  # the details
        self.card.withdraw()
        self.card.overrideredirect(True)
        self.card.attributes("-topmost", True)
        self.frame = tk.Frame(self.card)
        self.frame.pack(fill="both", expand=True)
        self.draw()
        r.deiconify()
        self.card.update_idletasks()
        try:  # rounded corners on Windows 11
            hwnd = user32.GetAncestor(self.card.winfo_id(), 2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(ctypes.c_int(2)), 4)
        except (OSError, AttributeError):
            pass
        self.tick()
        self.slow_tick()

    def s(self, n):
        return round(n * self.px)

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
        self.draw_line(c, late, due)
        self.draw_card(c, late, due, later)

    def draw_line(self, c, late, due):
        now, line, extra, note = time.time() * 1000, False, 0, ""
        timed = sorted((i for i in due if i.get("time")), key=lambda i: i["d"])
        marks = [(i["d"], i["k"], short_clock(i["d"]), i["t"]) for i in timed]
        marks += [(None, i["k"], "today", i["t"]) for i in due if not i.get("time")]
        if not self.source:
            note = "right-click to connect"
        elif self.over or self.open:  # otherwise it's just him
            if not self.set["data"]:
                note = self.problem or "loading…"
            elif now > self.set["data"].get("end", 0):
                note = "open the app"
            elif not due:
                done = self.set["data"].get("done") and self.set["data"].get("day") == midnight(dt.date.today())
                note = "%d overdue" % len(late) if late else "all done!" if done else "nothing due"
            else:
                line, extra = True, len(marks) - MAX_MARKS
                note = "+%d more" % extra if extra > 0 else ""
        x0, y0, x1, y1 = work_area(self.set["mx"], self.set["my"])
        flip = self.set["mx"] > (x0 + x1) / 2  # labels point into the screen
        args = (marks[:MAX_MARKS] if line else [], len(late), note, line, not self.open, flip)
        shown = json.dumps([args, c["bg"], int(now // 60000) if line else 0, self.set["size"], self.set["mx"], self.set["my"], x0, y0, x1, y1])
        if shown == self.shown:
            return
        self.shown = shown
        for up in (False, True):  # up only when there's no room below him, but there is above
            made = draw_picture(c, args[0], now, args[1], note, line, args[4], flip, up, self.px * SIZES.get(self.set["size"], .7))
            if up and self.set["my"] - made[4] < y0:
                break
            img, self.piece, spot, cx, cy = made
            self.up = up
            if not line or self.set["my"] - cy + img.height <= y1:
                break
        self.photo = ImageTk.PhotoImage(img)
        self.pic.itemconfigure(self.back, image=self.photo)
        self.pic.coords(self.front, *spot)
        left = max(x0, min(self.set["mx"] - cx, x1 - img.width))
        top = max(y0, min(self.set["my"] - cy, y1 - img.height))
        self.at = (left, top, img.width, img.height, cx, cy, flip)
        self.face_shown = None
        self.draw_eyes()
        self.root.geometry("%dx%d+%d+%d" % (img.width, img.height, left, top))

    def draw_eyes(self):
        """the face alone, only when it changed"""
        k = self.px * SIZES.get(self.set["size"], .7) * BIG
        since = time.time() - self.blink  # a blink takes .24 s
        if since > .24:
            self.blink = time.time() + random.uniform(3, 9)
        lid = 1 - .9 * (1 - abs(since - .12) / .12) if 0 <= since <= .24 and self.lively else 1
        shown = (round(self.look[0] * k * U), round(self.look[1] * k * U), round(lid, 1))
        if shown == self.face_shown:
            return
        self.face_shown = shown
        spot = self.pic.coords(self.front)
        img = self.piece.copy()
        draw_face(ImageDraw.Draw(img), (self.at[4] - spot[0]) * BIG, (self.at[5] - spot[1]) * BIG, k, *self.look, lid)
        self.eyes = ImageTk.PhotoImage(shrink(img))
        self.pic.itemconfigure(self.front, image=self.eyes)

    lively = settled = True

    def watch(self, x, y):
        """he looks at the pointer while it moves, and around the room when it rests"""
        now = time.time()
        if (x, y) != self.pointer:
            self.pointer, self.moved = (x, y), now
        to = (0, 0)
        if now - self.moved < 4:
            dx, dy = x - self.root.winfo_x() - self.at[4], y - self.root.winfo_y() - self.at[5]
            far = math.hypot(dx, dy)
            if far > 1:
                pull = min(1, far / self.s(160))
                to = dx / far * pull * 5, dy / far * pull * 5
        elif self.lively:
            t = (now - self.born) % 17
            to = next((p for a, b, p in ((4, 5, (-2.6, 0)), (5.2, 6.2, (2.6, 0)), (10.5, 11.3, (0, -2.4)), (11.6, 12.2, (0, 1.8))) if a <= t < b), (0, 0))
        ease = .3 if self.lively else 1
        self.look = [a + (b - a) * ease if abs(b - a) > .02 else b for a, b in zip(self.look, to)]
        self.settled = self.look == list(to)
        self.draw_eyes()

    def draw_card(self, c, late, due, later):
        if not self.open:
            if self.card_shown:
                self.card_shown = None
                self.card.withdraw()
            return
        shown = json.dumps([c["bg"], self.problem, dt.date.today().isoformat(), bool(self.source), late, due,
                            [(str(k), v) for k, v in later.items()], self.age(), (self.set["data"] or {}).get("done"), self.at,
                            [(i, fullness(i)) for i in (self.set["data"] or {}).get("cells", [])]])
        if shown == self.card_shown:
            return
        fresh, self.card_shown = self.card_shown is None, shown
        for w in self.frame.winfo_children():
            w.destroy()
        self.frame.configure(bg=c["bg"], highlightthickness=1, highlightbackground=c["hi"])
        self.draw_list(c, late, due, later, ("Segoe UI", 10), ("Segoe UI Semibold", 10), ("Segoe UI", 9))
        self.card.update_idletasks()
        w, h = self.frame.winfo_reqwidth(), self.frame.winfo_reqheight()
        left, top, tw, th, cx, cy, flip = self.at
        x0, y0, x1, y1 = work_area(self.set["mx"], self.set["my"])
        x = left - w - self.s(6) if flip else left + tw + self.s(6)
        self.card.geometry("%dx%d+%d+%d" % (w, h, max(x0, min(x, x1 - w)), max(y0, min(top + th - h if self.up else top, y1 - h))))
        if fresh and not self.hidden:
            self.card.deiconify()
            self.card.lift()

    def draw_list(self, c, late, due, later, f, bold, small):
        body = tk.Frame(self.frame, bg=c["bg"])
        body.pack(fill="both", expand=True, padx=self.s(10), pady=self.s(8))
        wide = self.s(300)
        tk.Frame(body, bg=c["bg"], height=1, width=wide).pack(fill="x")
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
            tk.Label(body, text="Right-click the mascot and choose Connect to show your schedule.", bg=c["bg"], fg=c["fg"], font=f,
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
            self.draw_cells(body, c, f, bold, small, heading)
            if later and room[0] > 0:  # the next day that has something
                day = min(later)
                gap = (day - dt.date.today()).days
                heading("Tomorrow" if gap == 1 else day.strftime("%A %d %B").replace(" 0", " "), c["muted"])
                rows(later[day][:4], lambda i: clock(i["d"]) if i.get("time") else "")
                if len(later[day]) > 4:
                    tk.Label(body, text="+%d more" % (len(later[day]) - 4), bg=c["bg"], fg=c["muted"], font=small, bd=0).pack(anchor="w")
        tk.Frame(body, bg=c["line"], height=1).pack(fill="x", pady=self.s(5))
        foot = tk.Frame(body, bg=c["bg"])
        foot.pack(fill="x")
        tk.Label(foot, text=self.age(), bg=c["bg"], fg=c["warn"] if self.problem else c["muted"], font=small, bd=0).pack(side="left")
        go = tk.Label(foot, text="Open the app", bg=c["hi"], fg=c["bg"], font=bold, bd=0, padx=self.s(10), pady=self.s(4), cursor="hand2")
        go.pack(side="right")
        go.bind("<ButtonRelease-1>", lambda e: self.go())

    def draw_cells(self, body, c, f, bold, small, heading):
        """flasks and experiments, with how full they are by now"""
        cells, now = self.set["data"].get("cells"), dt.date.today()
        heading("Growing now", c["hi"])
        if not cells:
            tk.Label(body, text="No flasks or experiments growing." if cells is not None else "Open the app once to show your cultures here.",
                     bg=c["bg"], fg=c["muted"], font=f, bd=0).pack(anchor="w")
            return
        unknown = False
        for i in cells[:MAX_CELLS]:
            colour, full = c["flask"] if i["k"] in ("flask", "dish") else c["exp"], fullness(i)
            row = tk.Frame(body, bg=c["bg"])
            row.pack(fill="x", pady=self.s(2))
            tk.Frame(row, bg=colour, width=self.s(4)).pack(side="left", fill="y", padx=(0, self.s(8)))
            side = tk.Frame(row, bg=c["bg"])
            side.pack(side="right", padx=(self.s(8), 0))
            if full:
                ready = full[1] >= self.set["data"].get("target", 90)
                text = "~%d%%" % full[0] if full[0] == full[1] else "~%d–%d%%" % full
                tk.Label(side, text=text, bg=c["bg"], fg=c["seed"] if ready else c["fg"], font=bold, bd=0).pack(anchor="e")
                bar = tk.Frame(side, bg=c["line"], width=self.s(64), height=self.s(5))
                bar.pack(anchor="e")
                tk.Frame(bar, bg=c["seed"] if ready else colour).place(x=0, y=0, relheight=1, relwidth=full[1] / 100)
            else:
                unknown = True
                tk.Label(side, text="?%", bg=c["bg"], fg=c["muted"], font=bold, bd=0).pack(anchor="e")
            words = tk.Frame(row, bg=c["bg"])
            words.pack(side="left", fill="x", expand=True)
            day = (now - dt.datetime.fromtimestamp(i["at"] / 1000).date()).days
            for text, fg, font in ((i["n"], c["fg"], f), ("%s · day %d" % (i["s"], day), c["muted"], small)):
                tk.Label(words, text=text, bg=c["bg"], fg=fg, font=font, bd=0, justify="left", anchor="w", wraplength=self.s(200)).pack(anchor="w")
        if len(cells) > MAX_CELLS:
            tk.Label(body, text="+%d more in the app" % (len(cells) - MAX_CELLS), bg=c["bg"], fg=c["muted"], font=small, bd=0).pack(anchor="w")
        if unknown:
            tk.Label(body, text="?% = the app learns this once you log a passage with a cell count.", bg=c["bg"], fg=c["muted"], font=small,
                     bd=0, wraplength=self.s(300), justify="left").pack(anchor="w")

    def age(self):
        data = self.set["data"]
        if data and time.time() * 1000 > data.get("end", 0):
            return "Open the app to refresh this"
        if self.problem:
            return self.problem
        return "Updated " + clock(self.set["at"] * 1000) if self.set["at"] else "Loading…"

    # ----- mouse -----
    def go(self):
        self.open = False
        self.draw()
        open_app()
        self.hurry = time.time() + 300  # you may be ticking things off: look more often for a while

    def press(self, e):
        self.drag = [e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y(), False]

    def move(self, e):
        d = self.drag
        if not d:
            return
        dx, dy = e.x_root - d[0], e.y_root - d[1]
        if not d[4] and abs(dx) + abs(dy) < self.s(6):
            return
        if not d[4]:
            d[4], self.open = True, False
            self.card_shown = None
            self.card.withdraw()
        self.root.geometry("+%d+%d" % (d[2] + dx, d[3] + dy))

    def release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if d[4]:
            self.set["mx"], self.set["my"] = self.root.winfo_x() + self.at[4], self.root.winfo_y() + self.at[5]
            self.save()
        elif self.source:
            self.open = not self.open
            if self.open and time.time() - self.last_try > 15:
                self.refresh()
        else:
            self.menu(e)
        self.shown = None
        self.draw()

    def menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Open Hehe.. Cells", command=open_app)
        if self.source:
            m.add_command(label="Refresh now", command=self.refresh)
        m.add_command(label="Connect again…" if self.source else "Connect…", command=self.connect)
        if self.source:
            m.add_command(label="Disconnect", command=self.disconnect)
        m.add_separator()
        sizes, size = tk.Menu(m, tearoff=0), tk.StringVar(value=self.set["size"])
        for name in SIZES:
            sizes.add_radiobutton(label=name, value=name, variable=size, command=lambda n=name: self.resize(n))
        m.add_cascade(label="Size", menu=sizes)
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

    def resize(self, name):
        self.set["size"] = name
        self.save()
        self.draw()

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
        """up to 30 times a second: his eyes, hovering, clicks elsewhere, and answers from the internet"""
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
        clicked = mouse_clicked()  # asked every time, so an old click is never mistaken for a new one
        if not self.menu_open and not self.hidden:
            x, y, r = self.root.winfo_pointerx(), self.root.winfo_pointery(), self.root
            self.watch(x, y)
            if clicked and (self.open or self.over) and not self.drag and not self.mine(x, y):
                self.open = self.over = False
                self.left_at = None
                self.draw()
            elif not self.drag:
                over = r.winfo_x() <= x < r.winfo_x() + r.winfo_width() and r.winfo_y() <= y < r.winfo_y() + r.winfo_height()
                if over:
                    self.left_at = None
                    if not self.over and self.mine(x, y):
                        self.over = True
                        self.draw()
                elif self.over:
                    self.left_at = self.left_at or time.time()
                    if (time.time() - self.left_at) * 1000 > HOVER_SHUT_MS:
                        self.over, self.left_at = False, None
                        self.draw()
        calm = time.time() - self.moved > 5 and time.time() < self.blink - .1 and self.settled
        self.root.after(100 if calm else FRAME_MS, self.tick)  # slower while nothing moves, to save power

    def mine(self, x, y):
        """is the thing under this point the widget? (its see-through parts aren't)"""
        top = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)
        return bool(top) and top in [user32.GetAncestor(w.winfo_id(), 2) for w in (self.root, self.card)]

    def slow_tick(self):
        """every second: refresh when due, new day, full-screen programs"""
        gap = 15 if time.time() < self.hurry else REFRESH_SEC
        if time.time() - self.last_try > gap:
            self.refresh()
        self.lively = animations_on()
        full = full_screen_in_front()
        if full != self.hidden:
            self.hidden = full
            if full:
                self.root.withdraw()
                self.card.withdraw()
            else:
                self.root.deiconify()
                self.root.lift()
                self.card_shown = None  # shown again by draw() if it was open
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

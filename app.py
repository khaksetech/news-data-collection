"""
Market News Hub - your own free market news and data collector.

Run it with:  python app.py
It needs Python 3.9 or newer and nothing else (no pip install).
It opens a page in your browser. The page and your data stay on this computer.
"""
import hashlib
import hmac
import json
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote_plus, urlparse

import collector
import exporter
import store
import tagger

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("HUB_PORT", "8777"))
# A hosting website sets PORT. Then the app is on the internet, so it must have a password.
ONLINE = bool(os.environ.get("PORT"))
USER = os.environ.get("HUB_USER", "admin")
PASSWORD = os.environ.get("HUB_PASSWORD", "")
LOCKED = ONLINE or bool(PASSWORD)  # show the login page
KEY = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode("utf-8"), b"market-news-hub", 200000) if LOCKED else b""
STAY = 30 * 86400  # stay signed in for 30 days
_guess = threading.Lock()


def ticket(until):
    """A signed sign-in ticket. It stops working when the password changes."""
    text = "%d" % until
    return text + "." + hmac.new(KEY, (USER + "|" + text).encode("utf-8"), "sha256").hexdigest()


def ticket_ok(value):
    until = value.partition(".")[0]
    return until.isascii() and until.isdigit() and len(until) < 12 and int(until) > time.time() and hmac.compare_digest(ticket(int(until)).encode(), value.encode("utf-8", "replace"))


# ---------------------------------------------------------------- automatic runs
def auto_loop():
    """Collect on start, then again every N minutes while the app is open."""
    while True:
        try:
            minutes = int(store.settings().get("auto_minutes", 30) or 0)
            last = float(store.get_meta("last_run", "0"))
            if minutes and time.time() - last >= minutes * 60:
                collector.run()
        except Exception as err:  # one bad run must not stop the next one
            print("Collecting had a problem: %s" % err)
        time.sleep(15)


# ---------------------------------------------------------------- changes from the page
def clean(value, limit=80):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def add_asset(body):
    name = clean(body.get("name"), 30)
    group = body.get("group")
    words = [w for w in (clean(w, 60) for w in str(body.get("words") or "").split(",")) if w]
    if not name or group not in tagger.GROUPS:
        raise ValueError("Please give a name and choose a group.")
    cfg = store.settings()
    if any(a["name"].lower() == name.lower() for a in cfg["assets"]):
        raise ValueError(name + " is already in your list.")
    asset = {
        "name": name, "label": words[0] if words else name, "group": group,
        "words": words, "tickers": [name], "yahoo": clean(body.get("yahoo"), 20),
        "coingecko": clean(body.get("coingecko"), 60).lower(),
    }
    cfg["assets"].append(asset)
    if body.get("google", True):
        terms = '"%s"' % asset["label"]
        extra = {"Crypto": "crypto", "Stock": "stock", "Commodity": "price", "Macro": "economy"}[group]
        cfg["sources"].append({
            "name": "Google News: " + name, "group": group, "on": True,
            "url": "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en"
                   % quote_plus(terms + " " + extra + " when:2d"),
        })
    store.save_settings(cfg)
    store.retag()


def remove_asset(body):
    cfg = store.settings()
    name = body.get("name")
    cfg["assets"] = [a for a in cfg["assets"] if a["name"] != name]
    cfg["sources"] = [s for s in cfg["sources"] if s["name"] != "Google News: " + str(name)]
    store.save_settings(cfg)
    store.forget_price(name)
    store.retag()


def add_source(body):
    name, url, group = clean(body.get("name"), 50), clean(body.get("url"), 1000), body.get("group")
    if not name or group not in tagger.GROUPS:
        raise ValueError("Please give a name and choose a group.")
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc:
        raise ValueError("The link must start with http:// or https://")
    cfg = store.settings()
    if any(s["name"].lower() == name.lower() or s["url"] == url for s in cfg["sources"]):
        raise ValueError("This source is already in your list.")
    cfg["sources"].append({"name": name, "url": url, "group": group, "on": True})
    store.save_settings(cfg)


def remove_source(body):
    cfg = store.settings()
    cfg["sources"] = [s for s in cfg["sources"] if s["name"] != body.get("name")]
    store.save_settings(cfg)
    store.forget_status(body.get("name"))


def toggle_source(body):
    cfg = store.settings()
    for s in cfg["sources"]:
        if s["name"] == body.get("name"):
            s["on"] = bool(body.get("on"))
    store.save_settings(cfg)


def set_auto(body):
    cfg = store.settings()
    minutes = int(body.get("minutes", 30))
    cfg["auto_minutes"] = 0 if minutes <= 0 else max(15, min(minutes, 1440))
    store.save_settings(cfg)


ACTIONS = {
    "/api/collect": lambda body: collector.start(),
    "/api/asset/add": add_asset, "/api/asset/remove": remove_asset,
    "/api/source/add": add_source, "/api/source/remove": remove_source,
    "/api/source/toggle": toggle_source, "/api/auto": set_auto,
}


# ---------------------------------------------------------------- web server (this computer only)
def read_filters(query):
    def one(key, default=""):
        return query.get(key, [default])[0]

    def number(key, default):
        try:
            return max(0, int(one(key, str(default))))
        except ValueError:
            return default
    return {
        "group": one("group"), "asset": one("asset"), "type": one("type"),
        "priority": one("priority"), "q": one("q")[:100],
        "hours": number("hours", 24), "limit": number("limit", 100), "offset": number("offset", 0),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "MarketNewsHub"

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json; charset=utf-8", status=200, name=None, cache=False):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=604800" if cache else "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        if name:
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
        self.end_headers()
        self.wfile.write(body)

    def place_ok(self):
        if ONLINE or self.from_this_computer():
            return True
        self.reply({"error": "Not allowed"}, status=403)
        return False

    def signed_in(self):
        if not LOCKED:
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "hub" and ticket_ok(value):
                return True
        return False

    def set_ticket(self, value, seconds):
        body = b'{"ok": true}'
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "").startswith("https") else ""
        self.send_response(200)
        self.send_header("Set-Cookie", "hub=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (value, seconds, secure))
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def login(self, body):
        def same(a, b):
            return hmac.compare_digest(str(a).encode("utf-8", "replace"), b.encode("utf-8"))
        user, password = same(body.get("user"), USER), same(body.get("password"), PASSWORD)
        if user and password:
            return self.set_ticket(ticket(int(time.time()) + STAY), STAY)
        with _guess:  # wrong answers wait in line, so guessing many passwords is very slow
            time.sleep(1)
        self.reply({"error": "Wrong user name or password."}, status=401)

    def file(self, name, kind, cache=False):
        with open(os.path.join(HERE, name), "rb") as fh:
            data = fh.read()
        self.reply(data, kind, cache=cache)

    def from_this_computer(self):
        # Other websites open in the browser must not be able to use this app.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.place_ok():
            return
        url = urlparse(self.path)
        f = read_filters(parse_qs(url.query))
        try:
            if url.path == "/api/ping":
                return self.reply({"app": "market-news-hub"})
            if url.path == "/montserrat.woff2":
                return self.file("montserrat.woff2", "font/woff2", cache=True)
            if url.path == "/":
                return self.file("page.html" if self.signed_in() else "login.html", "text/html; charset=utf-8")
            if not self.signed_in():
                return self.reply({"error": "Please sign in."}, status=401)
            if url.path == "/api/overview":
                return self.reply(store.overview(f))
            if url.path == "/api/state":
                state = store.state(f)
                state["locked"] = LOCKED
                state["running"] = collector.progress()
                state["types"] = [t[0] for t in tagger.TYPES] + ["Other"]
                return self.reply(state)
            if url.path == "/api/news":
                return self.reply(store.news(f))
            if url.path == "/api/prices":
                return self.reply({"prices": store.prices(), "mood": store.mood()})
            if url.path == "/api/calendar":
                return self.reply(store.calendar())
            if url.path == "/export":
                kind = parse_qs(url.query).get("format", ["xlsx"])[0]
                body, mime, name = exporter.build(kind, f)
                return self.reply(body, mime, name=name)
            return self.reply({"error": "Not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as err:  # show the problem on the page instead of a blank screen
            self.reply({"error": "%s: %s" % (type(err).__name__, err)}, status=500)

    def do_POST(self):
        if not self.place_ok():
            return
        if self.headers.get("X-Hub") != "1":  # other websites cannot send this header
            return self.reply({"error": "Not allowed"}, status=403)
        path = urlparse(self.path).path
        action = ACTIONS.get(path)
        try:
            size = max(0, min(int(self.headers.get("Content-Length") or 0), 100000))
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Wrong request")
            if path == "/api/login" and LOCKED:
                return self.login(body)
            if not self.signed_in():
                return self.reply({"error": "Please sign in."}, status=401)
            if path == "/api/logout":
                return self.set_ticket("", 0)
            if not action:
                return self.reply({"error": "Not found"}, status=404)
            action(body)
            self.reply({"ok": True})
        except ValueError as err:
            self.reply({"error": str(err)}, status=400)
        except Exception as err:
            self.reply({"error": "%s: %s" % (type(err).__name__, err)}, status=500)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows this would let two apps share a port


def already_open(port):
    import urllib.request
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:%d/api/ping" % port, timeout=2) as r:
            return json.load(r).get("app") == "market-news-hub"
    except Exception:
        return False


def main_online():
    if len(PASSWORD) < 10:
        sys.exit("Set HUB_PASSWORD (10 characters or more) in your hosting settings first.")
    store.setup()
    threading.Thread(target=auto_loop, daemon=True).start()
    port = int(os.environ["PORT"])
    print("Market News Hub is online on port %d" % port, flush=True)
    Server(("0.0.0.0", port), Handler).serve_forever()


def main():
    if ONLINE:
        return main_online()
    store.setup()
    server = None
    for port in range(PORT, PORT + 10):
        if already_open(port):
            print("Market News Hub is already open. Showing it in your browser.")
            webbrowser.open("http://127.0.0.1:%d/" % port)
            return
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except (OSError, socket.error):
            continue
    if server is None:
        sys.exit("Could not start: ports %d to %d are all busy." % (PORT, PORT + 9))
    address = "http://127.0.0.1:%d/" % server.server_port
    threading.Thread(target=auto_loop, daemon=True).start()
    print("Market News Hub is running at " + address)
    print("Keep this window open while you use it. Close it to stop.")
    if not os.environ.get("HUB_NO_BROWSER"):
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()

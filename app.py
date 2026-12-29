"""
Market News Hub - your own free market news and data collector.

Run it with:  python app.py
It needs Python 3.9 or newer and nothing else (no pip install).
It opens a page in your browser. The page and your data stay on this computer.
"""
import base64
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

    def reply(self, body, kind="application/json; charset=utf-8", status=200, name=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if name:
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """True when the visitor may use the app. If not, the answer has already been sent."""
        if not ONLINE:
            if self.from_this_computer():
                return True
            self.reply({"error": "Not allowed"}, status=403)
            return False
        want = base64.b64encode(("%s:%s" % (USER, PASSWORD)).encode("utf-8"))
        got = (self.headers.get("Authorization") or "").partition(" ")[2].strip().encode("utf-8", "replace")
        if hmac.compare_digest(want, got):
            return True
        if got:
            time.sleep(1)  # makes guessing slow
        body = b"Please sign in."
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Market News Hub", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def from_this_computer(self):
        # Other websites open in the browser must not be able to use this app.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.allowed():
            return
        url = urlparse(self.path)
        f = read_filters(parse_qs(url.query))
        try:
            if url.path == "/":
                with open(os.path.join(HERE, "page.html"), "rb") as fh:
                    return self.reply(fh.read(), "text/html; charset=utf-8")
            if url.path == "/api/ping":
                return self.reply({"app": "market-news-hub"})
            if url.path == "/api/state":
                state = store.state(f)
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
        if not self.allowed():
            return
        if self.headers.get("X-Hub") != "1":  # other websites cannot send this header
            return self.reply({"error": "Not allowed"}, status=403)
        action = ACTIONS.get(urlparse(self.path).path)
        if not action:
            return self.reply({"error": "Not found"}, status=404)
        try:
            size = min(int(self.headers.get("Content-Length") or 0), 100000)
            body = json.loads(self.rfile.read(size) or b"{}")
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

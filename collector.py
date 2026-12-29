"""Downloads news, prices and the economic calendar from free public sources."""
import html
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

import store

AGENT = "Mozilla/5.0 (compatible; MarketNewsHub/1.0; personal feed reader)"
MAX_BYTES = 8 * 1024 * 1024
CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
MOOD_URL = "https://api.alternative.me/fng/?limit=1"
GECKO_URL = "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&price_change_percentage=24h,7d,30d&per_page=250&ids="
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=3mo&interval=1d"

_lock = threading.Lock()
_count = threading.Lock()
_progress = {"running": False, "done": 0, "total": 0}


def _tls():
    ctx = ssl.create_default_context()
    # Python from python.org on a Mac can start without its certificate list; use the system's.
    if not ctx.cert_store_stats().get("x509_ca") and os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


TLS = _tls()


def fetch(url):
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Not a web link")
    req = urllib.request.Request(url, headers={
        "User-Agent": AGENT, "Accept-Encoding": "gzip",
        "Accept": "application/rss+xml, application/xml, application/json, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=20, context=TLS) as r:
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("The file is too big")
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip" or data[:2] == b"\x1f\x8b":
            data = zlib.decompressobj(31).decompress(data, MAX_BYTES * 4)
    return data


def explain(err):
    """Turns a technical error into a short, clear reason."""
    if isinstance(err, urllib.error.HTTPError):
        return {401: "Blocked by the website (401)", 403: "Blocked by the website (403)", 404: "The link no longer works (404)",
                429: "Too many requests, will try again later (429)"}.get(err.code, "Website error (%d)" % err.code)
    if isinstance(err, ElementTree.ParseError):
        return "This link did not return a news feed"
    if isinstance(err, (TimeoutError, OSError)):
        return "Could not connect (%s)" % str(getattr(err, "reason", err))[:80]
    return "Problem reading the data (%s)" % str(err)[:80]


# ---------------------------------------------------------------- news feeds
def plain(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def when(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            dt = datetime.fromisoformat(re.sub(r"\.\d+", "", text).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def parse_feed(data):
    if re.search(rb"<!ENTITY", data[:5000], re.I):
        raise ValueError("Unsafe feed")
    try:
        root = ElementTree.fromstring(data.strip())
    except ElementTree.ParseError:
        # Many feeds contain stray characters. Clean them and try once more.
        found = re.search(rb'encoding=["\']([\w-]+)', data[:200])
        try:
            text = data.decode(found.group(1).decode() if found else "utf-8", "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
        text = re.sub(r"^\s*<\?xml.*?\?>", "", text, flags=re.S).strip()
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
        text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
        root = ElementTree.fromstring(text)

    def tag(el):
        return el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""

    items = []
    for node in root.iter():
        if tag(node) not in ("item", "entry"):
            continue
        got = {}
        for child in node:
            name = tag(child)
            if name == "link" and child.get("href"):
                if child.get("rel", "alternate") == "alternate":
                    got.setdefault("link", child.get("href"))
            elif name not in got or not got[name]:
                got[name] = "".join(child.itertext())
        title = plain(got.get("title"))
        link = (got.get("link") or got.get("guid") or got.get("id") or "").strip()
        if not title or urlparse(link).scheme not in ("http", "https"):
            continue
        items.append({
            "title": title[:400], "link": link[:2000],
            "summary": plain(got.get("description") or got.get("summary") or got.get("encoded") or got.get("content"))[:600],
            "publisher": plain(got.get("source"))[:80],
            "published": when(got.get("pubdate") or got.get("published") or got.get("date") or got.get("updated")),
        })
    return items


def collect_feed(source):
    items = parse_feed(fetch(source["url"]))
    if not items:
        raise ValueError("the feed is empty")
    google = urlparse(source["url"]).netloc == "news.google.com"
    now = int(time.time())
    for item in items:
        item["source"] = source["name"]
        if google:
            # Google puts the real publisher at the end of the title and repeats the title as the summary.
            pub = item["publisher"]
            if pub and item["title"].endswith(" - " + pub):
                item["title"] = item["title"][:-len(pub) - 3].strip()
            item["source"] = (pub or "Unknown") + " (Google News)"
            item["summary"] = ""
        item["time_known"] = item["published"] is not None
        if item["published"] is None or item["published"] > now + 3600:
            item["published"], item["time_known"] = now, False
    new = store.save_news(items, source["group"])
    return "%d items, %d new" % (len(items), new)


# ---------------------------------------------------------------- prices
def percent(new, old):
    return None if not old or new is None else (new / old - 1) * 100


def collect_gecko(assets):
    ids = {a["coingecko"]: a for a in assets if a.get("coingecko")}
    if not ids:
        return "no coins in your list"
    rows = json.loads(fetch(GECKO_URL + quote(",".join(ids))))
    for r in rows:
        a = ids.get(r.get("id"))
        if a and r.get("current_price") is not None:
            store.save_price(a, {
                "price": r["current_price"], "day": r.get("price_change_percentage_24h_in_currency"),
                "week": r.get("price_change_percentage_7d_in_currency"), "month": r.get("price_change_percentage_30d_in_currency"),
                "volume": r.get("total_volume"), "market_cap": r.get("market_cap"),
                "price_time": when(r.get("last_updated")) or int(time.time()), "source": "CoinGecko"})
    return "%d coins" % len(rows)


def parse_yahoo(data):
    chart = json.loads(data)["chart"]
    if not chart.get("result"):
        raise ValueError((chart.get("error") or {}).get("description") or "no data")
    res = chart["result"][0]
    meta = res["meta"]
    shift = meta.get("gmtoffset") or 0
    closes = {}
    for ts, close in zip(res.get("timestamp") or [], res["indicators"]["quote"][0].get("close") or []):
        if close is not None:
            day = datetime.fromtimestamp(ts + shift, timezone.utc).strftime("%Y-%m-%d")
            closes[day] = close
    if not closes:
        raise ValueError("no prices")
    days = sorted(closes)
    price = meta.get("regularMarketPrice")
    price = closes[days[-1]] if price is None else price

    def before(n):
        # Compare with the last close that is at least n days older than the newest one.
        limit = (datetime.strptime(days[-1], "%Y-%m-%d") - timedelta(days=n)).strftime("%Y-%m-%d")
        old = [d for d in days if d <= limit]
        return closes[old[-1]] if old else None
    return {"price": price, "day": percent(price, before(1)), "week": percent(price, before(7)), "month": percent(price, before(30)),
            "volume": meta.get("regularMarketVolume"), "market_cap": None,
            "price_time": meta.get("regularMarketTime") or int(time.time()), "source": "Yahoo Finance"}, closes


def collect_yahoo(assets, gecko_ok):
    wanted = [a for a in assets if a.get("yahoo")]
    if not wanted:
        return "nothing in your list"
    errors = []

    def one(asset):
        if len(errors) >= 6:  # the website is refusing us, so stop asking
            return False
        try:
            price, closes = parse_yahoo(fetch(YAHOO_URL % quote(asset["yahoo"], safe="=-.")))
        except Exception as err:
            errors.append((asset["name"], err))
            return False
        store.save_history(asset["name"], closes)
        if not (gecko_ok and asset.get("coingecko")):
            store.save_price(asset, price)
        return True

    with ThreadPoolExecutor(3) as pool:
        good = sum(pool.map(one, wanted))
    if not good:
        raise errors[0][1]
    text = "%d of %d prices" % (good, len(wanted))
    return text + (". Missing: " + ", ".join(n for n, _ in errors[:6]) if errors else "")


# ---------------------------------------------------------------- calendar and mood
def collect_calendar():
    # The website asks people not to download this file often, so once an hour is enough.
    if time.time() - float(store.get_meta("calendar_run", "0")) < 3600:
        return None
    events = []
    for e in json.loads(fetch(CALENDAR_URL)):
        ts = when(e.get("date"))
        if ts and e.get("title"):
            events.append({"time": ts, "currency": e.get("country") or "", "title": e["title"], "impact": e.get("impact") or "",
                           "forecast": e.get("forecast") or "", "previous": e.get("previous") or ""})
    if not events:
        raise ValueError("the calendar is empty")
    store.save_calendar(events)
    store.set_meta("calendar_run", str(time.time()))
    return "%d events this week" % len(events)


def collect_mood():
    row = json.loads(fetch(MOOD_URL))["data"][0]
    store.set_meta("mood", json.dumps({"value": int(row["value"]), "label": str(row["value_classification"]), "time": int(row["timestamp"])}))
    return "%s (%s)" % (row["value"], row["value_classification"])


# ---------------------------------------------------------------- one full run
def progress():
    return dict(_progress)


def run():
    if not _lock.acquire(blocking=False):
        return
    try:
        cfg = store.settings()
        feeds = [s for s in cfg["sources"] if s.get("on", True)]
        _progress.update(running=True, done=0, total=len(feeds) + 4)

        def step(name, kind, job):
            try:
                message, ok = job(), True
            except Exception as err:
                message, ok = explain(err), False
            if message is not None:
                store.save_status(name, kind, ok, message)
            with _count:
                _progress["done"] += 1
            return ok

        gecko_ok = step("CoinGecko prices", "data", lambda: collect_gecko(cfg["assets"]))
        with ThreadPoolExecutor(6) as pool:
            jobs = [pool.submit(step, "Yahoo Finance prices", "data", lambda: collect_yahoo(cfg["assets"], gecko_ok)),
                    pool.submit(step, "Economic calendar", "data", collect_calendar),
                    pool.submit(step, "Crypto Fear & Greed", "data", collect_mood)]
            jobs += [pool.submit(step, s["name"], "news", lambda s=s: collect_feed(s)) for s in feeds]
            for j in jobs:
                j.result()
        store.set_meta("last_run", str(time.time()))
    finally:
        _progress["running"] = False
        _lock.release()


def start():
    threading.Thread(target=run, daemon=True).start()

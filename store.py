"""Keeps everything in one small database file on this computer (data/news.db)."""
import copy
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import defaults
import tagger

DATA = os.environ.get("HUB_DATA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DB = os.path.join(DATA, "news.db")
SETTINGS = os.path.join(DATA, "settings.json")
_write = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY, link TEXT UNIQUE, title_key TEXT UNIQUE, title TEXT, summary TEXT,
  source TEXT, feed_group TEXT, published INTEGER, time_known INTEGER, collected INTEGER, type TEXT, priority TEXT);
CREATE INDEX IF NOT EXISTS news_time ON news(published);
CREATE TABLE IF NOT EXISTS tags(news_id INTEGER, asset TEXT, grp TEXT, link TEXT, PRIMARY KEY(news_id, asset));
CREATE INDEX IF NOT EXISTS tags_asset ON tags(asset);
CREATE TABLE IF NOT EXISTS prices(asset TEXT PRIMARY KEY, price REAL, day REAL, week REAL, month REAL, volume REAL, market_cap REAL,
  price_time INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS history(asset TEXT, day TEXT, close REAL, PRIMARY KEY(asset, day));
CREATE TABLE IF NOT EXISTS calendar(time INTEGER, currency TEXT, title TEXT, impact TEXT, forecast TEXT, previous TEXT,
  PRIMARY KEY(time, currency, title));
CREATE TABLE IF NOT EXISTS status(name TEXT PRIMARY KEY, kind TEXT, ok INTEGER, message TEXT, time INTEGER, last_ok INTEGER);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


@contextmanager
def db():
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def setup():
    os.makedirs(DATA, exist_ok=True)
    with db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
    if not os.path.exists(SETTINGS):
        save_settings(copy.deepcopy(defaults.SETTINGS))


def settings():
    with _write:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)


def save_settings(cfg):
    with _write:
        with open(SETTINGS + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=1, ensure_ascii=False)
        os.replace(SETTINGS + ".tmp", SETTINGS)


def get_meta(key, default=""):
    with db() as con:
        row = con.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def set_meta(key, value):
    with _write, db() as con:
        con.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))


# ---------------------------------------------------------------- saving
def _save_tags(con, news_id, tags):
    con.executemany("INSERT OR REPLACE INTO tags VALUES(?,?,?,?)", [(news_id, a, g, l) for a, g, l in tags])


def save_news(items, group):
    tags_for = tagger.Tagger(settings()["assets"])
    new = 0
    with _write, db() as con:
        for it in items:
            # The same headline from two places on the same day is one story.
            day = datetime.fromtimestamp(it["published"], timezone.utc).strftime("%Y-%m-%d")
            key = re.sub(r"\W+", " ", it["title"].lower()).strip() + "|" + day
            kind, priority, tags = tags_for.tag(it["title"], it["summary"], group)
            cur = con.execute(
                "INSERT OR IGNORE INTO news(link,title_key,title,summary,source,feed_group,published,time_known,collected,type,priority)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (it["link"], key, it["title"], it["summary"], it["source"], group, it["published"], int(it["time_known"]),
                 int(time.time()), kind, priority))
            if cur.rowcount:
                new += 1
                _save_tags(con, cur.lastrowid, tags)
    return new


def retag():
    """Checks all saved news again after the asset list changes."""
    tags_for = tagger.Tagger(settings()["assets"])
    with _write, db() as con:
        rows = con.execute("SELECT id,title,summary,feed_group FROM news").fetchall()
        con.execute("DELETE FROM tags")
        for r in rows:
            kind, priority, tags = tags_for.tag(r["title"], r["summary"], r["feed_group"])
            con.execute("UPDATE news SET type=?, priority=? WHERE id=?", (kind, priority, r["id"]))
            _save_tags(con, r["id"], tags)


def save_price(asset, p):
    with _write, db() as con:
        con.execute("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?,?,?,?,?)",
                    (asset["name"], p["price"], p["day"], p["week"], p["month"], p["volume"], p["market_cap"], p["price_time"], p["source"]))


def forget_price(name):
    with _write, db() as con:
        con.execute("DELETE FROM prices WHERE asset=?", (name,))
        con.execute("DELETE FROM history WHERE asset=?", (name,))


def save_history(name, closes):
    with _write, db() as con:
        con.executemany("INSERT OR REPLACE INTO history VALUES(?,?,?)", [(name, d, c) for d, c in closes.items()])


def save_calendar(events):
    with _write, db() as con:
        # Replace the week we just downloaded, because times and forecasts can change.
        con.execute("DELETE FROM calendar WHERE time BETWEEN ? AND ?", (min(e["time"] for e in events), max(e["time"] for e in events)))
        con.executemany("INSERT OR REPLACE INTO calendar VALUES(:time,:currency,:title,:impact,:forecast,:previous)", events)


def save_status(name, kind, ok, message):
    now = int(time.time())
    with _write, db() as con:
        old = con.execute("SELECT last_ok FROM status WHERE name=?", (name,)).fetchone()
        con.execute("INSERT OR REPLACE INTO status VALUES(?,?,?,?,?,?)",
                    (name, kind, int(ok), message, now, now if ok else (old["last_ok"] if old else None)))


def forget_status(name):
    with _write, db() as con:
        con.execute("DELETE FROM status WHERE name=?", (name,))


# ---------------------------------------------------------------- reading
def _where(f, skip=()):
    sql, args = ["1=1"], []
    if f["hours"]:
        sql.append("n.published>=?")
        args.append(int(time.time()) - f["hours"] * 3600)
    for key, column in (("type", "n.type"), ("priority", "n.priority")):
        if f[key] and key not in skip:
            values = f[key].split("|")
            sql.append("%s IN (%s)" % (column, ",".join("?" * len(values))))
            args += values
    for key, column in (("group", "grp"), ("asset", "asset")):
        if f[key] and key not in skip:
            sql.append("EXISTS(SELECT 1 FROM tags t WHERE t.news_id=n.id AND t.%s=?)" % column)
            args.append(f[key])
    if f["q"]:
        sql.append("(n.title LIKE ? ESCAPE '\\' OR n.summary LIKE ? ESCAPE '\\')")
        like = "%" + re.sub(r"([%_\\])", r"\\\1", f["q"]) + "%"
        args += [like, like]
    return " AND ".join(sql), args


def news(f, everything=False):
    where, args = _where(f)
    with db() as con:
        total = con.execute("SELECT COUNT(*) c FROM news n WHERE " + where, args).fetchone()["c"]
        sql = "SELECT n.* FROM news n WHERE " + where + " ORDER BY n.published DESC, n.id DESC"
        if not everything:
            sql += " LIMIT %d OFFSET %d" % (min(f["limit"], 500), f["offset"])
        rows = [dict(r) for r in con.execute(sql, args)]
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            r["tags"] = []
            r.pop("title_key", None)
        ids = list(by_id)
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for t in con.execute("SELECT * FROM tags WHERE news_id IN (%s) ORDER BY rowid" % ",".join("?" * len(part)), part):
                by_id[t["news_id"]]["tags"].append({"asset": t["asset"], "group": t["grp"], "link": t["link"]})
    return {"total": total, "rows": rows}


def state(f):
    cfg = settings()
    where, args = _where(f, skip=("group", "asset"))
    with db() as con:
        counts = {r["asset"]: r["c"] for r in con.execute(
            "SELECT t.asset, COUNT(*) c FROM tags t JOIN news n ON n.id=t.news_id WHERE " + where + " GROUP BY t.asset", args)}
        groups = {r["grp"]: r["c"] for r in con.execute(
            "SELECT t.grp, COUNT(DISTINCT n.id) c FROM tags t JOIN news n ON n.id=t.news_id WHERE " + where + " GROUP BY t.grp", args)}
        groups[""] = con.execute("SELECT COUNT(*) c FROM news n WHERE " + where, args).fetchone()["c"]
        status = {r["name"]: dict(r) for r in con.execute("SELECT * FROM status")}
        saved = con.execute("SELECT COUNT(*) c FROM news").fetchone()["c"]
    assets = [{"name": a["name"], "label": a["label"], "group": a["group"], "count": counts.get(a["name"], 0)} for a in cfg["assets"]]
    assets.append({"name": "Economy", "label": "Economy news", "group": "Macro", "count": counts.get("Economy", 0), "fixed": True})
    for g in ("Crypto", "Stock", "Commodity"):
        assets.append({"name": g + " (general)", "label": "Other " + g.lower() + " news", "group": g,
                       "count": counts.get(g + " (general)", 0), "fixed": True})
    sources = [dict(s, status=status.get(s["name"])) for s in cfg["sources"]]
    data = [s for s in status.values() if s["kind"] == "data"]
    return {"assets": assets, "groups": groups, "sources": sources, "data_sources": sorted(data, key=lambda s: s["name"]),
            "saved": saved, "auto_minutes": cfg.get("auto_minutes", 30), "last_run": float(get_meta("last_run", "0"))}


def prices():
    with db() as con:
        got = {r["asset"]: dict(r) for r in con.execute("SELECT * FROM prices")}
    return [dict(got[a["name"]], label=a["label"], group=a["group"]) for a in settings()["assets"] if a["name"] in got]


def history():
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM history ORDER BY day")]


LEAD = {"": "BTC", "Crypto": "BTC", "Stock": "S&P 500", "Commodity": "Gold", "Macro": "US Dollar"}


def overview(f):
    """The price line, the mood and the number of news per day for the chosen market or asset."""
    have = {p["asset"]: p for p in prices()}
    same_group = [a for a, p in have.items() if not f["group"] or p["group"] == f["group"]]
    pick = next((a for a in [f["asset"], LEAD.get(f["group"])] + same_group if a in have), None)
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    days = [today - timedelta(days=n) for n in range(6, -1, -1)]
    count = {d.strftime("%Y-%m-%d"): [0, 0] for d in days}
    where, args = _where(dict(f, hours=0, type="", priority="", q=""))
    with db() as con:
        line = [r["close"] for r in con.execute(
            "SELECT close FROM (SELECT day, close FROM history WHERE asset=? ORDER BY day DESC LIMIT 30) ORDER BY day", (pick,))] if pick else []
        for r in con.execute("SELECT n.published, n.priority FROM news n WHERE n.published>=? AND " + where, [int(days[0].timestamp())] + args):
            c = count.get(datetime.fromtimestamp(r["published"]).strftime("%Y-%m-%d"))
            if c:
                c[0] += 1
                c[1] += r["priority"] == "High"
    return {"price": have.get(pick), "line": line, "mood": mood(), "days": [{"day": d, "all": c[0], "high": c[1]} for d, c in count.items()]}


def calendar():
    since = int(time.time()) - 7 * 86400
    with db() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM calendar WHERE time>=? ORDER BY time", (since,))]
    for r in rows:
        r["affects"] = tagger.calendar_effect(r["currency"], r["title"], r["impact"])
    return rows


def mood():
    raw = get_meta("mood")
    return json.loads(raw) if raw else None

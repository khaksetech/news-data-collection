"""Builds the files you can give to any AI chat: Excel, Markdown text, CSV and JSON."""
import csv
import io
import json
import re
import time
import zipfile
from datetime import datetime, timezone
from urllib.parse import quote
from xml.sax.saxutils import escape

import store
import tagger

GROUP_SHEETS = [("Crypto", "Crypto"), ("Stock", "Stocks"), ("Commodity", "Commodities"), ("Macro", "Economy")]
PROMPT = ("You are a market research assistant. Use only the data in this file. For each asset, tell me in simple words: "
          "1) the most important news, 2) if it looks good, bad or unclear for the price and why, 3) what the price data shows, "
          "4) which coming events I should watch. Separate facts from your opinion, and say when the data is not enough.")


def local(ts):
    return datetime.fromtimestamp(ts)


def zone():
    text = datetime.now().astimezone().strftime("%z")
    return "UTC" + text[:3] + ":" + text[3:]


def describe(f):
    parts = [f["asset"] or f["group"] or "All markets", "last %d hours" % f["hours"] if f["hours"] else "all saved time"]
    if f["type"]:
        parts.append("type: " + f["type"].replace("|", ", "))
    if f["priority"]:
        parts.append("priority: " + f["priority"].replace("|", ", "))
    if f["q"]:
        parts.append('search: "%s"' % f["q"])
    return "; ".join(parts)


def collect(f):
    """Everything that goes in a file, with the same filters as the page."""
    prices = store.prices()
    news = store.news(f, everything=True)["rows"]
    if f["asset"]:
        prices = [p for p in prices if p["asset"] == f["asset"]]
    elif f["group"]:
        prices = [p for p in prices if p["group"] == f["group"]]
    return {"news": news, "prices": prices, "calendar": store.calendar(), "mood": store.mood(), "about": describe(f), "zone": zone(),
            "names": {p["asset"] for p in prices}}


def guide(data):
    lines = [
        ("What this is", "Market news and data collected from free public sources by Market News Hub."),
        ("Made on", datetime.now().strftime("%Y-%m-%d %H:%M") + " (" + data["zone"] + ")"),
        ("Filter used", data["about"]),
        ("News items", "%d" % len(data["news"])),
        ("All times", data["zone"]),
        ("Link: " + tagger.HEADLINE, "The asset is named in the headline."),
        ("Link: " + tagger.MENTIONED, "The asset is named only in the short text under the headline."),
        ("Link: " + tagger.POSSIBLE, "The news does not name the asset. A simple rule says this kind of news often moves it. Treat it as a guess."),
        ("Link: " + tagger.GENERAL, "News about the whole market or economy, not one asset."),
        ("Priority", "A simple rule based on the news type. High = big economic, tariff or war news. Medium = earnings, law, ETF flows, hacks, supply. "
                     "Low = the rest. It is not a prediction."),
        ("Prices", "Free data that can be delayed. Gold, silver and other commodities are futures prices, so they differ a little from spot prices. US 10Y Yield is a percent, not dollars."),
        ("Calendar", "Forecast and previous numbers only. The free source does not give the actual result."),
        ("Only headlines", "News rows have the headline and a short text, not the full article. Open the link to read more."),
        ("Not advice", "This file is information, not financial advice."),
    ]
    return lines


# ---------------------------------------------------------------- a small Excel writer (no extra install needed)
BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
STYLE = {"text": 0, "wrap": 2, "time": 3, "day": 4, "price": 5, "percent": 6, "big": 7, "link": 8, "bold": 9, "title": 10}
STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="5"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd\\ hh:mm"/><numFmt numFmtId="165" formatCode="yyyy\\-mm\\-dd"/>
<numFmt numFmtId="166" formatCode="#,##0.00##"/><numFmt numFmtId="167" formatCode="+0.00%%;[Red]\\-0.00%%;0.00%%"/><numFmt numFmtId="168" formatCode="#,##0"/></numFmts>
<fonts count="5"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
<font><u/><sz val="11"/><color rgb="FF0B5CAD"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="16"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF1F3A44"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11">%s</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>""" % "".join(
    '<xf numFmtId="%d" fontId="%d" fillId="%d" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyAlignment="1">'
    '<alignment vertical="%s"%s/></xf>' % (n, font, fill, "center" if fill else "top", ' wrapText="1"' if wrap else ' horizontal="left"' if n in (164, 165) else "")
    for n, font, fill, wrap in [(0, 0, 0, 0), (0, 1, 2, 1), (0, 0, 0, 1), (164, 0, 0, 0), (165, 0, 0, 0), (166, 0, 0, 0),
                                (167, 0, 0, 0), (168, 0, 0, 0), (0, 2, 0, 0), (0, 3, 0, 0), (0, 4, 0, 0)])


def column(n):
    name = ""
    while n >= 0:
        name, n = chr(65 + n % 26) + name, n // 26 - 1
    return name


def serial(dt):
    return (dt - datetime(1899, 12, 30)).total_seconds() / 86400


def text_cell(ref, value, style):
    value = BAD.sub("", str(value))[:32000]
    return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, style, escape(value))


def cell(ref, value, kind):
    if value is None or value == "":
        return ""
    if kind in ("time", "day"):
        return '<c r="%s" s="%d"><v>%.8f</v></c>' % (ref, STYLE[kind], serial(value))
    if kind in ("price", "percent", "big"):
        return '<c r="%s" s="%d"><v>%r</v></c>' % (ref, STYLE[kind], float(value) / (100 if kind == "percent" else 1))
    return text_cell(ref, value, STYLE[kind])


def sheet_xml(columns, rows, header=True):
    out, links = [], []
    first = 1
    if header:
        out.append('<row r="1" ht="22" customHeight="1">' + "".join(
            text_cell(column(i) + "1", c[0], 1) for i, c in enumerate(columns)) + "</row>")
        first = 2
    for n, row in enumerate(rows, first):
        cells = []
        for i, value in enumerate(row):
            ref = column(i) + str(n)
            kind = columns[i][2]
            if isinstance(value, tuple):  # (value, special style)
                value, kind = value
            if kind == "link" and value:
                url = quote(BAD.sub("", value), safe="%/:=&?~#+!$,;'@()*[]")
                if len(url) < 2000 and len(links) < 60000:
                    links.append((ref, url))
            cells.append(cell(ref, value, kind))
        out.append('<row r="%d">%s</row>' % (n, "".join(cells)))
    last = column(len(columns) - 1) + str(max(1, first - 1 + len(rows)))
    xml = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
           ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheetViews><sheetView workbookViewId="0"%s>' % ("" if header else ' showGridLines="0"')]
    if header:
        xml.append('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>')
    xml.append("</sheetView></sheetViews><cols>")
    xml += ['<col min="%d" max="%d" width="%s" customWidth="1"/>' % (i + 1, i + 1, c[1]) for i, c in enumerate(columns)]
    xml.append("</cols><sheetData>" + "".join(out) + "</sheetData>")
    if header and rows:
        xml.append('<autoFilter ref="A1:%s"/>' % last)
    if links:
        xml.append("<hyperlinks>" + "".join('<hyperlink ref="%s" r:id="rId%d"/>' % (ref, i) for i, (ref, _) in enumerate(links, 1)) + "</hyperlinks>")
    xml.append("</worksheet>")
    rels = "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="%s" TargetMode="External"/>'
                   % (i, escape(url, {'"': "&quot;"})) for i, (_, url) in enumerate(links, 1))
    return "".join(xml), rels


def workbook(sheets):
    """sheets: list of (name, columns, rows, has_header)"""
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", head + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             % i for i in range(1, len(sheets) + 1)) + "</Types>")
        z.writestr("_rels/.rels", head + pkg + '<Relationship Id="rId1" Type="%s/officeDocument" Target="xl/workbook.xml"/></Relationships>' % rel)
        names, filters = [], []
        for i, (name, columns, rows, header) in enumerate(sheets, 1):
            names.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(name), i, i))
            if header and rows:
                filters.append('<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">\'%s\'!$A$1:$%s$%d</definedName>'
                               % (i - 1, escape(name), column(len(columns) - 1), len(rows) + 1))
            xml, rels = sheet_xml(columns, rows, header)
            z.writestr("xl/worksheets/sheet%d.xml" % i, xml)
            if rels:
                z.writestr("xl/worksheets/_rels/sheet%d.xml.rels" % i, head + pkg + rels + "</Relationships>")
        z.writestr("xl/workbook.xml", head + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="%s"><sheets>%s</sheets>%s</workbook>'
                   % (rel, "".join(names), "<definedNames>" + "".join(filters) + "</definedNames>" if filters else ""))
        z.writestr("xl/_rels/workbook.xml.rels", head + pkg + "".join(
            '<Relationship Id="rId%d" Type="%s/worksheet" Target="worksheets/sheet%d.xml"/>' % (i, rel, i) for i in range(1, len(sheets) + 1))
            + '<Relationship Id="rId%d" Type="%s/styles" Target="styles.xml"/></Relationships>' % (len(sheets) + 1, rel))
        z.writestr("xl/styles.xml", STYLES)
    return buf.getvalue()


# ---------------------------------------------------------------- Excel
def to_excel(data, f):
    tz = data["zone"]
    news = data["news"]
    sheets = []

    about = [(("Market News Hub", "title"), "")] + [((a, "bold"), b) for a, b in guide(data)]
    about += [("", ""), (("Message for the AI", "bold"), PROMPT)]
    sheets.append(("About", [("", 26, "text"), ("", 110, "wrap")], about, False))

    # Summary: how much news per asset, next to its price.
    count, kinds = {}, {}
    for n in news:
        for t in n["tags"]:
            c = count.setdefault((t["group"], t["asset"]), {"named": 0, "possible": 0, "high": 0})
            c["possible" if t["link"] == tagger.POSSIBLE else "named"] += 1
            c["high"] += n["priority"] == "High"
            if t["link"] != tagger.POSSIBLE:
                k = kinds.setdefault(t["asset"], {})
                k[n["type"]] = k.get(n["type"], 0) + 1
    price = {p["asset"]: p for p in data["prices"]}
    keys = set(count) | {(p["group"], p["asset"]) for p in data["prices"]}
    if f["asset"]:
        keys = {k for k in keys if k[1] == f["asset"]}
    elif f["group"]:
        keys = {k for k in keys if k[0] == f["group"]}
    rows = []
    for g, a in sorted(keys, key=lambda k: (tagger.GROUPS.index(k[0]), -count.get(k, {}).get("named", 0), k[1])):
        c, p = count.get((g, a), {"named": 0, "possible": 0, "high": 0}), price.get(a, {})
        top = sorted(kinds.get(a, {}).items(), key=lambda x: -x[1])[:3]
        rows.append((g, a, c["named"], c["possible"], c["high"], p.get("price"), p.get("day"), p.get("week"), p.get("month"),
                     ", ".join("%s (%d)" % t for t in top)))
    sheets.append(("Summary", [("Market", 13, "text"), ("Asset", 22, "text"), ("News about it", 14, "big"), ("News with possible effect", 24, "big"),
                               ("High priority news", 19, "big"), ("Price (USD)", 14, "price"), ("1 day", 10, "percent"), ("7 days", 10, "percent"),
                               ("30 days", 10, "percent"), ("Main news types", 70, "text")], rows, True))

    # One sheet per market. A story that touches two coins has one row for each coin, so filtering by asset always works.
    columns = [("Asset", 20, "text"), ("Link to asset", 16, "text"), ("News type", 24, "text"), ("Priority", 10, "text"), ("Time (%s)" % tz, 19, "time"),
               ("Headline", 80, "wrap"), ("Short text", 80, "wrap"), ("Source", 30, "text"), ("Web link", 40, "link")]
    for group, name in GROUP_SHEETS:
        if f["group"] and f["group"] != group:
            continue
        rows = []
        for n in news:
            for t in n["tags"]:
                if t["group"] == group and (not f["asset"] or t["asset"] == f["asset"]):
                    rows.append((t["asset"], t["link"], n["type"], n["priority"], local(n["published"]), n["title"], n["summary"], n["source"], n["link"]))
        if f["asset"] and not rows:
            continue
        rows.sort(key=lambda r: (r[0].endswith("(general)"), r[0]))  # keeps newest first inside each asset
        sheets.append((name, columns, rows, True))

    rows = [(n["type"], n["priority"], local(n["published"]), n["title"],
             ", ".join(t["asset"] for t in n["tags"] if t["link"] != tagger.POSSIBLE), ", ".join(t["asset"] for t in n["tags"] if t["link"] == tagger.POSSIBLE),
             n["source"], n["link"]) for n in sorted(news, key=lambda n: n["type"])]
    sheets.append(("By news type", [("News type", 24, "text"), ("Priority", 10, "text"), ("Time (%s)" % tz, 19, "time"), ("Headline", 80, "wrap"),
                                    ("About", 34, "wrap"), ("Possible effect on", 40, "wrap"), ("Source", 30, "text"), ("Web link", 40, "link")], rows, True))

    rows = [(p["group"], p["asset"], p["label"], p["price"], p["day"], p["week"], p["month"], p["volume"], p["market_cap"], local(p["price_time"]), p["source"])
            for p in data["prices"]]
    sheets.append(("Prices", [("Market", 13, "text"), ("Asset", 14, "text"), ("Name", 28, "text"), ("Price (USD)", 14, "price"), ("1 day", 10, "percent"),
                              ("7 days", 10, "percent"), ("30 days", 10, "percent"), ("Volume", 20, "big"), ("Market cap (USD)", 22, "big"),
                              ("Price time (%s)" % tz, 22, "time"), ("Source", 16, "text")], rows, True))

    by_day, have = {}, set()
    for h in store.history():
        if h["asset"] in data["names"]:
            have.add(h["asset"])
            by_day.setdefault(h["day"], {})[h["asset"]] = h["close"]
    names = [p["asset"] for p in data["prices"] if p["asset"] in have]
    if names:
        rows = [tuple([datetime.strptime(d, "%Y-%m-%d")] + [by_day[d].get(a) for a in names]) for d in sorted(by_day, reverse=True)]
        sheets.append(("Daily prices", [("Date", 12, "day")] + [(a, 13, "price") for a in names], rows, True))

    rows = [(local(e["time"]), e["currency"], e["impact"], e["title"], e["forecast"], e["previous"], e["affects"]) for e in data["calendar"]]
    sheets.append(("Calendar", [("Time (%s)" % tz, 19, "time"), ("Currency", 11, "text"), ("Impact", 10, "text"), ("Event", 46, "text"), ("Forecast", 12, "text"),
                                ("Previous", 12, "text"), ("Often matters for", 52, "text")], rows, True))
    return workbook(sheets)


# ---------------------------------------------------------------- text for AI chats
def number(v):
    if v is None:
        return "-"
    return "{:,.2f}".format(v) if abs(v) >= 10 else "{:,.4f}".format(v)


def change(v):
    return "-" if v is None else "%+.2f%%" % v


def to_markdown(data, f):
    out = ["# Market news and data", ""]
    out += ["- **%s:** %s" % g for g in guide(data)]
    out += ["", "## Message for the AI", "", PROMPT, "", "## Prices", "", "| Market | Asset | Price (USD) | 1 day | 7 days | 30 days |", "|---|---|---|---|---|---|"]
    out += ["| %s | %s | %s | %s | %s | %s |" % (p["group"], p["asset"], number(p["price"]), change(p["day"]), change(p["week"]), change(p["month"])) for p in data["prices"]]
    if data["mood"]:
        out += ["", "Crypto Fear & Greed index: %s (%s). 0 = extreme fear, 100 = extreme greed." % (data["mood"]["value"], data["mood"]["label"])]
    now = time.time()
    events = [e for e in data["calendar"] if e["impact"] in ("High", "Medium") and e["time"] > now - 86400]
    out += ["", "## Economic calendar (high and medium impact, from yesterday on)", ""]
    out += ["- %s | %s | %s | %s | forecast %s | previous %s | matters for: %s" % (
        local(e["time"]).strftime("%Y-%m-%d %H:%M"), e["currency"], e["impact"], e["title"], e["forecast"] or "-", e["previous"] or "-", e["affects"]) for e in events] or ["No events saved."]
    for group, name in GROUP_SHEETS:
        if f["group"] and f["group"] != group:
            continue
        by = {}
        for n in data["news"]:
            for t in n["tags"]:
                # "Possible effect" news is written once, under Economy, to keep the file short.
                if t["group"] == group and (not f["asset"] or t["asset"] == f["asset"]) and (t["link"] != tagger.POSSIBLE or f["asset"]):
                    by.setdefault(t["asset"], []).append((n, t["link"]))
        if not by:
            continue
        out += ["", "## " + name]
        for asset in sorted(by, key=lambda a: (a.endswith("(general)"), -len(by[a]))):
            out += ["", "### %s (%d)" % (asset, len(by[asset])), ""]
            for n, link in by[asset]:
                line = "- [%s] [%s, %s] %s (%s)" % (local(n["published"]).strftime("%m-%d %H:%M"), n["type"], n["priority"], n["title"], n["source"])
                also = [t["asset"] for t in n["tags"] if t["link"] == tagger.POSSIBLE and t["asset"] != asset]
                if link == tagger.POSSIBLE:
                    line += " {possible effect only}"
                elif also and group == "Macro":
                    line += " {possible effect on: %s}" % ", ".join(also)
                out.append(line)
    return ("\n".join(out) + "\n").encode("utf-8")


def to_csv(data, f):
    def safe(v):  # stops Excel from running text that starts like a formula
        return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["market", "asset", "link_to_asset", "news_type", "priority", "time_utc", "headline", "short_text", "source", "web_link"])
    for n in data["news"]:
        for t in n["tags"]:
            if (not f["asset"] or t["asset"] == f["asset"]) and (not f["group"] or t["group"] == f["group"]):
                at = datetime.fromtimestamp(n["published"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                w.writerow([safe(v) for v in (t["group"], t["asset"], t["link"], n["type"], n["priority"], at, n["title"], n["summary"], n["source"], n["link"])])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def to_json(data, f):
    def iso(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({
        "about": dict(guide(data)), "message_for_ai": PROMPT,
        "prices": [{"market": p["group"], "asset": p["asset"], "price_usd": p["price"], "change_1d_pct": p["day"], "change_7d_pct": p["week"],
                    "change_30d_pct": p["month"], "time_utc": iso(p["price_time"]), "source": p["source"]} for p in data["prices"]],
        "crypto_fear_greed": data["mood"],
        "calendar": [{"time_utc": iso(e["time"]), "currency": e["currency"], "impact": e["impact"], "event": e["title"], "forecast": e["forecast"],
                      "previous": e["previous"], "often_matters_for": e["affects"]} for e in data["calendar"]],
        "news": [{"time_utc": iso(n["published"]), "type": n["type"], "priority": n["priority"], "headline": n["title"], "short_text": n["summary"],
                  "source": n["source"], "url": n["link"], "assets": n["tags"]} for n in data["news"]],
    }, ensure_ascii=False, indent=1).encode("utf-8")


KINDS = {
    "xlsx": (to_excel, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "md": (to_markdown, "text/markdown; charset=utf-8"),
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "json": (to_json, "application/json; charset=utf-8"),
}


def build(kind, f):
    if kind not in KINDS:
        raise ValueError("Unknown file type")
    make, mime = KINDS[kind]
    what = re.sub(r"[^A-Za-z0-9]+", "-", f["asset"] or f["group"] or "All").strip("-") or "Asset"
    return make(collect(f), f), mime, "market-news_%s_%s.%s" % (what, datetime.now().strftime("%Y-%m-%d_%H%M"), kind)

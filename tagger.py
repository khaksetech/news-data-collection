"""Decides which asset a headline is about, what type of news it is, and how important."""
import re

GROUPS = ["Crypto", "Stock", "Commodity", "Macro"]

# How an asset is linked to a news item
HEADLINE = "In headline"
MENTIONED = "Mentioned"
POSSIBLE = "Possible effect"
GENERAL = "General"

# The first line that matches wins, so the order matters.
TYPES = [
    ("Central bank & rates", r"\bfed\b(?! up)|federal reserve|\bfomc\b|rate[- ](cut|hike|decision|pause)s?|interest rates?"
                             r"|\becb\b|bank of (england|japan|canada)|\bboj\b|\bboe\b|\bpboc\b|monetary policy|treasury yields?|bond yields?"),
    ("Inflation data", r"inflation|\bcpi\b|\bpce\b|\bppi\b|consumer prices?|producer prices?"),
    ("Jobs data", r"payrolls?|non-?farm|jobless claims|unemployment|jobs report|\bjolts\b|labou?r market"),
    ("Tariffs & trade", r"tariffs?|trade (war|deal|talks|truce)|export (ban|control|curb)s?"),
    ("Hack & security", r"\bhack(s|ed|er|ers|ing)?\b|exploit(s|ed)?\b|stolen|data breach|\bscams?\b|phishing|rug ?pull|ransomware"),
    ("Regulation & legal", r"\bsec\b|\bcftc\b|lawsuit|\bsue[sd]?\b|regulat\w+|\bbill\b|senate|supreme court|\bcourt\b|\bjudge\b|antitrust"
                           r"|\bfined\b|licen[cs]e|\bprobe\b|\bdoj\b|\bmica\b|\bban(s|ned)?\b"),
    ("War & politics", r"(?<!price )(?<!bidding )(?<!talent )\bwar\b|missiles?|air ?strikes?|military|cease-?fire|invasion|israel\w*|\biran\w*|ukrain\w+|russia\w*"
                       r"|sanctions?|elections?|white house|congress|geopolitic\w*|government shutdown"),
    ("ETF & fund flows", r"\betfs?\b|\b(in|out)flows?\b|fund flows?"),
    ("Earnings", r"earnings|\bbeats? (estimates|forecasts|expectations)|\bmiss(es)? (estimates|forecasts|expectations)|quarterly (results|profit|sales)|revenue|profit (warning|falls|rises|jumps|beats|misses)|\bguidance\b|\beps\b|\bq[1-4] (results|profit|sales)"),
    ("Company deals", r"merger|\bacqui(re|res|red|sition)\b|takeover|buyout|\bipo\b|\bstake\b|partnership"),
    ("Supply & demand", r"\bopec\+?|\boutput\b|production|inventor(y|ies)|stockpiles?|\bsupply\b|\bdemand\b|\bmin(e|es|ers|ing)\b|shortage|refiner(y|ies)|pipeline"),
    ("Economic growth", r"\bgdp\b|recession|\bpmi\b|retail sales|consumer (confidence|sentiment|spending)|economic growth|\beconomy\b|housing starts"),
    ("Exchange & listing", r"\bbinance\b|\bcoinbase\b|\bkraken\b|\bbybit\b|\bokx\b|\bdelist\w*|\blisting\b"),
    ("Technology & products", r"upgrade|mainnet|testnet|hard fork|\blaunch(es|ed)?\b|\bai\b|artificial intelligence|\bchips?\b|data cent(er|re)s?"),
    ("Price move & analysis", r"\bprices?\b|\brall(y|ies|ied)\b|surg(e|es|ed|ing)|\bfall(s|ing)?\b|\bfell\b|\bdrop(s|ped)?\b|plung\w+|\bjump(s|ed)?\b"
                              r"|\bsoar(s|ed|ing)?\b|\bslump\w*|\bslid(e|es)?\b|\bgain(s|ed)?\b|\brise[s]?\b|\brose\b|record high|all-time high"
                              r"|forecast|outlook|support|resistance|bull(s|ish)?\b|bear(s|ish)?\b|sell-?off|\btraders?\b"),
]
TYPES_RE = [(name, re.compile(rx, re.I)) for name, rx in TYPES]

MACRO_TYPES = {"Central bank & rates", "Inflation data", "Jobs data", "Tariffs & trade", "War & politics", "Economic growth"}
MEDIUM_TYPES = {"Hack & security", "Regulation & legal", "ETF & fund flows", "Earnings", "Supply & demand", "Economic growth"}

# Big events often move assets that the headline does not name.
RATES_ASSETS = ["Gold", "Silver", "BTC", "S&P 500", "Nasdaq", "US Dollar"]
EFFECTS = {
    "Central bank & rates": RATES_ASSETS,
    "Inflation data": RATES_ASSETS,
    "Jobs data": RATES_ASSETS,
    "Tariffs & trade": ["S&P 500", "Nasdaq", "Gold", "Copper", "US Dollar"],
    "War & politics": ["Gold", "Oil", "S&P 500"],
}
CONFLICT = re.compile(r"(?<!price )(?<!bidding )(?<!talent )\bwar\b|missiles?|air ?strikes?|military|cease-?fire|invasion|sanctions?|geopolitic\w*", re.I)
# Routine notices from the Federal Reserve website do not move markets.
ROUTINE = re.compile(r"approval of (an )?application|enforcement action|written agreement|cease and desist|requests? (public )?comment|advisory council", re.I)
US = re.compile(r"\bU\.?S\.?\b|\bUSA\b|\bAmerica\w*|\b[Ff]ed\b|\bFederal Reserve\b|\bFOMC\b|\bTreasury\b|\bWall Street\b|\bTrump\b|\bPCE\b|\bpayrolls\b|\bPayrolls\b|\bJOLTS\b")
ELSEWHERE = re.compile(
    r"\b(uk|britain|british|bank of england|boe|euro ?zone|european|ecb|german\w*|france|french|ital(y|ian)|spain|spanish|swiss|sweden|norw\w+"
    r"|japan\w*|bank of japan|boj|chin(a|ese)|pboc|india\w*|rbi|australia\w*|rba|new zealand|rbnz|canad\w+|bank of canada|brazil\w*|mexic\w+"
    r"|turk\w+|argentin\w+|nigeria\w*|south africa\w*|korea\w*|russia\w*|indonesia\w*|philippine\w*|pakistan\w*|egypt\w*|poland|polish)\b", re.I)
CRYPTO_CONTEXT = re.compile(
    r"crypto\w*|bitcoin|\bbtc\b|ethereum|\bether\b|\bbnb\b|\bxrp\b|blockchain|\btokens?\b|\bcoins?\b|altcoins?|stablecoins?|\bdefi\b|solana", re.I)


def _phrase(words, tail="(?:'s|’s|s)?"):
    return "|".join(r"(?<!\w)" + re.escape(w).replace(r"\ ", r"[\s-]+") + tail + r"(?!\w)" for w in words)


class Tagger:
    def __init__(self, assets):
        self.names = {a["name"]: a["group"] for a in assets}
        self.rules = []
        for a in assets:
            words, tickers, ignore = a.get("words") or [], a.get("tickers") or [], a.get("ignore") or []
            self.rules.append((
                a["name"], a["group"],
                re.compile(_phrase(words), re.I) if words else None,
                # Tickers must be in CAPITAL letters; "BTC/USDT" and "$BTC" count too.
                re.compile("|".join(r"(?<![\w&])" + re.escape(t) + r"(?:[/-]?USDT?)?(?!\w)" for t in tickers)) if tickers else None,
                re.compile("|".join(re.escape(w) for w in ignore), re.I) if ignore else None,
            ))

    def _find(self, text, crypto_ok):
        found = []
        for name, group, words, tickers, ignore in self.rules:
            t = ignore.sub(" ", text) if ignore else text
            if words and words.search(t):
                found.append(name)
            elif tickers and (group != "Crypto" or crypto_ok) and tickers.search(t):
                found.append(name)
        return found

    def tag(self, title, summary, feed_group):
        """Returns (news type, priority, [(asset, group, link), ...])"""
        summary = (summary or "")[:400]
        both = title + " . " + summary
        crypto_ok = feed_group == "Crypto" or bool(CRYPTO_CONTEXT.search(both))

        kind = next((n for n, rx in TYPES_RE if rx.search(title)), None)
        in_title = kind is not None
        if kind is None:
            kind = next((n for n, rx in TYPES_RE if rx.search(summary)), "Other")

        tags, seen = [], set()

        def add(name, group, link):
            if name not in seen:
                seen.add(name)
                tags.append((name, group, link))

        for name in self._find(title, crypto_ok):
            add(name, self.names[name], HEADLINE)
        for name in self._find(summary, crypto_ok):
            add(name, self.names[name], MENTIONED)

        big = False
        if in_title and kind in MACRO_TYPES:
            other_country = bool(ELSEWHERE.search(title)) and not US.search(title)
            if kind in EFFECTS:
                big = bool(CONFLICT.search(title)) if kind == "War & politics" else (kind == "Tariffs & trade" or not other_country)
            big = big and not ROUTINE.search(title)
            if big:
                for name in EFFECTS[kind]:
                    if name in self.names:
                        add(name, self.names[name], POSSIBLE)
            add("Economy", "Macro", GENERAL)

        # Nothing specific found: keep it under the general heading of the feed's group.
        if not any(g == feed_group and link != POSSIBLE for _, g, link in tags):
            if feed_group == "Macro":
                add("Economy", "Macro", GENERAL)
            elif not any(link in (HEADLINE, MENTIONED) for _, _, link in tags):
                add(feed_group + " (general)", feed_group, GENERAL)

        priority = "High" if big else "Medium" if (kind in MEDIUM_TYPES or kind in MACRO_TYPES) and in_title else "Low"
        return kind, priority, tags


def calendar_effect(currency, title, impact):
    """Which assets a calendar event usually matters for."""
    if re.search(r"crude oil|opec", title, re.I):
        return "Oil"
    if re.search(r"natural gas", title, re.I):
        return "Natural Gas"
    if currency == "USD" and impact in ("High", "Medium"):
        return ", ".join(RATES_ASSETS)
    return currency + " currency"

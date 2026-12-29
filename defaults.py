"""The starting list of assets and free sources. After the first run your own list lives in data/settings.json."""


def _a(name, label, group, words, tickers=(), yahoo="", coingecko="", ignore=()):
    return {"name": name, "label": label, "group": group, "words": list(words), "tickers": list(tickers),
            "yahoo": yahoo, "coingecko": coingecko, "ignore": list(ignore)}


ASSETS = [
    _a("BTC", "Bitcoin", "Crypto", ["bitcoin"], ["BTC"], "BTC-USD", "bitcoin", ["bitcoin cash", "bitcoin magazine", "bitcoin.com"]),
    _a("ETH", "Ethereum", "Crypto", ["ethereum", "ether"], ["ETH"], "ETH-USD", "ethereum", ["ethereum classic"]),
    _a("BNB", "BNB", "Crypto", ["binance coin", "bnb chain"], ["BNB"], "BNB-USD", "binancecoin"),
    _a("SOL", "Solana", "Crypto", ["solana"], ["SOL"], "SOL-USD", "solana"),
    _a("XRP", "XRP", "Crypto", ["ripple labs"], ["XRP", "Ripple"], "XRP-USD", "ripple"),
    _a("ADA", "Cardano", "Crypto", ["cardano"], ["ADA"], "ADA-USD", "cardano"),
    _a("DOGE", "Dogecoin", "Crypto", ["dogecoin"], ["DOGE"], "DOGE-USD", "dogecoin", ["department of government efficiency"]),
    _a("TRX", "TRON", "Crypto", [], ["TRX", "TRON", "Tron"], "TRX-USD", "tron"),
    _a("LINK", "Chainlink", "Crypto", ["chainlink"], ["LINK"], "LINK-USD", "chainlink"),
    _a("AVAX", "Avalanche", "Crypto", [], ["AVAX", "Avalanche"], "AVAX-USD", "avalanche-2"),

    _a("S&P 500", "S&P 500 index", "Stock", ["s&p 500", "s&p500", "wall street", "us stocks", "u.s. stocks", "stock futures"], ["SPX", "SPY"], "^GSPC"),
    _a("Nasdaq", "Nasdaq index", "Stock", ["nasdaq", "tech stocks"], ["QQQ"], "^IXIC"),
    _a("Dow Jones", "Dow Jones index", "Stock", ["dow jones", "the dow"], ["DJIA"], "^DJI", "", ["dow jones newswires"]),
    _a("AAPL", "Apple", "Stock", ["iphone"], ["AAPL", "Apple"], "AAPL"),
    _a("MSFT", "Microsoft", "Stock", ["microsoft"], ["MSFT"], "MSFT"),
    _a("NVDA", "Nvidia", "Stock", ["nvidia"], ["NVDA"], "NVDA"),
    _a("TSLA", "Tesla", "Stock", ["tesla"], ["TSLA"], "TSLA"),
    _a("AMZN", "Amazon", "Stock", ["amazon.com", "aws"], ["AMZN", "Amazon"], "AMZN", "", ["amazon rainforest", "amazon river"]),
    _a("GOOGL", "Alphabet (Google)", "Stock", ["google"], ["GOOGL", "GOOG", "Alphabet"], "GOOGL", "", ["google news"]),
    _a("META", "Meta", "Stock", ["facebook", "instagram", "meta platforms"], ["META", "Meta"], "META"),
    _a("AMD", "AMD", "Stock", ["advanced micro devices"], ["AMD"], "AMD"),

    _a("Gold", "Gold", "Commodity", ["gold", "bullion", "precious metal"], ["XAU", "XAUUSD"], "GC=F", "",
       ["digital gold", "gold medal", "gold standard", "gold rush", "gold card", "black gold", "fool's gold"]),
    _a("Silver", "Silver", "Commodity", ["silver", "precious metal"], ["XAG", "XAGUSD"], "SI=F", "",
       ["silver lining", "silver medal", "silver lake", "silver bullet", "silver screen"]),
    _a("Oil", "Crude oil (WTI)", "Commodity", ["oil", "crude", "brent", "opec", "opec+", "petroleum"], ["WTI"], "CL=F", "",
       ["olive oil", "palm oil", "cooking oil", "oil painting", "soybean oil", "snake oil"]),
    _a("Natural Gas", "Natural gas", "Commodity", ["natural gas", "lng"], [], "NG=F"),
    _a("Copper", "Copper", "Commodity", ["copper"], [], "HG=F"),
    _a("Platinum", "Platinum", "Commodity", ["platinum"], [], "PL=F", "", ["platinum card"]),

    _a("US Dollar", "US Dollar index", "Macro", ["us dollar", "u.s. dollar", "dollar index", "greenback"], ["DXY"], "DX-Y.NYB"),
    _a("US 10Y Yield", "US 10-year bond yield (%)", "Macro", ["treasury yield", "10-year yield", "10-year treasury"], [], "^TNX"),
]


def _g(query):
    return "https://news.google.com/rss/search?q=" + query + "&hl=en-US&gl=US&ceid=US:en"


def _s(name, group, url):
    return {"name": name, "group": group, "url": url, "on": True}


SOURCES = [
    _s("Cointelegraph", "Crypto", "https://cointelegraph.com/rss"),
    _s("CoinDesk", "Crypto", "https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml"),
    _s("The Block", "Crypto", "https://www.theblock.co/rss.xml"),
    _s("Decrypt", "Crypto", "https://decrypt.co/feed"),
    _s("CryptoSlate", "Crypto", "https://cryptoslate.com/feed/"),
    _s("BeInCrypto", "Crypto", "https://beincrypto.com/feed/"),
    _s("Google News: BNB", "Crypto", _g("%22BNB%22+crypto+when:2d")),

    _s("CNBC Top News", "Stock", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    _s("CNBC Finance", "Stock", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    _s("CNBC Earnings", "Stock", "https://www.cnbc.com/id/15839135/device/rss/rss.html"),
    _s("MarketWatch", "Stock", "https://feeds.marketwatch.com/marketwatch/topstories"),
    _s("Seeking Alpha", "Stock", "https://seekingalpha.com/market_currents.xml"),
    _s("Investing.com Stocks", "Stock", "https://www.investing.com/rss/news_25.rss"),

    _s("Investing.com Commodities", "Commodity", "https://www.investing.com/rss/news_11.rss"),
    _s("FT Commodities", "Commodity", "https://www.ft.com/commodities?format=rss"),
    _s("CNBC Energy", "Commodity", "https://www.cnbc.com/id/19836768/device/rss/rss.html"),
    _s("Google News: Gold", "Commodity", _g("%22gold+price%22+when:1d")),
    _s("Google News: Silver", "Commodity", _g("%22silver+price%22+when:1d")),
    _s("Google News: Oil", "Commodity", _g("%22crude+oil%22+price+when:1d")),

    _s("US Federal Reserve", "Macro", "https://www.federalreserve.gov/feeds/press_all.xml"),
    _s("CNBC Economy", "Macro", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    _s("Investing.com Economy", "Macro", "https://www.investing.com/rss/news_14.rss"),
    _s("FT Global Economy", "Macro", "https://www.ft.com/global-economy?format=rss"),
]

SETTINGS = {"auto_minutes": 30, "assets": ASSETS, "sources": SOURCES}

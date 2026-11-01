import yfinance as yf

def get_stock_quote(symbol: str) -> dict:
    """Get the latest close and daily change for a stock ticker, e.g. AAPL or NVDA."""
    t = yf.Ticker(symbol)
    h = t.history(period="5d")
    if len(h) < 2:
        return {"error": f"no data for {symbol}"}
    last, prev = h["Close"].iloc[-1], h["Close"].iloc[-2]
    currency = t.history_metadata.get("currency", "USD")
    sign = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency, currency + " ")
    return {"symbol": symbol.upper(), "close": f"{sign}{float(last):,.2f}",
            "change_pct": round(float((last - prev) / prev * 100), 2),
            "source": "Yahoo Finance", "link": f"https://finance.yahoo.com/quote/{symbol.upper()}"}
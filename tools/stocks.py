import yfinance as yf

def get_stock_quote(symbol: str) -> dict:
    """Get the latest close and daily change for a stock ticker, e.g. AAPL or NVDA."""
    h = yf.Ticker(symbol).history(period="5d")
    if len(h) < 2:
        return {"error": f"no data for {symbol}"}
    last, prev = h["Close"].iloc[-1], h["Close"].iloc[-2]
    return {"symbol": symbol.upper(), "close": round(float(last), 2),
            "change_pct": round(float((last - prev) / prev * 100), 2)}
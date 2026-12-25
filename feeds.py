import json
import urllib.request
import numpy as np


def fetch_coinbase_ohlcv(
    product_id: str = "BTC-USD",
    granularity_sec: int = 14400,  # 14400 = 4H, 86400 = 1D
    limit: int = 300,
    timeout: int = 10,
) -> dict[str, np.ndarray]:
    """Fetch closed OHLCV candles from Coinbase Exchange public API."""
    url = (
        f"https://api.exchange.coinbase.com/products/{product_id}/candles"
        f"?granularity={granularity_sec}"
    )
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    if not raw:
        raise RuntimeError(f"No candle data returned for {product_id}")

    candles = sorted(raw, key=lambda c: int(c[0]))[:-1][-limit:]

    return {
        "ts": np.array([int(c[0]) for c in candles], dtype=np.int64),
        "low": np.array([float(c[1]) for c in candles], dtype=np.float64),
        "high": np.array([float(c[2]) for c in candles], dtype=np.float64),
        "open": np.array([float(c[3]) for c in candles], dtype=np.float64),
        "close": np.array([float(c[4]) for c in candles], dtype=np.float64),
        "volume": np.array([float(c[5]) for c in candles], dtype=np.float64),
    }


def fetch_binance_usdt_last_close(symbol: str = "BTCUSDT", timeout: int = 10) -> float:
    url = f"https://data-api.binance.vision/api/v3/klines?symbol={symbol}&interval=1m&limit=2"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return float(data[-2][4])


def basis_spread_pct(usd_price: float, usdt_price: float) -> float:
    """Positive means USD venue trades at a premium over USDT venue."""
    return ((usd_price - usdt_price) / usdt_price) * 100.0 if usdt_price else 0.0

import json
import time
import urllib.request
import numpy as np


def _fetch_coinbase_raw(
    product_id: str,
    granularity_sec: int,
    start_ts: int | None = None,
    end_ts: int | None = None,
    timeout: int = 10,
) -> list:
    url = (
        f"https://api.exchange.coinbase.com/products/{product_id}/candles"
        f"?granularity={granularity_sec}"
    )
    if start_ts is not None and end_ts is not None:
        url += f"&start={start_ts}&end={end_ts}"

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    if not raw:
        raise RuntimeError(f"No candle data returned for {product_id}")
    return sorted(raw, key=lambda c: int(c[0]))


def _aggregate_4h(hourly_candles: list, limit: int) -> list:
    buckets: dict[int, list] = {}
    for c in hourly_candles:
        ts = int(c[0])
        bucket_ts = (ts // 14400) * 14400
        buckets.setdefault(bucket_ts, []).append(c)

    bars = []
    for bucket_ts in sorted(buckets.keys()):
        group = sorted(buckets[bucket_ts], key=lambda c: int(c[0]))
        if len(group) < 4:
            continue
        low = min(float(x[1]) for x in group)
        high = max(float(x[2]) for x in group)
        open_px = float(group[0][3])
        close_px = float(group[-1][4])
        vol = sum(float(x[5]) for x in group)
        bars.append([bucket_ts, low, high, open_px, close_px, vol])

    return bars[-limit:]


def fetch_coinbase_ohlcv(
    product_id: str = "BTC-USD",
    granularity_sec: int = 14400,  # 14400 = 4H (aggregated from 1H), 86400 = 1D
    limit: int = 300,
    timeout: int = 10,
) -> dict[str, np.ndarray]:
    """Fetch closed OHLCV candles from Coinbase Exchange public API."""
    now_ts = int(time.time())

    if granularity_sec == 14400:
        # Fetch in <=300-bar 1H chunks to cover up to `limit` 4H bars (~1200h for 300 bars)
        needed_hours = (limit + 2) * 4
        chunk_hours = 290
        all_hourly: list = []
        cursor_end = (now_ts // 3600) * 3600
        remaining = needed_hours

        while remaining > 0:
            span = min(chunk_hours, remaining)
            cursor_start = cursor_end - span * 3600
            chunk = _fetch_coinbase_raw(
                product_id,
                granularity_sec=3600,
                start_ts=cursor_start,
                end_ts=cursor_end,
                timeout=timeout,
            )
            all_hourly.extend(chunk)
            cursor_end = cursor_start
            remaining -= span

        dedup = {int(c[0]): c for c in all_hourly}
        candles = _aggregate_4h(sorted(dedup.values(), key=lambda c: int(c[0])), limit=limit)
    else:
        span_sec = min(limit + 2, 295) * granularity_sec
        end_ts = (now_ts // granularity_sec) * granularity_sec
        start_ts = end_ts - span_sec
        raw = _fetch_coinbase_raw(
            product_id,
            granularity_sec=granularity_sec,
            start_ts=start_ts,
            end_ts=end_ts,
            timeout=timeout,
        )
        candles = raw[:-1][-limit:]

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

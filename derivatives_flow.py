import json
import os
import time
import urllib.request

CACHE_FILE = ".deriv_cache.json"


def _get_json(url: str, timeout: int = 8) -> dict | list:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_derivatives_snapshot(symbol: str = "BTCUSDT") -> dict:
    funding_rate = None
    taker_ratio = None
    open_interest_btc = None
    source = "binance_fapi"

    try:
        premium = _get_json(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={symbol}")
        funding_rate = float(premium["lastFundingRate"])

        taker = _get_json(
            f"https://fapi.binance.com/futures/data/takerlongshortRatio?symbol={symbol}&period=4h&limit=1"
        )
        if taker:
            taker_ratio = float(taker[0]["buySellRatio"])

        oi = _get_json(f"https://fapi.binance.com/fapi/v1/openInterest?symbol={symbol}")
        open_interest_btc = float(oi["openInterest"])
    except Exception:
        source = "fallback_cache"
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                funding_rate = cached.get("funding_rate")
                taker_ratio = cached.get("taker_buy_sell_ratio")
                open_interest_btc = cached.get("open_interest_btc")
            except Exception:
                pass

    snapshot = {
        "symbol": symbol,
        "source": source,
        "fetched_at_utc": int(time.time()),
        "funding_rate": funding_rate,
        "taker_buy_sell_ratio": taker_ratio,
        "open_interest_btc": open_interest_btc,
    }

    if source == "binance_fapi":
        try:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2)
        except Exception:
            pass

    return snapshot

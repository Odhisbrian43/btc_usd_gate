from dataclasses import dataclass, asdict
import json
import numpy as np
from feeds import fetch_coinbase_ohlcv


@dataclass
class TradeSetup:
    symbol: str
    mode: str               # "BREAKOUT" or "RANGE_REVERSION"
    side: str               # "BUY", "SELL", or "NO_TRADE"
    entry: float
    stop: float
    tp1: float
    tp2: float
    atr: float
    rsi_4h: float
    trend_1d: str
    reason: str


def compute_rsi(closes: np.ndarray, period: int = 14) -> float:
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[-period:]))
    avg_loss = float(np.mean(losses[-period:]))
    if avg_loss == 0:
        return 100.0
    return float(100.0 - (100.0 / (1.0 + avg_gain / avg_loss)))


def compute_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> float:
    prev_close = closes[:-1]
    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(np.abs(highs[1:] - prev_close), np.abs(lows[1:] - prev_close)),
    )
    return float(np.mean(tr[-period:]))


def get_1d_trend(closes_1d: np.ndarray, fast: int = 20, slow: int = 50) -> str:
    if len(closes_1d) < slow:
        return "NEUTRAL"
    sma_fast = float(np.mean(closes_1d[-fast:]))
    sma_slow = float(np.mean(closes_1d[-slow:]))
    last = float(closes_1d[-1])
    if last > sma_fast > sma_slow:
        return "BULLISH"
    if last < sma_fast < sma_slow:
        return "BEARISH"
    return "NEUTRAL"


def compute_dynamic_range(
    highs_1d: np.ndarray,
    lows_1d: np.ndarray,
    lookback: int = 20,
    pad_pct: float = 0.005,
) -> tuple[float, float]:
    """Compute rolling swing bounds from prior completed 1D candles (no current-bar leak)."""
    if len(highs_1d) < 2 or len(lows_1d) < 2:
        return 40000.0, 52000.0
    start = max(0, len(highs_1d) - lookback - 1)
    win_h = highs_1d[start:-1]
    win_l = lows_1d[start:-1]
    if len(win_h) == 0 or len(win_l) == 0:
        win_h = highs_1d[-lookback:]
        win_l = lows_1d[-lookback:]
    range_low = float(np.min(win_l)) * (1.0 + pad_pct)
    range_high = float(np.max(win_h)) * (1.0 - pad_pct)
    return range_low, range_high


def evaluate_btc_setup(
    product_id: str = "BTC-USD",
    lookback: int = 20,
    mode: str = "auto",              # "auto", "breakout", or "range"
    range_low: float | None = None,
    range_high: float | None = None,
    range_lookback: int = 20,
    band_pct: float = 0.03,
) -> TradeSetup:
    d1 = fetch_coinbase_ohlcv(product_id, granularity_sec=86400, limit=120)
    h4 = fetch_coinbase_ohlcv(product_id, granularity_sec=14400, limit=250)

    trend_1d = get_1d_trend(d1["close"])
    atr = compute_atr(h4["high"], h4["low"], h4["close"], period=14)
    rsi = compute_rsi(h4["close"], period=14)
    last_close = float(h4["close"][-1])

    dyn_low, dyn_high = compute_dynamic_range(d1["high"], d1["low"], lookback=range_lookback)
    low_bound = dyn_low if range_low is None else range_low
    high_bound = dyn_high if range_high is None else range_high

    active_mode = (
        "RANGE_REVERSION"
        if (mode == "range" or (mode == "auto" and trend_1d == "NEUTRAL"))
        else "BREAKOUT"
    )

    if active_mode == "RANGE_REVERSION":
        near_support = last_close <= low_bound * (1.0 + band_pct)
        near_resistance = last_close >= high_bound * (1.0 - band_pct)
        mid = 0.5 * (low_bound + high_bound)

        if near_support and rsi <= 35:
            stop = min(last_close - 1.5 * atr, low_bound * 0.985)
            return TradeSetup(
                symbol=product_id, mode=active_mode, side="BUY",
                entry=last_close, stop=stop, tp1=mid, tp2=high_bound * 0.98,
                atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
                reason=f"Dynamic range support fade near {low_bound:.0f} (RSI={rsi:.1f})",
            )
        if near_resistance and rsi >= 68:
            stop = max(last_close + 1.5 * atr, high_bound * 1.015)
            return TradeSetup(
                symbol=product_id, mode=active_mode, side="SELL",
                entry=last_close, stop=stop, tp1=mid, tp2=low_bound * 1.02,
                atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
                reason=f"Dynamic range resistance fade near {high_bound:.0f} (RSI={rsi:.1f})",
            )
        return TradeSetup(
            symbol=product_id, mode=active_mode, side="NO_TRADE",
            entry=last_close, stop=last_close, tp1=last_close, tp2=last_close,
            atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
            reason=f"Inside dynamic range [{low_bound:.0f}, {high_bound:.0f}], close={last_close:.2f}, RSI={rsi:.1f}",
        )

    prior_high = float(np.max(h4["high"][-lookback - 1 : -1]))
    prior_low = float(np.min(h4["low"][-lookback - 1 : -1]))
    risk_unit = 1.5 * atr

    if last_close > prior_high and trend_1d == "BULLISH" and 45 <= rsi <= 72:
        stop = last_close - risk_unit
        return TradeSetup(
            symbol=product_id, mode=active_mode, side="BUY",
            entry=last_close, stop=stop, tp1=last_close + 2.0 * risk_unit, tp2=last_close + 3.0 * risk_unit,
            atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
            reason=f"4H close > {lookback}-bar high ({prior_high:.2f}) with 1D BULLISH",
        )
    if last_close < prior_low and trend_1d == "BEARISH" and 28 <= rsi <= 55:
        stop = last_close + risk_unit
        return TradeSetup(
            symbol=product_id, mode=active_mode, side="SELL",
            entry=last_close, stop=stop, tp1=last_close - 2.0 * risk_unit, tp2=last_close - 3.0 * risk_unit,
            atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
            reason=f"4H close < {lookback}-bar low ({prior_low:.2f}) with 1D BEARISH",
        )
    return TradeSetup(
        symbol=product_id, mode=active_mode, side="NO_TRADE",
        entry=last_close, stop=last_close, tp1=last_close, tp2=last_close,
        atr=atr, rsi_4h=rsi, trend_1d=trend_1d,
        reason=f"No breakout (1D={trend_1d}, range=[{prior_low:.2f}, {prior_high:.2f}], RSI={rsi:.1f})",
    )


def simulate_trade_management(
    side: str,
    entry: float,
    stop: float,
    atr: float,
    future_highs: np.ndarray,
    future_lows: np.ndarray,
    future_closes: np.ndarray,
    trail_atr_mult: float = 1.5,
) -> dict:
    risk = abs(entry - stop)
    if risk <= 0:
        return {"exit_price": entry, "realized_r": 0.0, "partial_tp1": False}
    direction = 1.0 if side == "BUY" else -1.0
    tp1 = entry + direction * 2.0 * risk
    cur_stop = stop
    partial_taken = False
    realized_r = 0.0

    for h, l, c in zip(future_highs, future_lows, future_closes):
        if direction == 1.0:
            if l <= cur_stop:
                realized_r += (0.5 if partial_taken else 1.0) * ((cur_stop - entry) / risk)
                return {"exit_price": cur_stop, "realized_r": round(realized_r, 3), "partial_tp1": partial_taken}
            if not partial_taken and h >= tp1:
                partial_taken = True
                realized_r += 1.0
                cur_stop = max(cur_stop, entry)
            if partial_taken:
                cur_stop = max(cur_stop, c - trail_atr_mult * atr)
        else:
            if h >= cur_stop:
                realized_r += (0.5 if partial_taken else 1.0) * ((entry - cur_stop) / risk)
                return {"exit_price": cur_stop, "realized_r": round(realized_r, 3), "partial_tp1": partial_taken}
            if not partial_taken and l <= tp1:
                partial_taken = True
                realized_r += 1.0
                cur_stop = min(cur_stop, entry)
            if partial_taken:
                cur_stop = min(cur_stop, c + trail_atr_mult * atr)

    last_c = float(future_closes[-1])
    realized_r += (0.5 if partial_taken else 1.0) * (direction * (last_c - entry) / risk)
    return {"exit_price": last_c, "realized_r": round(realized_r, 3), "partial_tp1": partial_taken}


if __name__ == "__main__":
    print(json.dumps(asdict(evaluate_btc_setup()), indent=2))

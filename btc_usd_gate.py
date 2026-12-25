import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
import time

from feeds import fetch_coinbase_ohlcv, fetch_binance_usdt_last_close, basis_spread_pct
from triggers import evaluate_btc_setup
from derivatives_flow import fetch_derivatives_snapshot
from checklist import run_pre_trade_checklist
from alerts import notify_telegram

LOG_FILE = "btc_usd_log.json"


def format_summary_banner(record: dict) -> str:
    setup = record["setup"]
    gate = record["gate"]
    side = setup["side"]
    bias = {
        "BUY": "Bullish (BUY)",
        "SELL": "Bearish (SELL)",
        "NO_TRADE": "Flat (NO_TRADE)",
    }.get(side, side)

    levels = (
        f"Entry {setup['entry']:.2f} | Stop {setup['stop']:.2f} | "
        f"TP1 {setup['tp1']:.2f} | TP2 {setup['tp2']:.2f}"
        if side in ("BUY", "SELL")
        else f"Spot {setup['entry']:.2f} | No active levels"
    )

    return "\n".join([
        f"=== BTC/USD GATE | {record['timestamp_utc']} ===",
        f"Regime: {setup['trend_1d']} ({setup['mode']}) | Trade Bias: {bias}",
        f"Verdict: {record['verdict']} | Size: {gate['position_units']} BTC (${gate['notional_usd']}) | Basis: {record['usd_usdt_basis_pct']:+.3f}%",
        f"Levels: {levels}",
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description="BTC/USD Trading Gate + Telegram Alerts")
    parser.add_argument("--account", type=float, default=10000.0)
    parser.add_argument("--risk", type=float, default=0.01)
    parser.add_argument("--max-risk", type=float, default=0.015)
    parser.add_argument("--mode", default="auto", choices=["auto", "breakout", "range"])
    parser.add_argument("--blackout", action="store_true")
    parser.add_argument("--test-alert", action="store_true", help="Send a test Telegram message immediately")
    args = parser.parse_args()

    h4 = fetch_coinbase_ohlcv("BTC-USD", granularity_sec=14400, limit=10)
    last_candle_ts = int(h4["ts"][-1])

    setup = evaluate_btc_setup("BTC-USD", mode=args.mode)
    derivs = fetch_derivatives_snapshot("BTCUSDT")

    try:
        usdt_px = fetch_binance_usdt_last_close("BTCUSDT")
        basis_pct = basis_spread_pct(setup.entry, usdt_px)
    except Exception:
        basis_pct = 0.0

    gate = run_pre_trade_checklist(
        side=setup.side,
        entry=setup.entry,
        stop=setup.stop,
        account_usd=args.account,
        risk_pct=args.risk,
        max_risk_pct=args.max_risk,
        funding_rate=derivs["funding_rate"],
        taker_ratio=derivs["taker_buy_sell_ratio"],
        event_blackout=args.blackout or abs(basis_pct) > 0.35,
        beta_vs_btc=1.0,
    )

    record = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "candle_ts": last_candle_ts,
        "verdict": "EXECUTE" if gate.approved else "STAND_DOWN",
        "usd_usdt_basis_pct": round(basis_pct, 4),
        "setup": asdict(setup),
        "derivatives": derivs,
        "gate": asdict(gate),
    }

    candle_age_sec = time.time() - (last_candle_ts + 14400)
    if candle_age_sec > 2700 and not args.test_alert:
        record["alert_status"] = {"sent": False, "reason": "stale_candle_skipped"}
    else:
        record["alert_status"] = notify_telegram(
            record, candle_ts=last_candle_ts, force_test=args.test_alert
        )

    print(format_summary_banner(record))
    print(json.dumps(record, indent=2))

    history = []
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
        except Exception:
            history = []
    history.append(record)
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)


if __name__ == "__main__":
    main()

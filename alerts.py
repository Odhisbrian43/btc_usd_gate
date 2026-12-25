import json
import os
import urllib.error
import urllib.request

STATE_FILE = ".last_alert_state.json"


def _already_alerted(key: str) -> bool:
    if not os.path.exists(STATE_FILE):
        return False
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
        return state.get("last_alert_key") == key
    except Exception:
        return False


def _mark_alerted(key: str) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"last_alert_key": key}, f, indent=2)


def notify_telegram(
    verdict: dict,
    candle_ts: int,
    force_test: bool = False,
) -> dict:
    """Send Telegram alert on EXECUTE (or when force_test=True), deduplicated per candle."""
    bot_token = os.getenv("TG_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TG_CHAT_ID", "").strip()

    if not force_test and verdict.get("verdict") != "EXECUTE":
        return {"sent": False, "reason": "verdict_is_stand_down"}

    dedup_key = f"{verdict['setup']['symbol']}_{verdict['setup']['side']}_{candle_ts}"
    if not force_test and _already_alerted(dedup_key):
        return {"sent": False, "reason": "duplicate_candle_alert"}

    if not bot_token or not chat_id:
        return {"sent": False, "reason": "missing_TG_BOT_TOKEN_or_TG_CHAT_ID"}

    setup = verdict["setup"]
    gate = verdict["gate"]
    derivs = verdict["derivatives"]
    tag = os.getenv("ALERT_TAG", "").strip()
    tag_str = f" [{tag}]" if tag else ""
    prefix = f"TEST ALERT{tag_str}" if force_test else f"BTC/USD EXECUTE{tag_str}"

    text = (
        f"{prefix}\n"
        f"Regime: {setup['trend_1d']} ({setup['mode']})\n"
        f"Side: {setup['side']}\n"
        f"Entry: {setup['entry']:.2f}\n"
        f"Stop: {setup['stop']:.2f}\n"
        f"TP1 (2R): {setup['tp1']:.2f} | TP2: {setup['tp2']:.2f}\n"
        f"Size: {gate['position_units']} BTC (${gate['notional_usd']})\n"
        f"Breakeven WR: {gate['breakeven_win_rate']}%\n"
        f"Funding: {derivs.get('funding_rate')} | Taker: {derivs.get('taker_buy_sell_ratio')}\n"
        f"Reason: {setup['reason']}"
    )

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id,
        "text": text,
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            ok = 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram HTTP {exc.code}: {body}") from exc

    if ok and not force_test:
        _mark_alerted(dedup_key)
    return {"sent": ok, "reason": "delivered" if ok else "http_error"}

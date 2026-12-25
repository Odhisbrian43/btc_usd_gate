from dataclasses import dataclass


@dataclass
class GateResult:
    approved: bool
    position_units: float
    notional_usd: float
    risk_usd: float
    breakeven_win_rate: float
    reasons: list[str]


def run_pre_trade_checklist(
    side: str,
    entry: float,
    stop: float,
    account_usd: float = 10000.0,
    risk_pct: float = 0.01,
    max_risk_pct: float = 0.015,
    funding_rate: float | None = None,
    taker_ratio: float | None = None,
    event_blackout: bool = False,
    beta_vs_btc: float = 1.0,
    max_beta: float = 1.5,
    reward_r: float = 2.0,
    round_trip_fee_pct: float = 0.0014,  # ~0.14% fees + slippage buffer
) -> GateResult:
    reasons: list[str] = []
    stop_dist = abs(entry - stop)
    risk_usd = account_usd * min(risk_pct, max_risk_pct)

    if side not in ("BUY", "SELL"):
        reasons.append("no_actionable_side")
    if entry <= 0 or stop_dist <= 0:
        reasons.append("invalid_entry_or_stop")
    if risk_pct > max_risk_pct:
        reasons.append("risk_exceeds_max")
    if event_blackout:
        reasons.append("event_or_basis_blackout")
    if abs(beta_vs_btc) > max_beta:
        reasons.append("beta_out_of_bounds")

    if funding_rate is not None:
        if side == "BUY" and funding_rate > 0.0005:
            reasons.append("crowded_long_funding")
        if side == "SELL" and funding_rate < -0.0005:
            reasons.append("crowded_short_funding")

    if taker_ratio is not None:
        if side == "BUY" and taker_ratio < 0.75:
            reasons.append("hostile_taker_sell_flow")
        if side == "SELL" and taker_ratio > 1.35:
            reasons.append("hostile_taker_buy_flow")

    stop_pct = stop_dist / entry if entry > 0 else 1.0
    drag_r = round_trip_fee_pct / max(stop_pct, 1e-6)
    if drag_r > 0.35:
        reasons.append("fee_drag_too_high_for_stop")

    units = (risk_usd / stop_dist) if (stop_dist > 0 and side in ("BUY", "SELL")) else 0.0
    notional = units * entry

    # Approximate breakeven win rate for 1:R payoff after fee drag
    net_r = max(reward_r - drag_r, 0.25)
    be_wr = round((1.0 / (1.0 + net_r)) * 100.0, 2)

    return GateResult(
        approved=len(reasons) == 0,
        position_units=round(units, 5),
        notional_usd=round(notional, 2),
        risk_usd=round(risk_usd, 2),
        breakeven_win_rate=be_wr,
        reasons=reasons,
    )

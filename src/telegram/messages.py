from strategy.signal import Signal


def format_signal_message(signal: Signal) -> str:
    return (
        f"🚨 <b>SIGNAL APPROVED</b>\n"
        f"PAIR: {signal.contract}\n"
        f"DIRECTION: {signal.direction.value}\n\n"
        f"ENTRY EXPECTED: {signal.entry_price:.6f}\n"
        f"STOP: {signal.stop_price:.6f}\n"
        f"TP1: {signal.tp1:.6f}\n"
        f"TP2: {signal.tp2:.6f}\n"
        f"TP3: {signal.tp3:.6f}\n\n"
        f"MARGIN: ${signal.margin:.2f}\n"
        f"LEVERAGE: {signal.leverage}x\n"
        f"SIZE: {signal.size}\n\n"
        f"SCORE: {signal.score:.1f}/100\n"
        f"BTC REGIME: {signal.btc_regime}\n\n"
        f"EXPECTED RISK: ${signal.expected_risk:.3f}\n"
        f"EXPECTED R:R: {signal.expected_rr:.2f}"
    )

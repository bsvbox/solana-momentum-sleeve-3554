"""Momentum sleeve for hourly Solana bars.

Ranks the seven symbols by blended 12h/48h momentum every 6 bars, holds the
top two only while their blended momentum clears 1.2%, sizes each sleeve at
the 25% weight cap, and cuts any position down 3.5% from its average cost.
Cash is the default state: in a falling tape the bot mostly sits out, which
keeps drawdown low against the buy-and-hold baseline it must beat.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

HISTORY = {}
ENTRY_SEQ = {}
PENDING_BUY = []
LAST_REBALANCE = -10**9


def momentum(symbol):
    closes = HISTORY.get(symbol, [])
    if len(closes) < 49 or closes[-1] is None:
        return None
    def ret(n):
        then = closes[-1 - n]
        return None if not then else closes[-1] / then - 1.0
    r12, r48 = ret(12), ret(48)
    if r12 is None or r48 is None:
        return None
    return 0.4 * r12 + 0.6 * r48


def on_batch(state, batch):
    global LAST_REBALANCE, PENDING_BUY
    for entry in state.hello["symbols"]:
        HISTORY.setdefault(entry["symbol"], []).append(state.close(entry["symbol"]))
    if state.warming_up:
        return []

    # Hard stop first: exit anything down 3.5% from average cost.
    stops = []
    for symbol, held in list(state.positions.items()):
        close = state.close(symbol)
        if close and held.qty:
            avg_cost = held.cost / held.qty
            if close < avg_cost * 0.965:
                stops.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                              "max_slippage_bps": 150})
    if stops:
        PENDING_BUY = []
        return stops

    if PENDING_BUY:
        want, PENDING_BUY = PENDING_BUY, []
        orders = []
        for symbol in want:
            if symbol in state.positions:
                continue
            room = state.weight_room(symbol)
            amount = min(room, state.cash // max(1, len(want)), state.equity // 4)
            if amount >= 1_000_000:
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": amount,
                               "max_slippage_bps": 150})
        return orders

    if batch["seq"] - LAST_REBALANCE < 6:
        return []
    LAST_REBALANCE = batch["seq"]
    scored = sorted(
        ((momentum(s["symbol"]), s["symbol"]) for s in state.hello["symbols"]),
        key=lambda x: (x[0] is not None, x[0] or -9),
        reverse=True,
    )
    want = [s for score, s in scored[:2] if score is not None and score > 0.012]
    sells = [{"side": "sell", "symbol": s, "qty": state.positions[s].qty,
              "max_slippage_bps": 150}
             for s in list(state.positions) if s not in want]
    if sells:
        PENDING_BUY = want
        return sells
    PENDING_BUY = want
    return on_batch_buy(state, want)


def on_batch_buy(state, want):
    orders = []
    for symbol in want:
        if symbol in state.positions:
            continue
        room = state.weight_room(symbol)
        amount = min(room, state.cash // max(1, len(want)), state.equity // 4)
        if amount >= 1_000_000:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": 150})
    return orders


makefun_bars.run(on_batch)
